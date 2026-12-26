package store

import (
	"context"
	"encoding/json"
	"errors"
	"strconv"
	"strings"

	"github.com/jackc/pgx/v5"
)

// AgentPublication is the validated, durable external effect of an approved run.
// Token is process-local and must never be placed in a receipt or checkpoint.
type AgentPublication struct {
	ID, Status, Artifact, RepositoryPath, Workspace, SourceHead, TargetTree string
	Branch, TargetBranch, Marker, Title, Token, PRURL, PublishedHead        string
}

// PrepareAgentPublication commits the intent before any remote operation. The
// caller retains NO KEY UPDATE locks on the approval/run while this transaction
// performs the same publication authorization checks as the delivery API.
func (s *Store) PrepareAgentPublication(ctx context.Context, binding ApprovalResumeBinding) (AgentPublication, error) {
	var result AgentPublication
	if binding.Tool != "open_pr" || !binding.RemotePublish {
		return result, deliveryConflict("审批未授权远端发布")
	}
	target := integrationObject(binding.Manifest["target"])
	artifact := integrationObject(binding.Manifest["artifact"])
	title, ok := binding.Arguments["title"].(string)
	if !ok || strings.TrimSpace(title) == "" {
		return result, deliveryConflict("发布标题不能为空")
	}
	input := DeliveryPublicationInput{Operation: "agent-approval:" + binding.ApprovalID, Project: binding.ProjectID, Repository: integrationText(target["repository_id"]), Artifact: integrationText(artifact["id"]), Approval: binding.ApprovalID, Branch: integrationText(target["branch"])}
	raw, err := s.createDeliveryPublication(ctx, binding.Approver, input, binding.RunID)
	if err != nil {
		return result, err
	}
	var intent map[string]any
	if err = json.Unmarshal(raw, &intent); err != nil {
		return result, err
	}
	result.ID, result.Status, result.Artifact = integrationText(intent["id"]), integrationText(intent["status"]), input.Artifact
	result.Branch, result.TargetBranch, result.Marker = integrationText(intent["publication_branch"]), input.Branch, integrationText(intent["external_marker"])
	result.PRURL, result.PublishedHead = integrationText(intent["provider_pr_url"]), integrationText(intent["head_revision"])
	result.Title = strings.TrimSpace(title)
	if result.Status == "succeeded" {
		return result, nil
	}
	// Verify the persisted bytes and the coding workspace, not just metadata.
	receipt, _, err := s.ReadDeliveryArtifact(ctx, binding.Initiator, input.Artifact)
	if err != nil {
		return result, err
	}
	var metadata map[string]any
	if err = json.Unmarshal(receipt.Metadata, &metadata); err != nil {
		return result, err
	}
	result.SourceHead, result.TargetTree = integrationText(metadata["head_revision"]), integrationText(metadata["target_tree"])
	err = s.pool.QueryRow(ctx, `SELECT workspace_path FROM coding_agent_runs WHERE id=$1::uuid`, integrationText(metadata["run_id"])).Scan(&result.Workspace)
	if err != nil {
		return result, err
	}
	tree, err := approvalTree(ctx, &result.Workspace)
	if err != nil {
		return result, err
	}
	if tree == nil || *tree != result.TargetTree {
		return result, deliveryConflict("编码工作区与批准产物文件树不匹配")
	}
	context, err := s.deliveryCheckContext(ctx, result.ID)
	if err != nil {
		return result, err
	}
	if integrationText(intent["provider"]) != "github.com" || context.Integration == "" {
		return result, deliveryConflict("缺少此仓库的GitHub发布集成")
	}
	result.RepositoryPath = ciRepositoryKey(context.URL)
	parts := strings.Split(result.RepositoryPath, "/")
	if len(parts) != 2 || parts[0] == "" || parts[1] == "" {
		return result, deliveryConflict("GitHub仓库路径无效")
	}
	result.Token = integrationText(integrationFirst(context.Config["token"], context.Config["access_token"]))
	if strings.TrimSpace(result.Token) == "" || len(result.Token) > 8192 {
		return result, deliveryConflict("GitHub发布集成缺少令牌")
	}
	return result, nil
}

// RecordAgentPublicationLinks attaches a succeeded publication's pull request,
// commit and branch to the run's work item in git_work_item_links. It is
// idempotent, project-scoped, and does nothing when the run has no work item or
// no enabled GitHub integration matches the published repository.
func (s *Store) RecordAgentPublicationLinks(ctx context.Context, id string) error {
	c, err := s.deliveryCheckContext(ctx, id)
	if err != nil {
		return err
	}
	if c.Integration == "" || c.PR == nil || c.PRURL == nil || c.Head == nil {
		return nil
	}
	var branch, workItem, manifestRaw *string
	err = s.pool.QueryRow(ctx, `SELECT p.publication_branch,run.work_item_id::text,ar.approval_manifest_json
 FROM delivery_publication_intents p
 JOIN approval_requests ar ON ar.id=p.approval_id
 JOIN agent_runs run ON run.approval_request_id=p.approval_id
 WHERE p.id=$1::uuid`, id).Scan(&branch, &workItem, &manifestRaw)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil
	}
	if err != nil {
		return err
	}
	if workItem == nil || strings.TrimSpace(*workItem) == "" {
		return nil
	}
	prNumber := strconv.Itoa(*c.PR)
	title := "PR #" + prNumber
	if parsed, parseErr := approvalJSONMap(manifestRaw); parseErr == nil {
		if value := strings.TrimSpace(integrationText(integrationObject(integrationObject(parsed["action"])["arguments"])["title"])); value != "" {
			title = value
		}
	}
	rawBranch := ""
	if branch != nil {
		rawBranch = strings.TrimSpace(*branch)
	}
	type publicationLink struct{ kind, external, title, url, branch string }
	links := []publicationLink{
		{"pull_request", prNumber, title, *c.PRURL, rawBranch},
		{"commit", *c.Head, title, *c.PRURL, rawBranch},
	}
	if rawBranch != "" {
		links = append(links, publicationLink{"branch", rawBranch, rawBranch, *c.PRURL, rawBranch})
	}
	metadata, err := json.Marshal(map[string]any{"publication_id": id, "head_revision": *c.Head, "pull_request": prNumber, "branch": rawBranch, "source": "agent_publication"})
	if err != nil {
		return err
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	for _, link := range links {
		if _, err = tx.Exec(ctx, `INSERT INTO git_work_item_links AS current
 (id,integration_id,project_id,work_item_id,link_type,external_id,title,url,branch,metadata)
 VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3::uuid,$4,left($5,255),left($6,500),NULLIF(left($7,2000),''),NULLIF(left($8,255),''),$9::json)
 ON CONFLICT(integration_id,link_type,external_id,work_item_id) DO UPDATE SET
  title=EXCLUDED.title,url=COALESCE(EXCLUDED.url,current.url),branch=COALESCE(EXCLUDED.branch,current.branch),
  metadata=EXCLUDED.metadata,updated_at=now()
 WHERE current.title IS DISTINCT FROM EXCLUDED.title
  OR current.url IS DISTINCT FROM COALESCE(EXCLUDED.url,current.url)
  OR current.branch IS DISTINCT FROM COALESCE(EXCLUDED.branch,current.branch)
  OR current.metadata::jsonb IS DISTINCT FROM EXCLUDED.metadata::jsonb`, c.Integration, c.Project, *workItem, link.kind, link.external, link.title, link.url, link.branch, metadata); err != nil {
			return err
		}
	}
	return tx.Commit(ctx)
}

// RecordAgentPublicationHead binds the remote branch commit before creating a PR.
func (s *Store) RecordAgentPublicationHead(ctx context.Context, id, token, head string) error {
	tag, err := s.pool.Exec(ctx, `UPDATE delivery_publication_intents SET head_revision=$3,provider_head_sha=$3,provider_head_observed_at=timezone('UTC',now()),updated_at=now() WHERE id=$1::uuid AND lease_token=$2::uuid AND lease_expires_at>timezone('UTC',now()) AND status IN('pending','unknown')`, id, token, head)
	if err != nil {
		return err
	}
	if tag.RowsAffected() != 1 {
		return deliveryConflict("发布租约已失效")
	}
	return nil
}
