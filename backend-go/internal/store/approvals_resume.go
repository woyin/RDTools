package store

import (
	"context"
	"encoding/json"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// ApprovalResumeBinding contains the verified principals, action arguments, and publication scope for a resumed run.
type ApprovalResumeBinding struct {
	ApprovalID    string
	RunID         string
	ProjectID     string
	Initiator     authz.Principal
	Approver      authz.Principal
	RemotePublish bool
	Manifest      map[string]any
	Tool          string
	Arguments     map[string]any
}

// ApprovalResumeRejection carries the machine-readable reason and user-facing detail for a rejected resume.
type ApprovalResumeRejection struct{ Code, Detail string }

// Error returns the rejection detail for callers.
func (e ApprovalResumeRejection) Error() string { return e.Detail }

func approvalResumeHash(run *approvalManagedRun, id, project, actor string, decided time.Time, payload, description *string) (string, error) {
	_, hash, err := approvalManifestHash(map[string]any{"schema": 1, "run_id": run.ID, "project_id": project, "requester_id": run.User, "workspace_path": run.Workspace, "approval_id": id, "approver_id": actor, "decided_at": approvalTime(decided), "payload_json": payload, "description": description})
	return hash, err
}

// ValidateApprovalResumeTx locks and revalidates the durable approval binding.
// Callers retain the locks through authorization of the tool and its effect.
func ValidateApprovalResumeTx(ctx context.Context, tx pgx.Tx, project string, raw []byte, window time.Duration, now time.Time) (ApprovalResumeBinding, error) {
	var input struct {
		Kind     string `json:"kind"`
		Run      string `json:"run_id"`
		Approval string `json:"approval_id"`
		Approver string `json:"user_id"`
		Hash     string `json:"input_hash"`
	}
	var result ApprovalResumeBinding
	reject := func(code, detail string) (ApprovalResumeBinding, error) {
		return result, ApprovalResumeRejection{Code: code, Detail: detail}
	}
	if err := json.Unmarshal(raw, &input); err != nil || input.Kind != "approval_resume" || !automationUUID(input.Run) || !automationUUID(input.Approval) || !automationUUID(input.Approver) || input.Hash == "" || window <= 0 {
		return reject("input_mismatch", "恢复任务的审批绑定无效。")
	}
	run := approvalManagedRun{ID: input.Run}
	var approvalProject, requester, kind, status string
	var entity, approver, payload, description, manifestText, manifestHash *string
	var decided *time.Time
	var created time.Time
	const query = `SELECT r.project_id::text,r.work_item_id::text,r.repository_id::text,r.context_bundle_id::text,r.workspace_path,r.user_id::text,r.status,r.input_version,r.created_at,
 a.project_id::text,a.requester_id::text,a.entity_type,a.status,a.entity_id::text,a.approver_id::text,a.decided_at,a.payload_json,a.description,a.approval_manifest_json,a.approval_manifest_hash
 FROM approval_requests a JOIN agent_runs r ON r.approval_request_id=a.id AND r.id=$1::uuid WHERE a.id=$2::uuid FOR NO KEY UPDATE OF a,r`
	err := tx.QueryRow(ctx, query, input.Run, input.Approval).Scan(&run.Project, &run.WorkItem, &run.Repository, &run.Bundle, &run.Workspace, &run.User, &run.Status, &run.InputVersion, &created,
		&approvalProject, &requester, &kind, &status, &entity, &approver, &decided, &payload, &description, &manifestText, &manifestHash)
	if err == pgx.ErrNoRows {
		return reject("approval_invalid", "审批尚未批准、已撤销或不再对应当前运行。")
	}
	if err != nil {
		return result, err
	}
	if !approvalResumeDecisionMatches(run, project, approvalProject, requester, kind, status, input.Approver, entity, approver, decided) {
		return reject("approval_invalid", "审批尚未批准、已撤销或不再对应当前运行。")
	}
	if run.Status != "awaiting_approval" && run.Status != "running" {
		return reject("approval_invalid", "运行已离开可恢复状态。")
	}
	if created.Before(now.UTC().Add(-window)) {
		return reject("approval_expired", "审批恢复窗口已过期，请重新发起运行。")
	}
	hash, err := approvalResumeHash(&run, input.Approval, project, input.Approver, *decided, payload, description)
	if err != nil {
		return result, err
	}
	if hash != input.Hash {
		return reject("input_mismatch", "恢复任务的审批绑定无效。")
	}
	approvedBy, initiator, err := approvalResumePrincipals(ctx, tx, project, input.Approver, run.User)
	if err != nil {
		return result, err
	}
	return approvalResumeValidateManifest(ctx, tx, run, input.Approval, project, approvedBy, initiator, decided, payload, manifestText, manifestHash)
}

func approvalResumeDecisionMatches(run approvalManagedRun, project, approvalProject, requester, kind, status, expectedApprover string, entity, approver *string, decided *time.Time) bool {
	return !(status != "approved" ||
		kind != "custom" ||
		entity == nil ||
		*entity != run.ID ||
		approvalProject != project ||
		run.Project == nil ||
		*run.Project != project ||
		run.User != requester ||
		approver == nil ||
		*approver != expectedApprover ||
		decided == nil)
}

func approvalResumePrincipals(ctx context.Context, tx pgx.Tx, project, approver, user string) (authz.Principal, authz.Principal, error) {
	var active bool
	var role string
	err := tx.QueryRow(ctx, `SELECT is_active,role FROM users WHERE id=$1::uuid`, approver).Scan(&active, &role)
	if err == pgx.ErrNoRows || err == nil && !active {
		return authz.Principal{}, authz.Principal{}, ApprovalResumeRejection{Code: "approval_invalid", Detail: "审批人不存在或已被禁用。"}
	}
	if err != nil {
		return authz.Principal{}, authz.Principal{}, err
	}
	approvedBy := authz.Principal{UserID: approver, IsAdmin: role == "admin"}
	err = authz.EnsureProjectPermission(ctx, tx, approvedBy, &project, authz.ResourceApprovals, authz.ActionApprove)
	if automationPermissionDenied(err) {
		return authz.Principal{}, authz.Principal{}, ApprovalResumeRejection{Code: "approval_invalid", Detail: "审批人已无当前项目的审批权限。"}
	}
	if err != nil {
		return authz.Principal{}, authz.Principal{}, err
	}
	err = tx.QueryRow(ctx, `SELECT is_active,role FROM users WHERE id=$1::uuid`, user).Scan(&active, &role)
	if err == pgx.ErrNoRows || err == nil && !active {
		return authz.Principal{}, authz.Principal{}, ApprovalResumeRejection{Code: "initiator_missing", Detail: "运行发起人不存在或已被禁用。"}
	}
	if err != nil {
		return authz.Principal{}, authz.Principal{}, err
	}
	return approvedBy, authz.Principal{UserID: user, IsAdmin: role == "admin"}, nil
}

// approvalResumeValidateManifest verifies the stored digest against the approved action and recaptures the current inputs under the caller's transaction.
func approvalResumeValidateManifest(ctx context.Context, tx pgx.Tx, run approvalManagedRun, approval, project string, approvedBy, initiator authz.Principal, decided *time.Time, payload, manifestText, manifestHash *string) (ApprovalResumeBinding, error) {
	var result ApprovalResumeBinding
	reject := func(code, detail string) (ApprovalResumeBinding, error) {
		return result, ApprovalResumeRejection{Code: code, Detail: detail}
	}
	manifest, err := approvalJSONMap(manifestText)
	if err != nil || manifest == nil || manifestHash == nil || manifest["approved_by"] != approvedBy.UserID || manifest["approved_at"] != approvalTime(*decided) {
		return reject("approval_binding_mismatch", "批准清单与当前动作、输入或文件树不一致，请重新审批。")
	}
	_, digest, err := approvalManifestHash(manifest)
	if err != nil {
		return result, err
	}
	if digest != *manifestHash {
		return reject("approval_binding_mismatch", "批准清单的摘要无效。")
	}
	current, err := buildManagedApprovalManifest(ctx, tx, &run, payload)
	if err != nil {
		if e, ok := err.(RuleError); ok && e.Status == 409 {
			return reject("approval_binding_mismatch", e.Error())
		}
		return result, err
	}
	delete(manifest, "approved_at")
	delete(manifest, "approved_by")
	expected, _, err := approvalManifestHash(manifest)
	if err != nil {
		return result, err
	}
	recaptured, _, err := approvalManifestHash(current)
	if err != nil {
		return result, err
	}
	if expected != recaptured {
		return reject("approval_binding_mismatch", "批准清单与当前动作、输入或文件树不一致，请重新审批。")
	}
	action := current["action"].(map[string]any)
	tool := action["tool"].(string)
	arguments := action["arguments"].(map[string]any)
	required := map[string][]string{"open_pr": {"project_id", "title"}, "create_work_item": {"project_id", "title"}, "create_test_case": {"project_id", "title"}, "assign_work_item": {"work_item_id", "assignee_id"}, "update_work_item_status": {"work_item_id", "new_status"}}
	fields, ok := required[tool]
	if !ok {
		return reject("unknown_tool", "审批记录中的工具未登记为可恢复动作。")
	}
	for _, field := range fields {
		if arguments[field] == nil {
			return reject("missing_arguments", "审批记录缺少可恢复的工具参数。")
		}
	}
	if target, exists := arguments["project_id"]; exists && target != project {
		return reject("approval_binding_mismatch", "工具目标不属于审批项目。")
	}
	if run.Bundle != nil {
		var valid bool
		if err := tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM context_bundles WHERE id=$1::uuid AND project_id=$2::uuid AND work_item_id IS NOT DISTINCT FROM $3::uuid AND created_by=$4::uuid)`, run.Bundle, project, run.WorkItem, run.User).Scan(&valid); err != nil {
			return result, err
		}
		if !valid {
			return reject("input_mismatch", "运行固定事项快照不存在或关联不一致。")
		}
	}
	return ApprovalResumeBinding{ApprovalID: approval, RunID: run.ID, ProjectID: project, Initiator: initiator, Tool: tool, Arguments: arguments, Approver: approvedBy, RemotePublish: integrationObject(manifest["target"])["remote_publish"] == true, Manifest: manifest}, nil
}
