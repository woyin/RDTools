package store

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/jackc/pgx/v5"
)

const (
	codingPlanMaxTasks       = 8
	codingPlanMaxListItems   = 10
	codingPlanMaxPromptRunes = 20000
	codingPlanDefaultTimeout = 1800
)

// CodingPlanBlocker describes one missing input or unmet gate that prevents a
// coding plan from being ready for review.
type CodingPlanBlocker struct {
	Code    string `json:"code"`
	Field   string `json:"field,omitempty"`
	Clause  string `json:"clause_key,omitempty"`
	Message string `json:"message"`
}

// CodingPlanSpecStatus summarizes the real specification gate completeness.
type CodingPlanSpecStatus struct {
	Source        string   `json:"source"`
	Ready         bool     `json:"ready"`
	MissingFields []string `json:"missing_fields"`
	Revision      int      `json:"revision"`
	Confirmed     bool     `json:"confirmed"`
}

// CodingPlanDoDClause combines one enabled DoD clause with its real check status.
type CodingPlanDoDClause struct {
	Key                 string `json:"key"`
	Label               string `json:"label"`
	Description         string `json:"description"`
	Status              string `json:"status"`
	RequiresIndependent bool   `json:"requires_independent"`
	RequiresSeenRed     bool   `json:"requires_seen_red"`
}

// CodingPlanDoDStatus summarizes the project's DoD policy and real checks.
type CodingPlanDoDStatus struct {
	PolicyEnforced bool                  `json:"policy_enforced"`
	EnabledClauses []string              `json:"enabled_clauses"`
	Clauses        []CodingPlanDoDClause `json:"clauses"`
	MissingClauses []string              `json:"missing_clauses"`
}

// CodingPlanContextStatus summarizes the bounded coding-context bundle.
type CodingPlanContextStatus struct {
	Sources        int  `json:"sources"`
	SharedContexts int  `json:"shared_contexts"`
	Decisions      int  `json:"decisions"`
	WikiItems      int  `json:"wiki_items"`
	Defects        int  `json:"defects"`
	Evidence       int  `json:"evidence"`
	Truncated      bool `json:"truncated"`
	Redacted       bool `json:"redacted"`
}

// CodingPlanTask is one bounded, reviewable step in a coding plan.
type CodingPlanTask struct {
	ID               string   `json:"id"`
	Title            string   `json:"title"`
	Description      string   `json:"description"`
	Constraints      []string `json:"constraints"`
	Tests            []string `json:"tests"`
	Acceptance       []string `json:"acceptance"`
	DoneWhen         []string `json:"done_when"`
	RequiresApproval bool     `json:"requires_approval"`
}

// CodingPlanDraftPayload is a legal payload draft for the existing
// POST /api/v1/projects/{project_id}/coding-agent-runs endpoint.
type CodingPlanDraftPayload struct {
	ProjectID      *string `json:"project_id,omitempty"`
	RepositoryID   *string `json:"repository_id,omitempty"`
	WorkItemID     string  `json:"work_item_id"`
	Prompt         string  `json:"prompt"`
	TimeoutSeconds int     `json:"timeout_seconds"`
}

// CodingPlanDraft describes how the draft payload may be prefilled. It is
// never executed by the plan endpoint and always requires human approval.
type CodingPlanDraft struct {
	Endpoint         string                 `json:"endpoint"`
	Method           string                 `json:"method"`
	Valid            bool                   `json:"valid"`
	RequiresApproval bool                   `json:"requires_approval"`
	Executed         bool                   `json:"executed"`
	Payload          CodingPlanDraftPayload `json:"payload"`
}

// CodingPlan is the read-only, bounded E10 task plan returned for one work item.
type CodingPlan struct {
	WorkItemID       string                  `json:"work_item_id"`
	ProjectID        *string                 `json:"project_id"`
	Revision         int                     `json:"revision"`
	GeneratedAt      time.Time               `json:"generated_at"`
	Status           string                  `json:"status"`
	Ready            bool                    `json:"ready"`
	RequiresApproval bool                    `json:"requires_approval"`
	AutoExecute      bool                    `json:"auto_execute"`
	Spec             CodingPlanSpecStatus    `json:"spec"`
	DoD              CodingPlanDoDStatus     `json:"dod"`
	Context          CodingPlanContextStatus `json:"context"`
	Blockers         []CodingPlanBlocker     `json:"blockers"`
	Objective        string                  `json:"objective"`
	Constraints      []string                `json:"constraints"`
	Tests            []string                `json:"tests"`
	Acceptance       []string                `json:"acceptance"`
	Tasks            []CodingPlanTask        `json:"tasks"`
	Draft            CodingPlanDraft         `json:"draft"`
	Limits           CodingContextLimits     `json:"limits"`
	Truncated        bool                    `json:"truncated"`
	Redacted         bool                    `json:"redacted"`
}

// CodingPlan builds a bounded, reviewable coding task plan from the real spec
// gate, coding context, project DoD policy and existing checks. The caller must
// have checked work-item view access; no execution or approval bypass occurs.
func (s *Store) CodingPlan(ctx context.Context, item WorkItem, viewerID string, isAdmin bool, limit, maxChars int) (CodingPlan, error) {
	limit, maxChars = codingContextBounds(limit, maxChars)
	bundle, err := s.CodingContext(ctx, item, viewerID, isAdmin, limit, maxChars)
	if err != nil {
		return CodingPlan{}, err
	}
	plan := CodingPlan{
		WorkItemID: item.ID, ProjectID: item.ProjectID, Revision: item.Revision,
		GeneratedAt: time.Now().UTC(), RequiresApproval: true, AutoExecute: false,
		Blockers: []CodingPlanBlocker{}, Constraints: []string{}, Tests: []string{},
		Acceptance: []string{}, Tasks: []CodingPlanTask{},
		Limits: CodingContextLimits{MaxItems: limit, MaxChars: maxChars},
	}
	plan.Context = codingPlanContextStatus(bundle)
	plan.Objective = codingPlanObjective(item, bundle, maxChars)
	gate, policy, checks, repoID, err := s.codingPlanInputs(ctx, item)
	if err != nil {
		return CodingPlan{}, err
	}
	plan.Spec = codingPlanSpecStatus(gate)
	plan.DoD = codingPlanDoDStatus(policy, checks)
	plan.Blockers = codingPlanBlockers(item, gate, policy, repoID)
	plan.Constraints = codingPlanConstraints(item, bundle, maxChars)
	plan.Tests = codingPlanTests(bundle, plan.DoD, maxChars)
	plan.Acceptance = codingPlanAcceptance(bundle, plan.DoD, maxChars)
	plan.Tasks = codingPlanTasks(plan)
	plan.Draft = codingPlanDraft(plan, repoID)
	plan.Ready = len(plan.Blockers) == 0
	plan.Status = "blocked"
	if plan.Ready {
		plan.Status = "ready_for_review"
	}
	plan.Truncated = bundle.Truncated
	plan.Redacted = bundle.Redacted || codingPlanItemRedacted(item)
	return plan, nil
}

func (s *Store) codingPlanInputs(ctx context.Context, item WorkItem) (WorkItemSpecGate, ProjectDoDPolicy, []WorkItemDoDCheck, *string, error) {
	gate := WorkItemSpecGate{WorkItemID: item.ID, ContextLinks: []string{}}
	if item.ProjectID == nil {
		finalizeSpecGate(&gate)
		return gate, ProjectDoDPolicy{}, []WorkItemDoDCheck{}, nil, nil
	}
	var err error
	if gate, err = s.GetWorkItemSpecGate(ctx, item.ID); err != nil {
		return gate, ProjectDoDPolicy{}, nil, nil, err
	}
	policy, err := s.GetProjectDoDPolicy(ctx, *item.ProjectID)
	if err != nil {
		return gate, policy, nil, nil, err
	}
	checks, err := s.ListWorkItemDoDChecks(ctx, item.ID)
	if err != nil {
		return gate, policy, checks, nil, err
	}
	repoID, err := s.codingPlanRepository(ctx, *item.ProjectID)
	if err != nil {
		return gate, policy, checks, nil, err
	}
	return gate, policy, checks, repoID, nil
}

func (s *Store) codingPlanRepository(ctx context.Context, projectID string) (*string, error) {
	var id string
	err := s.pool.QueryRow(ctx, `SELECT min(id::text) FROM (SELECT id FROM repositories WHERE project_id=$1::uuid LIMIT 2) candidates HAVING count(*)=1`, projectID).Scan(&id)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &id, nil
}

func codingPlanContextStatus(bundle CodingContext) CodingPlanContextStatus {
	return CodingPlanContextStatus{
		Sources: len(bundle.Sources), SharedContexts: len(bundle.SharedContexts),
		Decisions: len(bundle.Decisions), WikiItems: len(bundle.Wiki.Items),
		Defects: len(bundle.Defects), Evidence: len(bundle.Acceptance.Evidence),
		Truncated: bundle.Truncated, Redacted: bundle.Redacted,
	}
}

func codingPlanSpecStatus(gate WorkItemSpecGate) CodingPlanSpecStatus {
	missing := append([]string{}, gate.MissingFields...)
	if missing == nil {
		missing = []string{}
	}
	return CodingPlanSpecStatus{
		Source: "work_item_spec_gate", Ready: gate.Ready, MissingFields: missing,
		Revision: gate.Revision, Confirmed: gate.ConfirmedAt != nil,
	}
}

func codingPlanDoDStatus(policy ProjectDoDPolicy, checks []WorkItemDoDCheck) CodingPlanDoDStatus {
	status := CodingPlanDoDStatus{
		PolicyEnforced: policy.EnforceOnDone,
		EnabledClauses: append([]string{}, policy.EnabledClauses...),
		Clauses:        []CodingPlanDoDClause{},
		MissingClauses: []string{},
	}
	if status.EnabledClauses == nil {
		status.EnabledClauses = []string{}
	}
	byKey := map[string]WorkItemDoDCheck{}
	for _, check := range checks {
		byKey[check.ClauseKey] = check
	}
	for _, key := range policy.EnabledClauses {
		info, found := findDoDClause(key)
		if !found {
			info = DoDClauseInfo{Key: key, Label: key}
		}
		clause := CodingPlanDoDClause{
			Key: key, Label: info.Label, Description: info.Description, Status: "missing",
			RequiresIndependent: info.RequiresIndependent, RequiresSeenRed: info.RequiresSeenRed,
		}
		if check, exists := byKey[key]; exists {
			clause.Status = check.Status
			if strings.TrimSpace(clause.Status) == "" {
				clause.Status = "pending"
			}
		}
		if clause.Status != "passed" {
			status.MissingClauses = append(status.MissingClauses, key)
		}
		status.Clauses = append(status.Clauses, clause)
	}
	return status
}

func codingPlanBlockers(item WorkItem, gate WorkItemSpecGate, policy ProjectDoDPolicy, repoID *string) []CodingPlanBlocker {
	blockers := []CodingPlanBlocker{}
	if item.ProjectID == nil {
		return append(blockers, CodingPlanBlocker{
			Code: "project_missing", Message: "事项未关联项目，无法读取规格、DoD 或创建编码任务",
		})
	}
	for _, field := range gate.MissingFields {
		blockers = append(blockers, CodingPlanBlocker{
			Code: "spec_missing", Field: field, Message: "规格缺少字段：" + field,
		})
	}
	if policy.RequireSpecGateOnStart && gate.ConfirmedAt == nil {
		blockers = append(blockers, CodingPlanBlocker{
			Code: "spec_unconfirmed", Message: "项目要求启动前确认规格门禁",
		})
	}
	if repoID == nil {
		blockers = append(blockers, CodingPlanBlocker{
			Code: "repository_missing", Message: "请确认目标仓库，若列表为空请先关联仓库",
		})
	}
	return blockers
}

func codingPlanItemRedacted(item WorkItem) bool {
	if item.ExecutionConstraints == nil {
		return false
	}
	_, redacted := RedactCodingContextText(*item.ExecutionConstraints)
	return redacted
}

func codingPlanObjective(item WorkItem, bundle CodingContext, maxChars int) string {
	parts := []string{item.Title}
	if text := strings.TrimSpace(bundle.Spec.ProblemStatement); text != "" {
		parts = append(parts, text)
	} else if text := strings.TrimSpace(bundle.WorkItem.Description); text != "" {
		parts = append(parts, text)
	}
	clean, _, _ := codingContextText(strings.Join(parts, "："), maxChars)
	return clean
}

func codingPlanLines(value string, maxItems, maxChars int) []string {
	out := []string{}
	for _, raw := range strings.FieldsFunc(value, func(r rune) bool { return r == 10 || r == 13 }) {
		raw = strings.TrimSpace(strings.TrimLeft(raw, "-*• 	"))
		if raw == "" {
			continue
		}
		clean, _, _ := codingContextText(raw, maxChars)
		out = append(out, clean)
		if len(out) >= maxItems {
			break
		}
	}
	return out
}

func codingPlanLimitStrings(values []string, maxItems int) []string {
	out := []string{}
	seen := map[string]bool{}
	for _, value := range values {
		value = strings.TrimSpace(value)
		if value == "" || seen[value] {
			continue
		}
		seen[value] = true
		out = append(out, value)
		if len(out) >= maxItems {
			break
		}
	}
	return out
}

func codingPlanConstraints(item WorkItem, bundle CodingContext, maxChars int) []string {
	values := []string{
		"仅生成计划，不自动执行编码任务",
		"执行前必须完成人工审批，不得跳过审批或 DoD 门禁",
	}
	if item.ExecutionConstraints != nil {
		for _, line := range codingPlanLines(*item.ExecutionConstraints, 4, maxChars) {
			values = append(values, "事项约束："+line)
		}
	}
	for _, line := range codingPlanLines(bundle.Spec.NonGoals, 3, maxChars) {
		values = append(values, "非目标："+line)
	}
	for _, shared := range bundle.SharedContexts {
		if len(values) >= 8 {
			break
		}
		if shared.Category == "constraint" || shared.Category == "domain_rule" || shared.Category == "architecture" || shared.Category == "api_contract" {
			values = append(values, "共享约束："+shared.Title+" - "+shared.Content)
		}
	}
	if bundle.Redacted {
		values = append(values, "上下文中的敏感信息已脱敏")
	}
	if bundle.Truncated {
		values = append(values, "上下文已按上限截断")
	}
	return codingPlanLimitStrings(values, codingPlanMaxListItems)
}

func codingPlanClauseTests(dod CodingPlanDoDStatus) []string {
	out := []string{}
	for _, clause := range dod.Clauses {
		switch clause.Key {
		case "independent_seen_red_test":
			out = append(out, "先编写独立验收测试并确认真实失败，记录 seen_red_ref")
		case "contract_verified":
			out = append(out, "执行接口契约校验，确认无幻觉接口")
		case "security_scan_passed":
			out = append(out, "执行安全扫描并确认无高危项")
		case "license_scan_passed":
			out = append(out, "执行依赖与开源许可证扫描")
		}
	}
	return out
}

func codingPlanTests(bundle CodingContext, dod CodingPlanDoDStatus, maxChars int) []string {
	values := []string{}
	for _, line := range codingPlanLines(bundle.Acceptance.SpecCriteria, 4, maxChars) {
		values = append(values, "规格验收测试："+line)
	}
	for _, line := range codingPlanLines(bundle.Acceptance.WorkItemCriteria, 4, maxChars) {
		values = append(values, "事项验收测试："+line)
	}
	values = append(values, codingPlanClauseTests(dod)...)
	if len(values) == 0 {
		values = append(values, "补充并运行覆盖验收标准的自动化测试")
	}
	return codingPlanLimitStrings(values, codingPlanMaxListItems)
}

func codingPlanAcceptance(bundle CodingContext, dod CodingPlanDoDStatus, maxChars int) []string {
	values := []string{}
	for _, line := range codingPlanLines(bundle.Acceptance.SpecCriteria, 4, maxChars) {
		values = append(values, line)
	}
	for _, line := range codingPlanLines(bundle.Acceptance.WorkItemCriteria, 4, maxChars) {
		values = append(values, line)
	}
	for _, clause := range dod.Clauses {
		values = append(values, "DoD "+clause.Label+"："+clause.Description)
	}
	if len(values) == 0 {
		values = append(values, "满足事项验收标准并通过 DoD 门禁")
	}
	return codingPlanLimitStrings(values, codingPlanMaxListItems)
}

func codingPlanCopy(values []string, maxItems int) []string {
	if len(values) > maxItems {
		values = values[:maxItems]
	}
	return append([]string{}, values...)
}

func codingPlanTasks(plan CodingPlan) []CodingPlanTask {
	tasks := []CodingPlanTask{}
	constraints := codingPlanCopy(plan.Constraints, 5)
	tests := codingPlanCopy(plan.Tests, 5)
	acceptance := codingPlanCopy(plan.Acceptance, 5)
	add := func(id, title, desc string, taskTests, taskAcceptance, done []string, approval bool) {
		if len(tasks) >= codingPlanMaxTasks {
			return
		}
		tasks = append(tasks, CodingPlanTask{
			ID: id, Title: title, Description: desc, Constraints: constraints,
			Tests: append([]string{}, taskTests...), Acceptance: append([]string{}, taskAcceptance...),
			DoneWhen: append([]string{}, done...), RequiresApproval: approval,
		})
	}
	add("t1", "确认规格、约束与上下文", plan.Objective, tests, acceptance,
		[]string{"规格与上下文已核对", "未解决阻塞项已明确记录"}, false)
	add("t2", "实现事项需求", plan.Objective, tests, acceptance,
		[]string{"代码变更覆盖任务目标与验收标准"}, false)
	doneTests := []string{"验收测试通过并记录真实测试结果"}
	clauses := map[string]CodingPlanDoDClause{}
	for _, clause := range plan.DoD.Clauses {
		clauses[clause.Key] = clause
	}
	if _, ok := clauses["independent_seen_red_test"]; ok {
		doneTests = append(doneTests, "独立红色验收测试由非实现者编写且曾真实失败（seen_red_ref）")
	}
	add("t3", "补充并运行验收测试", "按验收标准编写自动化测试并记录真实结果", tests, acceptance, doneTests, false)
	if clause, ok := clauses["contract_verified"]; ok {
		add("t4", "接口契约校验", clause.Description, tests, acceptance, []string{"接口契约校验通过"}, false)
	}
	security, hasSecurity := clauses["security_scan_passed"]
	license, hasLicense := clauses["license_scan_passed"]
	if hasSecurity || hasLicense {
		desc := "执行安全与许可证扫描"
		if hasSecurity {
			desc = security.Description
		}
		if hasLicense {
			desc = strings.TrimSpace(desc + "；" + license.Description)
		}
		add("t5", "安全与许可证扫描", desc, tests, acceptance, []string{"安全扫描与许可证扫描通过"}, false)
	}
	if clause, ok := clauses["independent_code_review"]; ok {
		add("t6", "独立代码评审", clause.Description, tests, acceptance, []string{"非提交者人工评审通过"}, false)
	}
	if clause, ok := clauses["telemetry_instrumented"]; ok {
		add("t7", "指标埋点", clause.Description, tests, acceptance, []string{"成功指标已埋点并可采集"}, false)
	}
	add("t8", "提交人工审批与验收证据", "提交计划与实现结果供人工审批，审批通过前不得继续执行", tests, acceptance,
		[]string{"人工审批已通过", "DoD 证据已归档"}, true)
	return tasks
}

func codingPlanWriteList(builder *strings.Builder, title string, values []string) {
	builder.WriteString("\n" + title + "：\n")
	if len(values) == 0 {
		builder.WriteString("- 无\n")
		return
	}
	for _, value := range values {
		builder.WriteString("- " + value + "\n")
	}
}

func codingPlanPrompt(plan CodingPlan) string {
	projectID := ""
	if plan.ProjectID != nil {
		projectID = *plan.ProjectID
	}
	repositoryID := ""
	if plan.Draft.Payload.RepositoryID != nil {
		repositoryID = *plan.Draft.Payload.RepositoryID
	}
	var builder strings.Builder
	builder.WriteString("审批要求：本计划仅用于审阅，执行编码任务前必须获得人工审批，不得跳过审批或 DoD 门禁。\n")
	builder.WriteString("事项绑定：\n")
	builder.WriteString(fmt.Sprintf("- work_item_id: %s\n- project_id: %s\n- repository_id: %s\n- revision: %d\n",
		plan.WorkItemID, projectID, repositoryID, plan.Revision))
	builder.WriteString("\n任务目标：\n" + plan.Objective + "\n")
	codingPlanWriteList(&builder, "约束", plan.Constraints)
	codingPlanWriteList(&builder, "测试", plan.Tests)
	codingPlanWriteList(&builder, "验收", plan.Acceptance)
	builder.WriteString("\n任务计划：\n")
	for _, task := range plan.Tasks {
		builder.WriteString(fmt.Sprintf("- %s %s：%s\n", task.ID, task.Title, task.Description))
	}
	clean, _, _ := codingContextText(builder.String(), codingPlanMaxPromptRunes)
	return clean
}

func codingPlanDraft(plan CodingPlan, repoID *string) CodingPlanDraft {
	endpoint := "/api/v1/projects/{project_id}/coding-agent-runs"
	if plan.ProjectID != nil {
		endpoint = "/api/v1/projects/" + *plan.ProjectID + "/coding-agent-runs"
	}
	plan.Draft.Payload.RepositoryID = repoID
	prompt := codingPlanPrompt(plan)
	payload := CodingPlanDraftPayload{
		ProjectID: plan.ProjectID, RepositoryID: repoID, WorkItemID: plan.WorkItemID,
		Prompt: prompt, TimeoutSeconds: codingPlanDefaultTimeout,
	}
	valid := len(plan.Blockers) == 0 && plan.ProjectID != nil && repoID != nil && strings.TrimSpace(prompt) != "" &&
		utf8.RuneCountInString(prompt) <= codingPlanMaxPromptRunes
	return CodingPlanDraft{
		Endpoint: endpoint, Method: "POST", Valid: valid,
		RequiresApproval: true, Executed: false, Payload: payload,
	}
}
