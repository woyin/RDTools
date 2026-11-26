package store

import (
	"context"
	"encoding/json"
	"errors"
	"net/url"
	"reflect"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// DeliveryPublicationInput identifies the project, repository, artifact, approval, and target branch for a publication intent.
type DeliveryPublicationInput struct {
	Operation  string `json:"operation_id"`
	Project    string `json:"project_id"`
	Repository string `json:"repository_id"`
	Artifact   string `json:"artifact_id"`
	Approval   string `json:"approval_id"`
	Branch     string `json:"target_branch"`
}

const deliveryPublicationJSON = `to_jsonb(p)-ARRAY['created_by','request_hash','lease_token','claimed_by','lease_expires_at','last_attempt_at','provider_head_sha','provider_head_observed_at']`

// ListDeliveryPublications requires project approval-view permission and lists matching publication intents.
func (s *Store) ListDeliveryPublications(ctx context.Context, p authz.Principal, project string, status *string, limit int) ([]json.RawMessage, error) {
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, &project, authz.ResourceApprovals, authz.ActionView); err != nil {
		return nil, err
	}
	rows, err := s.pool.Query(ctx, `SELECT `+deliveryPublicationJSON+` FROM delivery_publication_intents p WHERE project_id=$1 AND ($2::text IS NULL OR status=$2) ORDER BY created_at DESC LIMIT $3`, project, status, limit)
	if err != nil {
		return nil, err
	}
	return pgx.CollectRows(rows, pgx.RowTo[json.RawMessage])
}

// GetDeliveryPublication loads an intent and checks approval-view permission for its owning project.
func (s *Store) GetDeliveryPublication(ctx context.Context, p authz.Principal, id string) (json.RawMessage, string, error) {
	var body json.RawMessage
	var project string
	err := s.pool.QueryRow(ctx, `SELECT `+deliveryPublicationJSON+`,project_id FROM delivery_publication_intents p WHERE id=$1`, id).Scan(&body, &project)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, "", ErrNotFound
	}
	if err != nil {
		return nil, "", err
	}
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, &project, authz.ResourceApprovals, authz.ActionView); err != nil {
		return nil, "", err
	}
	return body, project, nil
}

func deliveryConflict(detail string) error {
	return ProjectCRUDDetailError{Status: 409, Detail: detail}
}

// CreateDeliveryPublication authorizes a publication intent and checks its idempotency binding and approved artifact before inserting it.
func (s *Store) CreateDeliveryPublication(ctx context.Context, p authz.Principal, in DeliveryPublicationInput) (json.RawMessage, error) {
	return s.createDeliveryPublication(ctx, p, in, "")
}

func (s *Store) createDeliveryPublication(ctx context.Context, p authz.Principal, in DeliveryPublicationInput, resumeRun string) (json.RawMessage, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	if err := authz.EnsureProjectPermission(ctx, tx, p, &in.Project, authz.ResourceApprovals, authz.ActionApprove); err != nil {
		return nil, err
	}
	_, hash, err := approvalManifestHash(map[string]any{"project_id": in.Project, "repository_id": in.Repository, "artifact_id": in.Artifact, "approval_id": in.Approval, "target_branch": in.Branch})
	if err != nil {
		return nil, err
	}
	lookup := func() (json.RawMessage, error) {
		var result json.RawMessage
		var prior string
		err := tx.QueryRow(ctx, `SELECT `+deliveryPublicationJSON+`,request_hash FROM delivery_publication_intents p WHERE created_by=$1 AND operation_id=$2`, p.UserID, in.Operation).Scan(&result, &prior)
		if err == nil && prior != hash {
			return nil, deliveryConflict("operation_id 已用于不同的发布意图")
		}
		return result, err
	}
	if result, err := lookup(); !errors.Is(err, pgx.ErrNoRows) {
		return result, err
	}
	artifact, host, digest, err := validateDeliveryPublication(ctx, tx, in, resumeRun)
	if err != nil {
		return nil, err
	}
	var body json.RawMessage
	err = tx.QueryRow(ctx, `WITH new_id AS (SELECT gen_random_uuid() AS id) INSERT INTO delivery_publication_intents AS p
 (id,project_id,repository_id,artifact_id,approval_id,created_by,operation_id,request_hash,external_marker,provider,target_branch,publication_branch,head_revision,target_tree,artifact_sha256,workspace_tree_digest)
 SELECT id,$1,$2,$3,$4,$5,$6,$7,'rdtools-publication:'||id,$8,$9,'rdtools/publish/'||replace(id::text,'-',''),$10,$11,$12,$13 FROM new_id
 ON CONFLICT(created_by,operation_id) DO NOTHING RETURNING `+deliveryPublicationJSON, in.Project, in.Repository, in.Artifact, in.Approval, p.UserID, in.Operation, hash, host, in.Branch, artifact["head_revision"], artifact["target_tree"], artifact["sha256"], digest).Scan(&body)
	if errors.Is(err, pgx.ErrNoRows) {
		body, err = lookup()
	}
	if err != nil {
		return nil, err
	}
	return body, tx.Commit(ctx)
}

// validateDeliveryPublication verifies the approval digest, exact action, and artifact lineage before rechecking the approver's permission in the caller's transaction.
func validateDeliveryPublication(ctx context.Context, tx pgx.Tx, in DeliveryPublicationInput, resumeRun string) (map[string]any, string, string, error) {
	fail := func(text string) (map[string]any, string, string, error) { return nil, "", "", deliveryConflict(text) }
	var targetURL, defaultBranch string
	var artifact, approval map[string]any
	var decided *time.Time
	err := tx.QueryRow(ctx, `SELECT r.url,r.default_branch,to_jsonb(a),to_jsonb(ar),ar.decided_at FROM repositories r
 JOIN delivery_artifacts a ON a.project_id=r.project_id AND a.id=$3
 JOIN approval_requests ar ON ar.project_id=r.project_id AND ar.id=$4 WHERE r.id=$1 AND r.project_id=$2`, in.Repository, in.Project, in.Artifact, in.Approval).Scan(&targetURL, &defaultBranch, &artifact, &approval, &decided)
	if errors.Is(err, pgx.ErrNoRows) {
		return fail("发布意图引用的项目、仓库、产物或审批不匹配")
	}
	if err != nil {
		return nil, "", "", err
	}
	var manifest map[string]any
	_ = json.Unmarshal([]byte(integrationText(approval["approval_manifest_json"])), &manifest)
	action := integrationObject(manifest["action"])
	args := integrationObject(action["arguments"])
	var payload map[string]any
	_ = json.Unmarshal([]byte(integrationText(approval["payload_json"])), &payload)
	_, fingerprint, err := approvalManifestHash(manifest)
	if err != nil {
		return nil, "", "", err
	}
	if !deliveryApprovalDecisionMatches(approval, artifact, decided) ||
		!deliveryApprovalManifestMatches(manifest, approval, fingerprint, decided) ||
		!deliveryApprovalActionMatches(action, args, payload, in.Project) {
		return fail("审批未批准或其精确动作清单无效")
	}
	target := integrationObject(manifest["target"])
	binding := integrationObject(manifest["artifact"])
	digest := integrationText(manifest["tree_digest"])
	if !deliveryPublicationTargetMatches(target, binding, in, digest) {
		return fail("批准动作未授权此仓库、目标分支或精确交付产物")
	}
	for _, key := range []string{"id", "kind", "attempt", "sha256", "input_version", "target_tree", "run_id"} {
		if !reflect.DeepEqual(binding[key], artifact[key]) {
			return fail("批准动作未授权此仓库、目标分支或精确交付产物")
		}
	}
	var run, coding map[string]any
	var active bool
	var role string
	err = tx.QueryRow(ctx, `SELECT to_jsonb(r),to_jsonb(c),u.is_active,u.role FROM agent_runs r CROSS JOIN coding_agent_runs c CROSS JOIN users u WHERE r.id=$1 AND c.id=$2 AND u.id=$3`, approval["entity_id"], artifact["run_id"], approval["approver_id"]).Scan(&run, &coding, &active, &role)
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		return nil, "", "", err
	}
	if err != nil ||
		!active ||
		!deliveryPublicationLineageMatches(run, approval, manifest, artifact, coding, args, target, in, resumeRun, defaultBranch) {
		return fail("交付产物来源、审批运行或仓库版本不匹配")
	}
	approver := authz.Principal{UserID: integrationText(approval["approver_id"]), IsAdmin: role == "admin"}
	if err := authz.EnsureProjectPermission(ctx, tx, approver, &in.Project, authz.ResourceApprovals, authz.ActionApprove); err != nil {
		return nil, "", "", err
	}
	host := ""
	if strings.HasPrefix(targetURL, "git@") {
		host, _, _ = strings.Cut(strings.TrimPrefix(targetURL, "git@"), ":")
	} else if parsed, err := url.Parse(targetURL); err == nil {
		host = parsed.Hostname()
	}
	if host == "" {
		return fail("仓库地址无法确定发布目标 provider")
	}
	return artifact, strings.ToLower(host), digest, nil
}

func deliveryApprovalDecisionMatches(approval, artifact map[string]any, decided *time.Time) bool {
	return !(approval["status"] != "approved" ||
		approval["entity_type"] != "custom" ||
		approval["entity_id"] == nil ||
		approval["requester_id"] != artifact["created_by"] ||
		approval["approver_id"] == nil ||
		decided == nil)
}

func deliveryApprovalManifestMatches(manifest, approval map[string]any, fingerprint string, decided *time.Time) bool {
	return !(manifest == nil ||
		fingerprint != approval["approval_manifest_hash"] ||
		manifest["policy_version"] != "agent-tool-approval/v1" ||
		manifest["approved_by"] != approval["approver_id"] ||
		manifest["approved_at"] != approvalTime(*decided))
}

func deliveryApprovalActionMatches(action, args, payload map[string]any, project string) bool {
	return !(action["tool"] != "open_pr" ||
		args["project_id"] != project ||
		!reflect.DeepEqual(action, map[string]any{"tool": payload["tool"], "arguments": payload["arguments"]}))
}

func deliveryPublicationTargetMatches(target, binding map[string]any, in DeliveryPublicationInput, digest string) bool {
	return !(target["remote_publish"] != true ||
		target["project_id"] != in.Project ||
		target["repository_id"] != in.Repository ||
		target["branch"] != in.Branch ||
		binding["trust_source"] != "trusted_runner" ||
		binding["repository_id"] != in.Repository ||
		digest == "" ||
		len(digest) > 64)
}

func deliveryPublicationLineageMatches(run, approval, manifest, artifact, coding, args, target map[string]any, in DeliveryPublicationInput, resumeRun, defaultBranch string) bool {
	return deliveryPublicationRunMatches(run, approval, in, resumeRun) &&
		deliveryPublicationManifestRunMatches(manifest, run) &&
		deliveryPublicationArtifactMatches(artifact, run, in) &&
		deliveryPublicationCodingRunMatches(coding, run, in) &&
		deliveryPublicationSourceMatches(args, coding, artifact, target, in, defaultBranch)
}

func deliveryPublicationRunMatches(run, approval map[string]any, in DeliveryPublicationInput, resumeRun string) bool {
	return !(run["approval_request_id"] != in.Approval ||
		run["project_id"] != in.Project ||
		run["user_id"] != approval["requester_id"] ||
		!(run["status"] == "completed" || (run["id"] == resumeRun && (run["status"] == "awaiting_approval" || run["status"] == "running"))))
}

func deliveryPublicationManifestRunMatches(manifest, run map[string]any) bool {
	return !(manifest["run_id"] != run["id"] ||
		manifest["project_id"] != run["project_id"] ||
		manifest["input_version"] != run["input_version"])
}

func deliveryPublicationArtifactMatches(artifact, run map[string]any, in DeliveryPublicationInput) bool {
	return !(artifact["input_version"] != run["input_version"] ||
		artifact["trust_source"] != "trusted_runner" ||
		artifact["repository_id"] != in.Repository ||
		artifact["created_by"] != run["user_id"])
}

func deliveryPublicationCodingRunMatches(coding, run map[string]any, in DeliveryPublicationInput) bool {
	return !(coding["parent_run_id"] != run["id"] ||
		coding["project_id"] != in.Project ||
		coding["user_id"] != run["user_id"] ||
		coding["repository_id"] != in.Repository ||
		coding["input_version"] != run["input_version"] ||
		coding["status"] != "completed")
}

func deliveryPublicationSourceMatches(args, coding, artifact, target map[string]any, in DeliveryPublicationInput, defaultBranch string) bool {
	return !(args["coding_agent_run_id"] != coding["id"] ||
		(args["repository_id"] != nil && args["repository_id"] != in.Repository) ||
		artifact["target_tree"] == nil ||
		integrationText(artifact["head_revision"]) == "" ||
		target["default_branch"] != defaultBranch)
}
