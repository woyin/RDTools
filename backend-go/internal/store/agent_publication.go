package store

import (
	"context"
	"encoding/json"
	"strings"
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
