package store

import (
	"context"
	"encoding/json"
	"fmt"
	"strings"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

const SDLCDraftKind = "sdlc"
const SDLCGenerationMode = "deterministic_template"

// SDLCRequirement describes a requirement in a proposed SDLC plan.
type SDLCRequirement struct {
	ItemID             string  `json:"item_id"`
	ParentItemID       *string `json:"parent_item_id"`
	Title              string  `json:"title"`
	Description        string  `json:"description"`
	Type               string  `json:"type"`
	Priority           string  `json:"priority"`
	BusinessValue      string  `json:"business_value"`
	ValueOutcome       string  `json:"value_outcome"`
	ValueMetric        string  `json:"value_metric"`
	Stakeholder        string  `json:"stakeholder"`
	AcceptanceCriteria string  `json:"acceptance_criteria"`
}

// SDLCTest describes a proposed test and its links to plan requirements.
type SDLCTest struct {
	ItemID            string `json:"item_id"`
	RequirementItemID string `json:"requirement_item_id"`
	Title             string `json:"title"`
	Description       string `json:"description"`
	Steps             string `json:"steps"`
	ExpectedResult    string `json:"expected_result"`
	Type              string `json:"type"`
	Priority          string `json:"priority"`
}

// SDLCPayload holds the proposed SDLC plan stored in an AI draft.
type SDLCPayload struct {
	RawText       string            `json:"raw_text"`
	ValueOutcome  string            `json:"value_outcome"`
	ValueMetric   string            `json:"value_metric"`
	Stakeholder   string            `json:"stakeholder"`
	BusinessValue string            `json:"business_value"`
	Requirements  []SDLCRequirement `json:"requirements"`
	TestCases     []SDLCTest        `json:"test_cases"`
}

// SDLCUpdate carries changes to an SDLC draft and the expected revision.
type SDLCUpdate struct {
	ExpectedRevision int               `json:"expected_revision"`
	ValueOutcome     *string           `json:"value_outcome"`
	ValueMetric      *string           `json:"value_metric"`
	Stakeholder      *string           `json:"stakeholder"`
	BusinessValue    *string           `json:"business_value"`
	Requirements     []SDLCRequirement `json:"requirements"`
	TestCases        []SDLCTest        `json:"test_cases"`
}

// BuildSDLCPlan assembles the proposed requirements and tests into a plan for review.
func BuildSDLCPlan(text string) SDLCPayload {
	text = strings.TrimSpace(text)
	normalized := strings.Join(strings.Fields(text), " ")
	outcome := truncate(normalized, 80)
	for _, separator := range []string{"，", ",", "。", ".", "；", ";"} {
		if left, _, found := strings.Cut(normalized, separator); found {
			outcome = strings.TrimSpace(left)
			if outcome == "" {
				outcome = normalized
			}
			break
		}
	}
	for _, prefix := range []string{"希望", "需要", "实现"} {
		if strings.HasPrefix(outcome, prefix) {
			outcome = strings.TrimPrefix(outcome, prefix)
			break
		}
	}
	if outcome == "" {
		outcome = "提升业务价值"
	}
	metric := "目标达成率"
	for _, entry := range [][2]string{{"续费", "续费率"}, {"转化", "转化率"}, {"成本", "人工处理成本"}, {"效率", "处理时长"}, {"满意", "满意度"}, {"质量", "缺陷率"}, {"发布", "发布成功率"}} {
		if strings.Contains(text, entry[0]) {
			metric = entry[1]
			break
		}
	}
	stakeholder := "业务干系人"
	for _, candidate := range []string{"企业客户", "客户成功团队", "采购经理", "运营负责人", "研发经理", "客服主管", "财务负责人", "用户", "客户"} {
		if strings.Contains(text, candidate) {
			stakeholder = candidate
			break
		}
	}
	business := fmt.Sprintf("围绕“%s”，通过可验证的解决方案减少浪费、提升业务结果。", outcome)
	requirements := []SDLCRequirement{
		{Title: "业务目标：" + outcome, Description: text, Type: "business", Priority: "high", AcceptanceCriteria: metric + "相对当前基线有可观测改善，并能在价值地图中追踪。"},
		{Title: "干系人诉求：" + stakeholder + "需要可感知的价值改善", Description: "明确" + stakeholder + "在该目标下的场景、痛点、决策标准和验收方式。", Type: "stakeholder", Priority: "high", ParentItemID: nullableString("req-1"), AcceptanceCriteria: stakeholder + "确认场景、指标和验收标准完整。"},
		{Title: "解决方案：支撑" + outcome + "的核心能力", Description: "交付最小可用能力，采集" + metric + "并支持后续验证。", Type: "solution_functional", Priority: "high", ParentItemID: nullableString("req-2"), AcceptanceCriteria: "核心路径可用，" + metric + "埋点完整，异常路径有提示和恢复方案。"},
		{Title: "过渡方案：上线、迁移与价值验证准备", Description: "准备灰度发布、数据口径、培训/通知和回滚方案，确保从交付过渡到价值验证。", Type: "transition", Priority: "medium", ParentItemID: nullableString("req-1"), AcceptanceCriteria: "灰度、回滚、数据看板和干系人验收节奏已确认。"},
	}
	for i := range requirements {
		req := &requirements[i]
		req.ItemID = fmt.Sprintf("req-%d", i+1)
		req.BusinessValue, req.ValueOutcome, req.ValueMetric, req.Stakeholder = business, outcome, metric, stakeholder
	}
	tests := []SDLCTest{
		{ItemID: "tc-1", RequirementItemID: "req-3", Title: "验证" + outcome + "核心路径", Description: "覆盖主要成功路径，确认解决方案能支撑业务目标。", Steps: "1. 准备" + stakeholder + "典型场景数据\n2. 执行核心流程\n3. 检查结果和" + metric + "埋点", ExpectedResult: "流程成功完成，" + metric + "数据被记录，可进入价值地图验证。", Priority: "high", Type: "functional"},
		{ItemID: "tc-2", RequirementItemID: "req-3", Title: "验证" + outcome + "异常和回退路径", Description: "覆盖异常输入、系统失败或指标采集失败时的恢复能力。", Steps: "1. 构造异常条件\n2. 执行业务流程\n3. 检查提示、回滚和审计记录", ExpectedResult: "用户得到明确反馈，系统保持一致性，风险可追踪。", Priority: "medium", Type: "integration"},
	}
	return SDLCPayload{RawText: text, ValueOutcome: outcome, ValueMetric: metric, Stakeholder: stakeholder, BusinessValue: business, Requirements: requirements, TestCases: tests}
}

// graph builds the requirement and test relationships used to represent an SDLC plan.
func (p SDLCPayload) graph() (map[string]SDLCRequirement, error) {
	if len(p.Requirements) == 0 {
		return nil, aiRefusal(422, "SDLC 草稿至少需要一个需求条目")
	}
	nodes := map[string]SDLCRequirement{}
	for _, r := range p.Requirements {
		if _, exists := nodes[r.ItemID]; r.ItemID == "" || exists || strings.TrimSpace(r.Title) == "" {
			return nil, aiRefusal(422, "需求条目 ID 或标题无效")
		}
		switch r.Type {
		case "business", "stakeholder", "solution_functional", "solution_non_functional", "transition":
		default:
			return nil, aiRefusal(422, "无效的需求类型")
		}
		nodes[r.ItemID] = r
	}
	for _, r := range p.Requirements {
		visited := map[string]bool{r.ItemID: true}
		for parent := r.ParentItemID; parent != nil; {
			node, ok := nodes[*parent]
			if !ok {
				return nil, aiRefusal(422, "父需求不存在")
			}
			if visited[*parent] {
				return nil, aiRefusal(422, "需求父子关系中检测到循环依赖")
			}
			visited[*parent] = true
			parent = node.ParentItemID
		}
	}
	testIDs := map[string]bool{}
	for _, tc := range p.TestCases {
		if tc.ItemID == "" || testIDs[tc.ItemID] || strings.TrimSpace(tc.Title) == "" {
			return nil, aiRefusal(422, "测试用例 ID 或标题无效")
		}
		testIDs[tc.ItemID] = true
		if _, ok := nodes[tc.RequirementItemID]; !ok {
			return nil, aiRefusal(422, "测试用例关联了不存在的需求")
		}
		switch tc.Type {
		case "functional", "integration", "performance", "security", "unit":
		default:
			return nil, aiRefusal(422, "无效的测试用例类型")
		}
	}
	return nodes, nil
}

// CreateSDLCDraft stores a proposed SDLC plan for review.
func (s *Store) CreateSDLCDraft(ctx context.Context, p authz.Principal, project string, payload SDLCPayload) (RefinementDraft, error) {
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, &project, authz.ResourceRequirements, authz.ActionCreate); err != nil {
		return RefinementDraft{}, err
	}
	if err := s.ensureOrgProject(ctx, p, project); err != nil {
		return RefinementDraft{}, err
	}
	raw, err := json.Marshal(payload)
	if err != nil {
		return RefinementDraft{}, err
	}
	return insertCoreAIDraft(ctx, s.pool, RefinementDraft{ProjectID: project, CreatedBy: p.UserID, Kind: SDLCDraftKind, Payload: raw, GenerationMode: nullableString(SDLCGenerationMode), GenerationModel: nullableString("template:deterministic_v1"), PromptVersion: "v1"})
}

// GetSDLCDraft loads an SDLC draft through the project access checks.
func (s *Store) GetSDLCDraft(ctx context.Context, p authz.Principal, id string) (RefinementDraft, error) {
	return loadCoreDraft(ctx, s.pool, p, id, SDLCDraftKind, authz.ResourceRequirements, authz.ActionView, false)
}

// UpdateSDLCDraft updates a pending plan after checking edit access and the expected revision.
func (s *Store) UpdateSDLCDraft(ctx context.Context, p authz.Principal, id string, input SDLCUpdate) (RefinementDraft, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return RefinementDraft{}, err
	}
	defer tx.Rollback(ctx)
	draft, err := loadCoreDraft(ctx, tx, p, id, SDLCDraftKind, authz.ResourceRequirements, authz.ActionEdit, true)
	if err != nil {
		return draft, err
	}
	if draft.Status != "pending" || draft.Revision != input.ExpectedRevision {
		return draft, aiRefusal(409, "草稿版本冲突或已处理")
	}
	var payload SDLCPayload
	if err := json.Unmarshal(draft.Payload, &payload); err != nil {
		return draft, err
	}
	if input.TestCases == nil {
		return draft, aiRefusal(422, "缺少测试用例列表")
	}
	payload.Requirements, payload.TestCases = input.Requirements, input.TestCases
	for i := range payload.Requirements {
		req := &payload.Requirements[i]
		if req.Type == "" {
			req.Type = "solution_functional"
		}
		if req.Priority == "" {
			req.Priority = "medium"
		}
	}
	for i := range payload.TestCases {
		tc := &payload.TestCases[i]
		if tc.Type == "" {
			tc.Type = "functional"
		}
		if tc.Priority == "" {
			tc.Priority = "medium"
		}
	}
	for _, pair := range [][2]*string{{&payload.ValueOutcome, input.ValueOutcome}, {&payload.ValueMetric, input.ValueMetric}, {&payload.Stakeholder, input.Stakeholder}, {&payload.BusinessValue, input.BusinessValue}} {
		if pair[1] != nil {
			*pair[0] = *pair[1]
		}
	}
	if _, err := payload.graph(); err != nil {
		return draft, err
	}
	draft, err = reviseCoreAIDraft(ctx, tx, draft, payload)
	if err != nil {
		return draft, err
	}
	return draft, tx.Commit(ctx)
}

// DecideSDLCDraft records the review decision and applies approved plan changes through the shared draft workflow.
func (s *Store) DecideSDLCDraft(ctx context.Context, p authz.Principal, id string, input DecisionInput) (DecisionOutcome, error) {
	action := authz.ActionView
	if input.Decision == "accept" {
		action = authz.ActionCreate
	}
	return s.decideCoreDraft(ctx, p, id, SDLCDraftKind, authz.ResourceRequirements, action, input,
		func(ctx context.Context, tx pgx.Tx, p authz.Principal, draft RefinementDraft) ([]map[string]any, error) {
			var payload SDLCPayload
			if err := json.Unmarshal(draft.Payload, &payload); err != nil {
				return nil, err
			}
			return s.writeSDLCRecords(ctx, tx, p, draft.ProjectID, payload, "ai_sdlc_draft")
		}, func(ctx context.Context, tx pgx.Tx, id string) (string, error) {
			var kind string
			err := tx.QueryRow(ctx, `SELECT CASE WHEN EXISTS(SELECT 1 FROM test_cases WHERE id=$1::uuid) THEN 'test_case' ELSE 'work_item' END`, id).Scan(&kind)
			return kind, err
		})
}

// ApplySDLCPlan creates the plan's work items, tests, and links in the supplied transaction.
func (s *Store) ApplySDLCPlan(ctx context.Context, p authz.Principal, project string, payload SDLCPayload) ([]map[string]any, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	if err := authz.EnsureProjectPermission(ctx, tx, p, &project, authz.ResourceProjects, authz.ActionEdit); err != nil {
		return nil, err
	}
	if err := s.ensureOrgProjectQ(ctx, tx, p, project); err != nil {
		return nil, err
	}
	created, err := s.writeSDLCRecords(ctx, tx, p, project, payload, "ai_sdlc_orchestrator")
	if err != nil {
		return nil, err
	}
	return created, tx.Commit(ctx)
}

// writeSDLCRecords creates the SDLC plan's requirements, work items and test
// cases inside the caller's transaction after checking project edit access and
// the strict-organization boundary for the target project.
func (s *Store) writeSDLCRecords(ctx context.Context, tx pgx.Tx, p authz.Principal, project string, payload SDLCPayload, source string) ([]map[string]any, error) {
	if err := authz.EnsureProjectPermission(ctx, tx, p, &project, authz.ResourceWorkItems, authz.ActionCreate); err != nil {
		return nil, err
	}
	if err := s.ensureOrgProjectQ(ctx, tx, p, project); err != nil {
		return nil, err
	}
	if len(payload.TestCases) > 0 {
		if err := authz.EnsureProjectPermission(ctx, tx, p, &project, authz.ResourceTesting, authz.ActionCreate); err != nil {
			return nil, err
		}
	}
	nodes, err := payload.graph()
	if err != nil {
		return nil, err
	}
	created := []map[string]any{}
	ids := map[string]string{}
	var create func(SDLCRequirement) (string, error)
	create = func(req SDLCRequirement) (string, error) {
		if id, ok := ids[req.ItemID]; ok {
			return id, nil
		}
		kind := "epic"
		var parentID *string
		if req.ParentItemID != nil {
			parent := nodes[*req.ParentItemID]
			kind = "story"
			if parent.ParentItemID != nil {
				kind = "subtask"
			}
			id, err := create(parent)
			if err != nil {
				return "", err
			}
			parentID = &id
		}
		priority := req.Priority
		switch priority {
		case "critical", "high", "medium", "low":
		default:
			priority = "medium"
		}
		item, err := s.CreateWorkItemTx(ctx, tx, p.UserID, p.IsAdmin, WorkItemCreate{Entrypoint: "ai_sdlc_adoption", Title: req.Title, Description: &req.Description, Type: kind, Status: "needs_triage", Priority: priority, ProjectID: &project, ParentID: parentID, RequirementKind: &req.Type, AcceptanceCriteria: &req.AcceptanceCriteria, BusinessValue: &req.BusinessValue, ValueOutcome: &req.ValueOutcome, ValueMetric: &req.ValueMetric, Stakeholder: &req.Stakeholder, SourceSummary: &source, Tags: nullableString("value:" + req.ValueOutcome + ", metric:" + req.ValueMetric + ", persona:" + req.Stakeholder + ", requirement_type:" + req.Type)})
		if err != nil {
			return "", err
		}
		ids[req.ItemID] = item.ID
		created = append(created, map[string]any{"id": item.ID, "kind": "work_item"})
		return item.ID, nil
	}
	for _, req := range payload.Requirements {
		if _, err := create(req); err != nil {
			return nil, err
		}
	}
	for _, tc := range payload.TestCases {
		var id string
		err := tx.QueryRow(ctx, `INSERT INTO test_cases (id,project_id,work_item_id,title,description,steps,expected_result,priority,type,ai_generated,status,covered_acceptance_item_ids) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3,$4,$5,$6,$7,$8,true,'draft','[]'::json) RETURNING id::text`, project, ids[tc.RequirementItemID], tc.Title, tc.Description, tc.Steps, tc.ExpectedResult, tc.Priority, tc.Type).Scan(&id)
		if err != nil {
			return nil, err
		}
		created = append(created, map[string]any{"id": id, "kind": "test_case"})
	}
	return created, nil
}
