package mcp

import (
	"context"
	"encoding/json"
	"fmt"
	"regexp"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// resourceUUIDPattern mirrors the API's project id guard so a governance
// resource URI cannot reach the store with a malformed identifier.
var resourceUUIDPattern = regexp.MustCompile(`^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$`)

// ResourceDescriptor advertises an MCP resource exposed to IDE and coding agents.
type ResourceDescriptor struct {
	URI         string `json:"uri"`
	Name        string `json:"name"`
	Description string `json:"description"`
	MimeType    string `json:"mimeType"`
}

// PromptDescriptor advertises a reusable MCP prompt template for AI4Coding governance.
type PromptDescriptor struct {
	Name        string   `json:"name"`
	Description string   `json:"description"`
	Arguments   []string `json:"arguments"`
}

// ListGovernanceResources returns the MCP resources exposing shared contexts and AI4Coding policies.
func (s *Server) ListGovernanceResources() []ResourceDescriptor {
	return []ResourceDescriptor{
		{
			URI:         "rdtools://shared-contexts/{project_id}",
			Name:        "项目共享上下文库（五同原则）",
			Description: "读取项目及项目群的领域规则、接口契约与约束条件，供 AI 编码工具直接使用",
			MimeType:    "application/json",
		},
		{
			URI:         "rdtools://governance/{project_id}/policy",
			Name:        "项目 DoD 门禁策略",
			Description: "读取项目启用的完成定义（DoD）条款与红黄蓝预警阈值",
			MimeType:    "application/json",
		},
		{
			URI:         "rdtools://governance/{project_id}/metrics",
			Name:        "AI4Coding 四项观测基线",
			Description: "读取评审前置时间 P90、待评审存量、14 天返工率与 DoD 拦截次数",
			MimeType:    "application/json",
		},
	}
}

// authorizeGovernanceResource enforces both the project view cell and the
// strict-organization boundary for a governance resource URI. Without the
// identity parameter these resources read every tenant's rows.
func (s *Server) authorizeGovernanceResource(ctx context.Context, p authz.Principal, projectID string) error {
	if !resourceUUIDPattern.MatchString(projectID) {
		return fmt.Errorf("无效的项目 ID: %s", projectID)
	}
	if p.UserID == "" {
		return fmt.Errorf("未认证：缺少调用身份")
	}
	if err := authz.EnsureProjectPermission(ctx, s.db, p, &projectID, authz.ResourceProjects, authz.ActionView); err != nil {
		return err
	}
	return s.db.EnsureProjectOrgAccess(ctx, p, projectID)
}

// ReadGovernanceResource resolves an rdtools:// governance resource URI against
// the store on behalf of an authenticated MCP identity (R2). The caller's
// project permission and strict organization are enforced before any row is
// read, so a credential cannot read another tenant's shared contexts, DoD
// policy or governance metrics by naming its project id.
func (s *Server) ReadGovernanceResource(ctx context.Context, p authz.Principal, uri string) (string, error) {
	if s.db == nil {
		return "", fmt.Errorf("store not configured for resource %s", uri)
	}
	if strings.HasPrefix(uri, "rdtools://shared-contexts/") {
		projectID := strings.TrimPrefix(uri, "rdtools://shared-contexts/")
		if err := s.authorizeGovernanceResource(ctx, p, projectID); err != nil {
			return "", err
		}
		items, err := s.db.ListSharedContextsScoped(ctx, p, projectID, "")
		if err != nil {
			return "", err
		}
		raw, _ := json.MarshalIndent(items, "", "  ")
		return string(raw), nil
	}
	if strings.HasPrefix(uri, "rdtools://governance/") && strings.HasSuffix(uri, "/policy") {
		projectID := strings.TrimSuffix(strings.TrimPrefix(uri, "rdtools://governance/"), "/policy")
		if err := s.authorizeGovernanceResource(ctx, p, projectID); err != nil {
			return "", err
		}
		policy, err := s.db.GetProjectDoDPolicy(ctx, projectID)
		if err != nil {
			return "", err
		}
		raw, _ := json.MarshalIndent(policy, "", "  ")
		return string(raw), nil
	}
	if strings.HasPrefix(uri, "rdtools://governance/") && strings.HasSuffix(uri, "/metrics") {
		projectID := strings.TrimSuffix(strings.TrimPrefix(uri, "rdtools://governance/"), "/metrics")
		if err := s.authorizeGovernanceResource(ctx, p, projectID); err != nil {
			return "", err
		}
		metrics, err := s.db.GetAIGovernanceMetrics(ctx, projectID, 30)
		if err != nil {
			return "", err
		}
		raw, _ := json.MarshalIndent(metrics, "", "  ")
		return string(raw), nil
	}
	return "", fmt.Errorf("未知的资源 URI: %s", uri)
}

// ListGovernancePrompts returns reusable prompt templates for Spec Gate and DoD checks.
func (s *Server) ListGovernancePrompts() []PromptDescriptor {
	return []PromptDescriptor{
		{
			Name:        "spec_gate_check",
			Description: "按五项规格确认清单（问题陈述/可测验收标准/明确不做项/成功指标与埋点/上下文链接）审查需求就绪度",
			Arguments:   []string{"work_item_key", "project_id"},
		},
		{
			Name:        "dod_independent_review",
			Description: "对照项目启用的 DoD 条款执行独立代码评审与 Seen-Red 测试证据核验",
			Arguments:   []string{"work_item_key", "pr_url"},
		},
	}
}
