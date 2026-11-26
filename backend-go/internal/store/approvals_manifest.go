package store

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"os/exec"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
)

type approvalManagedRun struct {
	ID                                               string
	Project, WorkItem, Repository, Bundle, Workspace *string
	User, Status                                     string
	InputVersion                                     *string
}

func approvalManifestHash(value map[string]any) (string, string, error) {
	var out bytes.Buffer
	encoder := json.NewEncoder(&out)
	encoder.SetEscapeHTML(false)
	if err := encoder.Encode(value); err != nil {
		return "", "", err
	}
	raw := bytes.TrimSuffix(out.Bytes(), []byte("\n"))
	digest := sha256.Sum256(raw)
	return string(raw), hex.EncodeToString(digest[:]), nil
}

func approvalJSONMap(raw *string) (map[string]any, error) {
	var value map[string]any
	if raw == nil {
		return nil, nil
	}
	decoder := json.NewDecoder(strings.NewReader(*raw))
	decoder.UseNumber()
	if !json.Valid([]byte(*raw)) {
		return nil, nil
	}
	err := decoder.Decode(&value)
	return value, err
}

func approvalConflict(detail string) error { return RuleError{Status: 409, Detail: detail} }
func approvalInputError(detail string) error {
	return approvalConflict("无法验证审批输入：" + detail)
}

func prepareApprovalManifest(ctx context.Context, tx pgx.Tx, approval, id, project, actor string, decided time.Time, payload, stored, storedHash *string) (*approvalManagedRun, *string, *string, error) {
	run := approvalManagedRun{ID: id}
	err := tx.QueryRow(ctx, `SELECT project_id::text,work_item_id::text,repository_id::text,context_bundle_id::text,workspace_path,user_id::text,status,input_version FROM agent_runs WHERE id=$1::uuid AND approval_request_id=$2::uuid`, id, approval).Scan(&run.Project, &run.WorkItem, &run.Repository, &run.Bundle, &run.Workspace, &run.User, &run.Status, &run.InputVersion)
	if err == pgx.ErrNoRows {
		return nil, nil, nil, nil
	}
	if err != nil {
		return nil, nil, nil, err
	}
	if run.Status != "awaiting_approval" {
		return nil, nil, nil, approvalConflict("Agent 运行已离开审批等待状态，请为新运行重新审批")
	}
	old, err := approvalJSONMap(stored)
	if err != nil || old == nil || storedHash == nil {
		return nil, nil, nil, approvalConflict("受管审批缺少有效的精确动作清单，请重新发起运行")
	}
	_, hash, err := approvalManifestHash(old)
	if err != nil || hash != *storedHash {
		return nil, nil, nil, approvalConflict("受管审批缺少有效的精确动作清单，请重新发起运行")
	}
	current, err := buildManagedApprovalManifest(ctx, tx, &run, payload)
	if err != nil {
		return nil, nil, nil, err
	}
	delete(old, "approved_by")
	delete(old, "approved_at")
	oldJSON, _, err := approvalManifestHash(old)
	if err != nil {
		return nil, nil, nil, err
	}
	currentJSON, _, err := approvalManifestHash(current)
	if err != nil {
		return nil, nil, nil, err
	}
	if oldJSON != currentJSON {
		return nil, nil, nil, approvalConflict("审批动作、输入版本、审查记录或文件树已变化，请重新发起审批")
	}
	old["approved_by"] = actor
	old["approved_at"] = approvalTime(decided)
	raw, digest, err := approvalManifestHash(old)
	return &run, &raw, &digest, err
}

func approvalTime(t time.Time) string {
	if t.Nanosecond() == 0 {
		return t.Format("2006-01-02T15:04:05")
	}
	return t.Format("2006-01-02T15:04:05.000000")
}

func approvalText(value any) *string {
	text, ok := value.(string)
	if !ok {
		return nil
	}
	return &text
}

func approvalFirst(values ...*string) *string {
	for _, value := range values {
		if value != nil {
			return value
		}
	}
	return nil
}

// buildManagedApprovalManifest captures the run, tool arguments, and applicable repository or artifact evidence for hashing and later revalidation.
func buildManagedApprovalManifest(ctx context.Context, q Querier, run *approvalManagedRun, payload *string) (map[string]any, error) {
	p, err := approvalJSONMap(payload)
	if err != nil || p == nil {
		return nil, approvalInputError("受管审批缺少结构化动作。")
	}
	action, ok := p["tool"].(string)
	args, valid := p["arguments"].(map[string]any)
	if !ok || action == "" || !valid {
		return nil, approvalInputError("受管审批动作不完整。")
	}
	project := approvalFirst(approvalText(args["project_id"]), run.Project)
	repo := approvalFirst(approvalText(args["repository_id"]), approvalText(p["target_repository_id"]), run.Repository)
	branch := approvalFirst(approvalText(args["target_branch"]), approvalText(args["base_branch"]), approvalText(args["branch"]))
	var defaultBranch *string
	if repo != nil {
		if !automationUUID(*repo) {
			return nil, approvalInputError("目标仓库引用无效。")
		}
		err = q.QueryRow(ctx, `SELECT default_branch FROM repositories WHERE id=$1::uuid AND project_id IS NOT DISTINCT FROM $2::uuid`, repo, run.Project).Scan(&defaultBranch)
		if err == pgx.ErrNoRows {
			return nil, approvalInputError("目标仓库不属于当前项目。")
		}
		if err != nil {
			return nil, err
		}
	}
	branch = approvalFirst(branch, defaultBranch)
	snapshot := approvalText(p["snapshot_id"])
	var review *string
	if snapshot != nil && *snapshot != "" && run.Project != nil {
		if err = q.QueryRow(ctx, `SELECT (SELECT id::text FROM review_records WHERE project_id=$1::uuid AND snapshot_ref=$2 ORDER BY created_at DESC LIMIT 1)`, run.Project, snapshot).Scan(&review); err != nil {
			return nil, err
		}
	} else {
		snapshot = nil
	}
	bundleHash, err := approvalBundleHash(ctx, q, run)
	if err != nil {
		return nil, err
	}
	artifact, err := approvalArtifact(ctx, q, run, args["coding_agent_run_id"])
	if err != nil {
		return nil, err
	}
	if action == "open_pr" && args["remote_publish"] == true && artifact == nil {
		return nil, approvalInputError("远端发布需要受信任的编码产物。")
	}
	workspace := run.Workspace
	if action == "open_pr" && args["remote_publish"] == true && artifact != nil {
		if err := q.QueryRow(ctx, `SELECT workspace_path FROM coding_agent_runs WHERE id=$1::uuid`, artifact["run_id"]).Scan(&workspace); err != nil {
			return nil, err
		}
	}
	tree, err := approvalTree(ctx, workspace)
	if err != nil {
		return nil, err
	}
	return map[string]any{"version": 1, "policy_version": "agent-tool-approval/v1", "run_id": run.ID, "project_id": run.Project, "work_item_id": run.WorkItem, "input_version": run.InputVersion, "context_bundle_id": run.Bundle, "context_bundle_hash": bundleHash, "action": map[string]any{"tool": action, "arguments": args}, "target": map[string]any{"project_id": project, "repository_id": repo, "branch": branch, "default_branch": defaultBranch, "remote_publish": action == "open_pr" && args["remote_publish"] == true}, "artifact": artifact, "tree_digest": tree, "review_id": review, "review_snapshot_id": snapshot}, nil
}

func approvalBundleHash(ctx context.Context, q Querier, run *approvalManagedRun) (*string, error) {
	if run.Bundle == nil {
		return nil, nil
	}
	var raw, expected string
	err := q.QueryRow(ctx, `SELECT bundle::text,input_hash FROM context_bundles WHERE id=$1::uuid AND project_id=$2::uuid`, run.Bundle, run.Project).Scan(&raw, &expected)
	if err == pgx.ErrNoRows {
		return nil, approvalInputError("运行固定事项快照不存在或项目不匹配。")
	}
	if err != nil {
		return nil, err
	}
	value, err := approvalJSONMap(&raw)
	entries, ok := value["entries"].([]any)
	if err != nil || !ok {
		return nil, approvalInputError("运行固定事项快照格式无效。")
	}
	material := map[string]any{}
	for _, key := range []string{"schema_version", "task", "authorization", "allowed_actions", "budget"} {
		v, present := value[key]
		if !present {
			return nil, approvalInputError("运行固定事项快照摘要无法验证。")
		}
		material[key] = v
	}
	trimmed := make([]map[string]any, 0, len(entries))
	for _, entry := range entries {
		fields, ok := entry.(map[string]any)
		if !ok {
			return nil, approvalInputError("运行固定事项快照摘要无法验证。")
		}
		item := map[string]any{}
		for _, key := range []string{"kind", "ref", "version", "sha256"} {
			v, present := fields[key]
			if !present {
				return nil, approvalInputError("运行固定事项快照摘要无法验证。")
			}
			item[key] = v
		}
		trimmed = append(trimmed, item)
	}
	material["entries"] = trimmed
	_, hash, err := approvalManifestHash(material)
	if err != nil {
		return nil, approvalInputError("运行固定事项快照摘要无法验证。")
	}
	if hash != expected {
		return nil, approvalInputError("运行固定事项快照内容与摘要不匹配。")
	}
	return &hash, nil
}

func approvalArtifact(ctx context.Context, q Querier, run *approvalManagedRun, value any) (map[string]any, error) {
	if value == nil {
		return nil, nil
	}
	id := approvalText(value)
	if id == nil || !automationUUID(*id) {
		return nil, approvalInputError("编码运行引用无效。")
	}
	var repo *string
	var version *string
	err := q.QueryRow(ctx, `SELECT repository_id::text,input_version FROM coding_agent_runs WHERE id=$1::uuid AND parent_run_id=$2::uuid AND project_id IS NOT DISTINCT FROM $3::uuid AND user_id=$4::uuid AND ($5::uuid IS NULL OR repository_id=$5)`, id, run.ID, run.Project, run.User, run.Repository).Scan(&repo, &version)
	if err == pgx.ErrNoRows {
		return nil, approvalInputError("编码产物不属于当前运行、项目或发起人。")
	}
	if err != nil {
		return nil, err
	}
	var actualRepo *string
	var actualVersion *string
	var result json.RawMessage
	err = q.QueryRow(ctx, `SELECT repository_id::text,input_version,json_build_object('id',id,'run_id',run_id,'attempt',attempt,'repository_id',repository_id,'input_version',input_version,'trust_source',trust_source,'kind',kind,'sha256',sha256,'target_tree',target_tree) FROM delivery_artifacts WHERE run_id=$1::uuid AND project_id=$2::uuid AND created_by=$3::uuid AND trust_source='trusted_runner' ORDER BY attempt DESC,created_at DESC LIMIT 1`, id, run.Project, run.User).Scan(&actualRepo, &actualVersion, &result)
	if err == pgx.ErrNoRows {
		return nil, approvalInputError("编码运行缺少受信任的交付产物。")
	}
	if err != nil {
		return nil, err
	}
	if !approvalSameString(actualVersion, version) || !approvalSameString(repo, actualRepo) {
		return nil, approvalInputError("受信任交付产物与编码运行输入不匹配。")
	}
	raw := string(result)
	return approvalJSONMap(&raw)
}

func approvalSameString(a, b *string) bool {
	if a == nil || b == nil {
		return a == b
	}
	return *a == *b
}

func approvalTree(ctx context.Context, workspace *string) (*string, error) {
	if workspace == nil || *workspace == "" {
		return nil, nil
	}
	info, err := os.Stat(*workspace)
	if err != nil || !info.IsDir() {
		return nil, approvalInputError("审批工作区不存在，无法验证文件树。")
	}
	if out, err := exec.CommandContext(ctx, "git", "-C", *workspace, "add", "-A").CombinedOutput(); err != nil {
		return nil, approvalInputError(strings.TrimSpace(string(out)))
	}
	out, err := exec.CommandContext(ctx, "git", "-C", *workspace, "write-tree").Output()
	if err != nil {
		return nil, approvalInputError("无法计算审批工作区文件树。")
	}
	digest := strings.TrimSpace(string(out))
	if digest == "" {
		return nil, approvalInputError("审批工作区文件树摘要为空。")
	}
	return &digest, nil
}

func enqueueApprovalResume(ctx context.Context, q Querier, run *approvalManagedRun, id, project, actor string, decided time.Time, payload, description *string) error {
	if run.Project == nil || *run.Project != project {
		return nil
	}
	hash, err := approvalResumeHash(run, id, project, actor, decided, payload, description)
	if err != nil {
		return err
	}
	data := map[string]any{"kind": "approval_resume", "run_id": run.ID, "approval_id": id, "user_id": actor, "input_hash": hash}
	_, err = q.Exec(ctx, `INSERT INTO execution_jobs(id,project_id,agent_run_id,lineage_status,action,idempotency_key,payload,status,cancel_requested,attempt_count,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'bound','agent_run',$3,$4::json,'pending',false,0,now(),now()) ON CONFLICT(action,idempotency_key) DO NOTHING`, project, run.ID, "approval_resume:"+id, data)
	return err
}
