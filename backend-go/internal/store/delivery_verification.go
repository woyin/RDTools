package store

import (
	"context"
	"encoding/json"
	"fmt"
	"slices"
	"strings"
)

// DeliveryCIVerification carries the comparison between a CI artifact and the expected delivery evidence.
type DeliveryCIVerification struct {
	Status, Head                string
	Expected, Artifact, Warning *string
	CanPromoteDelivery          bool
	Details                     map[string]any
}

// VerifyDeliveryCIArtifact compares the recorded CI artifact with the expected delivery tree.
func (s *Store) VerifyDeliveryCIArtifact(ctx context.Context, artifact *DeliveryArtifactReceipt, user *string, head, status string) (DeliveryCIVerification, error) {
	result := DeliveryCIVerification{Head: head, Status: "unverified"}
	if artifact == nil {
		warning := "未关联任何交付代码快照"
		result.Warning = &warning
		return result, nil
	}
	var metadata struct {
		Head *string `json:"head_revision"`
	}
	if err := json.Unmarshal(artifact.Metadata, &metadata); err != nil {
		return result, err
	}
	result.Expected, result.Artifact = metadata.Head, &artifact.ID
	expected := ""
	if metadata.Head != nil {
		expected = *metadata.Head
	}
	var warning, action string
	changes := make(map[string]any)
	switch {
	case strings.TrimSpace(expected) == "" || !strings.EqualFold(strings.TrimSpace(expected), strings.TrimSpace(head)):
		display := expected
		if result.Expected == nil {
			display = "None"
		}
		warning = fmt.Sprintf("CI 构建提交 (%s) 与交付产物审查版本 (%s) 不一致，判定为过期检查", head, display)
		action, result.Status = "delivery.ci_verification_drift", "stale_revision"
		changes["expected_sha"], changes["ci_head_sha"], changes["warning"] = result.Expected, head, warning
	case slices.Contains([]string{"success", "passed", "succeeded", "successful"}, strings.ToLower(status)):
		warning = "单个 CI 检查通过不能代替必需检查全集验证"
		action, result.Status = "delivery.ci_check_passed", "check_passed"
		changes["head_sha"] = head
		result.Details = map[string]any{"required_check_aggregation": "not_evaluated"}
	default:
		warning = "CI 构建状态为失败: " + status
		action, result.Status = "delivery.ci_failed", "failed"
		changes["head_sha"], changes["ci_status"] = head, status
	}
	changes["verdict"] = result.Status
	result.Warning = &warning
	raw, err := json.Marshal(changes)
	if err != nil {
		return result, err
	}
	_, err = s.pool.Exec(ctx, `INSERT INTO audit_logs (id,user_id,action,entity_type,entity_id,changes,actor_type) VALUES(gen_random_uuid(),$1,$2,'delivery_artifact',$3,$4,'human')`, user, action, artifact.ID, string(raw))
	return result, err
}

// A single check returns evidence only. The required check summary governs delivery.
func (s *Store) PromoteDeliveryWithCICheck(ctx context.Context, user string, artifact *DeliveryArtifactReceipt, head, status string) (bool, DeliveryCIVerification, error) {
	result, err := s.VerifyDeliveryCIArtifact(ctx, artifact, &user, head, status)
	return result.CanPromoteDelivery, result, err
}
