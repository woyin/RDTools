package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// DoDClauseInfo describes one standard definition-of-done clause.
type DoDClauseInfo struct {
	Key                 string `json:"key"`
	Label               string `json:"label"`
	Description         string `json:"description"`
	RequiresIndependent bool   `json:"requires_independent"`
	RequiresSeenRed     bool   `json:"requires_seen_red"`
}

// StandardDoDClauses returns the six standard definition-of-done clauses.
func StandardDoDClauses() []DoDClauseInfo {
	return []DoDClauseInfo{
		{
			Key:                 "independent_code_review",
			Label:               "独立代码评审",
			Description:         "AI 生成代码经非提交者人工评审",
			RequiresIndependent: true,
		},
		{
			Key:                 "independent_seen_red_test",
			Label:               "独立红色验收测试",
			Description:         "验收测试由独立于实现的人编写且曾真实失败过",
			RequiresIndependent: true,
			RequiresSeenRed:     true,
		},
		{
			Key:         "contract_verified",
			Label:       "接口契约校验",
			Description: "外部接口调用经契约校验，无幻觉接口",
		},
		{
			Key:         "license_scan_passed",
			Label:       "许可证扫描",
			Description: "依赖与开源许可证合规已扫描",
		},
		{
			Key:         "security_scan_passed",
			Label:       "安全扫描",
			Description: "安全扫描无高危项，含 AI 常见缺陷检查",
		},
		{
			Key:         "telemetry_instrumented",
			Label:       "指标埋点",
			Description: "成功指标已埋点，数据可采集",
		},
	}
}

func findDoDClause(key string) (DoDClauseInfo, bool) {
	for _, clause := range StandardDoDClauses() {
		if clause.Key == key {
			return clause, true
		}
	}
	return DoDClauseInfo{}, false
}

func defaultDoDClauseKeys() []string {
	return []string{"independent_code_review", "independent_seen_red_test", "contract_verified"}
}

func encodeJSONList(values []string) (string, error) {
	if values == nil {
		values = []string{}
	}
	encoded, err := json.Marshal(values)
	if err != nil {
		return "", err
	}
	return string(encoded), nil
}

func decodeJSONList(raw string) ([]string, error) {
	if strings.TrimSpace(raw) == "" || strings.TrimSpace(raw) == "null" {
		return []string{}, nil
	}
	var out []string
	if err := json.Unmarshal([]byte(raw), &out); err != nil {
		return nil, err
	}
	if out == nil {
		out = []string{}
	}
	return out, nil
}

func nullableUUIDText(value string) any {
	trimmed := strings.TrimSpace(value)
	if trimmed == "" {
		return nil
	}
	return trimmed
}

func nullableUUIDPtr(value *string) any {
	if value == nil {
		return nil
	}
	return nullableUUIDText(*value)
}

func normalizedUUIDPtr(value *string) *string {
	if value == nil || strings.TrimSpace(*value) == "" {
		return nil
	}
	trimmed := strings.TrimSpace(*value)
	return &trimmed
}

func nonEmptyStringPtr(value *string) bool {
	return value != nil && strings.TrimSpace(*value) != ""
}

// WorkItemSpecGate is the upstream specification confirmation gate (G1).
type WorkItemSpecGate struct {
	WorkItemID         string     `json:"work_item_id"`
	ProjectID          string     `json:"project_id"`
	ProblemStatement   string     `json:"problem_statement"`
	AcceptanceCriteria string     `json:"acceptance_criteria"`
	NonGoals           string     `json:"non_goals"`
	SuccessMetrics     string     `json:"success_metrics"`
	ContextLinks       []string   `json:"context_links"`
	AIInvolvement      string     `json:"ai_involvement"`
	AIToolUsed         string     `json:"ai_tool_used"`
	HumanReviewedBy    *string    `json:"human_reviewed_by"`
	HumanReviewedAt    *time.Time `json:"human_reviewed_at"`
	ConfirmedBy        *string    `json:"confirmed_by"`
	ConfirmedAt        *time.Time `json:"confirmed_at"`
	Revision           int        `json:"revision"`
	MissingFields      []string   `json:"missing_fields"`
	Ready              bool       `json:"ready"`
}

const specGateColumns = `work_item_id::text, project_id::text, problem_statement,
	acceptance_criteria, non_goals, success_metrics, context_links::text,
	ai_involvement, ai_tool_used, human_reviewed_by::text, human_reviewed_at,
	confirmed_by::text, confirmed_at, revision`

func scanSpecGate(row pgx.Row) (WorkItemSpecGate, error) {
	var gate WorkItemSpecGate
	var links string
	err := row.Scan(&gate.WorkItemID, &gate.ProjectID, &gate.ProblemStatement,
		&gate.AcceptanceCriteria, &gate.NonGoals, &gate.SuccessMetrics, &links,
		&gate.AIInvolvement, &gate.AIToolUsed, &gate.HumanReviewedBy, &gate.HumanReviewedAt,
		&gate.ConfirmedBy, &gate.ConfirmedAt, &gate.Revision)
	if errors.Is(err, pgx.ErrNoRows) {
		return WorkItemSpecGate{}, ErrNotFound
	}
	if err != nil {
		return WorkItemSpecGate{}, err
	}
	gate.ContextLinks, err = decodeJSONList(links)
	if err != nil {
		return WorkItemSpecGate{}, err
	}
	finalizeSpecGate(&gate)
	return gate, nil
}

func hasContextLink(links []string) bool {
	for _, link := range links {
		if strings.TrimSpace(link) != "" {
			return true
		}
	}
	return false
}

func finalizeSpecGate(gate *WorkItemSpecGate) {
	missing := []string{}
	if strings.TrimSpace(gate.ProblemStatement) == "" {
		missing = append(missing, "problem_statement")
	}
	if strings.TrimSpace(gate.AcceptanceCriteria) == "" {
		missing = append(missing, "acceptance_criteria")
	}
	if strings.TrimSpace(gate.NonGoals) == "" {
		missing = append(missing, "non_goals")
	}
	if strings.TrimSpace(gate.SuccessMetrics) == "" {
		missing = append(missing, "success_metrics")
	}
	if !hasContextLink(gate.ContextLinks) {
		missing = append(missing, "context_links")
	}
	gate.MissingFields = missing
	gate.Ready = len(missing) == 0
	if gate.ContextLinks == nil {
		gate.ContextLinks = []string{}
	}
}

func (s *Store) workItemProjectID(ctx context.Context, workItemID string) (string, error) {
	var projectID string
	err := s.pool.QueryRow(ctx, `SELECT project_id::text FROM work_items WHERE id=$1::uuid`, workItemID).Scan(&projectID)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", ErrNotFound
	}
	return projectID, err
}

// GetWorkItemSpecGate returns the spec gate for a work item, or an empty gate
// carrying the work item's project id when the gate has not been saved yet.
func (s *Store) GetWorkItemSpecGate(ctx context.Context, workItemID string) (WorkItemSpecGate, error) {
	projectID, err := s.workItemProjectID(ctx, workItemID)
	if err != nil {
		return WorkItemSpecGate{}, err
	}
	return loadSpecGate(ctx, s.pool, workItemID, projectID)
}

func loadSpecGate(ctx context.Context, q Querier, workItemID, projectID string) (WorkItemSpecGate, error) {
	gate, err := scanSpecGate(q.QueryRow(ctx, `SELECT `+specGateColumns+
		` FROM work_item_spec_gates WHERE work_item_id=$1::uuid AND project_id=$2::uuid`, workItemID, projectID))
	if errors.Is(err, ErrNotFound) {
		defaultGate := WorkItemSpecGate{WorkItemID: workItemID, ProjectID: projectID, ContextLinks: []string{}}
		finalizeSpecGate(&defaultGate)
		return defaultGate, nil
	}
	return gate, err
}

// UpsertWorkItemSpecGate saves a spec gate for a work item. confirm and
// markReviewed stamp the acting user and current time on the matching fields.
func (s *Store) UpsertWorkItemSpecGate(ctx context.Context, gate WorkItemSpecGate, actorID string, confirm bool, markReviewed bool) (WorkItemSpecGate, error) {
	if strings.TrimSpace(gate.WorkItemID) == "" {
		return WorkItemSpecGate{}, ruleError(422, "work_item_id is required")
	}
	projectID, err := s.workItemProjectID(ctx, gate.WorkItemID)
	if err != nil {
		return WorkItemSpecGate{}, err
	}
	links, err := encodeJSONList(gate.ContextLinks)
	if err != nil {
		return WorkItemSpecGate{}, err
	}
	actor := nullableUUIDText(actorID)
	row := s.pool.QueryRow(ctx, `INSERT INTO work_item_spec_gates (
		work_item_id, project_id, problem_statement, acceptance_criteria, non_goals,
		success_metrics, context_links, ai_involvement, ai_tool_used,
		human_reviewed_by, human_reviewed_at, confirmed_by, confirmed_at,
		revision, created_at, updated_at)
		VALUES ($1::uuid, $2::uuid, $3, $4, $5, $6, $7::jsonb,
			COALESCE(NULLIF($8::text, ''), 'none'), $9,
			CASE WHEN $10::boolean THEN $11::uuid ELSE NULL END,
			CASE WHEN $10::boolean THEN now() ELSE NULL END,
			CASE WHEN $12::boolean THEN $11::uuid ELSE NULL END,
			CASE WHEN $12::boolean THEN now() ELSE NULL END,
			1, now(), now())
		ON CONFLICT (work_item_id) DO UPDATE SET
			project_id=EXCLUDED.project_id,
			problem_statement=EXCLUDED.problem_statement,
			acceptance_criteria=EXCLUDED.acceptance_criteria,
			non_goals=EXCLUDED.non_goals,
			success_metrics=EXCLUDED.success_metrics,
			context_links=EXCLUDED.context_links,
			ai_involvement=EXCLUDED.ai_involvement,
			ai_tool_used=EXCLUDED.ai_tool_used,
			human_reviewed_by=CASE WHEN $10::boolean THEN EXCLUDED.human_reviewed_by WHEN work_item_spec_gates.project_id=EXCLUDED.project_id THEN work_item_spec_gates.human_reviewed_by END,
			human_reviewed_at=CASE WHEN $10::boolean THEN EXCLUDED.human_reviewed_at WHEN work_item_spec_gates.project_id=EXCLUDED.project_id THEN work_item_spec_gates.human_reviewed_at END,
			confirmed_by=CASE WHEN $12::boolean THEN EXCLUDED.confirmed_by WHEN work_item_spec_gates.project_id=EXCLUDED.project_id THEN work_item_spec_gates.confirmed_by END,
			confirmed_at=CASE WHEN $12::boolean THEN EXCLUDED.confirmed_at WHEN work_item_spec_gates.project_id=EXCLUDED.project_id THEN work_item_spec_gates.confirmed_at END,
			revision=CASE WHEN work_item_spec_gates.revision < 1 THEN 1 ELSE work_item_spec_gates.revision + 1 END,
			updated_at=now()
		RETURNING `+specGateColumns,
		gate.WorkItemID, projectID, gate.ProblemStatement, gate.AcceptanceCriteria,
		gate.NonGoals, gate.SuccessMetrics, links, gate.AIInvolvement, gate.AIToolUsed,
		markReviewed, actor, confirm)
	return scanSpecGate(row)
}

// ListProjectSpecGates lists all saved spec gates for a project.
func (s *Store) ListProjectSpecGates(ctx context.Context, projectID string) ([]WorkItemSpecGate, error) {
	rows, err := s.pool.Query(ctx, `SELECT `+specGateColumns+
		` FROM work_item_spec_gates WHERE project_id=$1::uuid ORDER BY updated_at DESC, work_item_id DESC`, projectID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	gates := []WorkItemSpecGate{}
	for rows.Next() {
		gate, err := scanSpecGate(rows)
		if err != nil {
			return nil, err
		}
		gates = append(gates, gate)
	}
	return gates, rows.Err()
}

// SharedContext is one reusable shared-context entry (same-context principle).
type SharedContext struct {
	ID          string    `json:"id"`
	PortfolioID *string   `json:"portfolio_id"`
	ProjectID   *string   `json:"project_id"`
	Title       string    `json:"title"`
	Category    string    `json:"category"`
	Content     string    `json:"content"`
	SourceURL   string    `json:"source_url"`
	Version     int       `json:"version"`
	IsActive    bool      `json:"is_active"`
	CreatedBy   *string   `json:"created_by"`
	UpdatedBy   *string   `json:"updated_by"`
	CreatedAt   time.Time `json:"created_at"`
	UpdatedAt   time.Time `json:"updated_at"`
}

const sharedContextColumns = `id::text, portfolio_id::text, project_id::text, title, category,
	content, source_url, version, is_active, created_by::text, updated_by::text,
	created_at, updated_at`

func scanSharedContext(row pgx.Row) (SharedContext, error) {
	var sc SharedContext
	err := row.Scan(&sc.ID, &sc.PortfolioID, &sc.ProjectID, &sc.Title, &sc.Category,
		&sc.Content, &sc.SourceURL, &sc.Version, &sc.IsActive, &sc.CreatedBy,
		&sc.UpdatedBy, &sc.CreatedAt, &sc.UpdatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return SharedContext{}, ErrNotFound
	}
	return sc, err
}

// ListSharedContexts lists active shared contexts visible to the given project
// and portfolio scope, including global entries. Empty scope lists all active.
func (s *Store) ListSharedContexts(ctx context.Context, projectID, portfolioID string) ([]SharedContext, error) {
	query := `SELECT ` + sharedContextColumns + ` FROM shared_contexts WHERE is_active=true`
	args := []any{}
	conds := []string{}
	if strings.TrimSpace(projectID) != "" {
		args = append(args, projectID)
		conds = append(conds, fmt.Sprintf("project_id=$%d::uuid", len(args)))
	}
	if strings.TrimSpace(portfolioID) != "" {
		args = append(args, portfolioID)
		conds = append(conds, fmt.Sprintf("portfolio_id=$%d::uuid", len(args)))
	}
	if len(conds) > 0 {
		conds = append(conds, "(project_id IS NULL AND portfolio_id IS NULL)")
		query += " AND (" + strings.Join(conds, " OR ") + ")"
	}
	query += " ORDER BY updated_at DESC, id DESC"
	rows, err := s.pool.Query(ctx, query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []SharedContext{}
	for rows.Next() {
		sc, err := scanSharedContext(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, sc)
	}
	return out, rows.Err()
}

// SharedContextByID loads one shared-context entry regardless of its active
// flag so a caller can authorize the entry's own scope before updating or
// deleting it.
func (s *Store) SharedContextByID(ctx context.Context, id string) (SharedContext, error) {
	return scanSharedContext(s.pool.QueryRow(ctx, `SELECT `+sharedContextColumns+` FROM shared_contexts WHERE id=$1::uuid`, id))
}

// AuthorizeSharedContextScope enforces the strict-organization boundary for a
// shared-context entry scope: a project must belong to the caller's
// organization, a portfolio must be attributed to it, and a strict caller may
// not create or move an entry to the unattributed global scope.
func (s *Store) AuthorizeSharedContextScope(ctx context.Context, p authz.Principal, projectID, portfolioID *string) error {
	org, err := s.OrgScope(ctx, p)
	if err != nil {
		return err
	}
	if projectID != nil && *projectID != "" {
		if err := ensureProjectInOrgQ(ctx, s.pool, org, *projectID); err != nil {
			return err
		}
	}
	if portfolioID != nil && *portfolioID != "" {
		if err := ensurePortfolioInOrgQ(ctx, s.pool, org, *portfolioID); err != nil {
			return err
		}
	}
	if org != "" && (projectID == nil || *projectID == "") && (portfolioID == nil || *portfolioID == "") {
		return RuleError{Status: 403, Detail: "严格组织模式下共享上下文必须归属本组织的项目或项目群"}
	}
	return nil
}

// ListSharedContextsScoped lists active shared contexts visible to the caller.
// With a strict organization the result is limited to entries attributed to
// that organization through a project or portfolio; unattributed global entries
// are hidden so they cannot become a cross-organization channel. Callers
// without a strict scope keep the previous project/portfolio/global semantics.
func (s *Store) ListSharedContextsScoped(ctx context.Context, p authz.Principal, projectID, portfolioID string) ([]SharedContext, error) {
	org, err := s.OrgScope(ctx, p)
	if err != nil {
		return nil, err
	}
	if org == "" {
		return s.ListSharedContexts(ctx, projectID, portfolioID)
	}
	if projectID != "" {
		if err := ensureProjectInOrgQ(ctx, s.pool, org, projectID); err != nil {
			return nil, err
		}
	}
	if portfolioID != "" {
		if err := ensurePortfolioInOrgQ(ctx, s.pool, org, portfolioID); err != nil {
			return nil, err
		}
	}
	query := `SELECT ` + sharedContextColumns + ` FROM shared_contexts WHERE is_active=true
		AND ((project_id IS NOT NULL AND project_id IN (SELECT pr.id FROM projects pr WHERE pr.organization_id=$1::uuid))
			OR (project_id IS NULL AND portfolio_id IS NOT NULL AND (portfolio_id IN (SELECT op.portfolio_id FROM organization_portfolios op WHERE op.organization_id=$1::uuid)
				OR portfolio_id IN (SELECT pr.portfolio_id FROM projects pr WHERE pr.organization_id=$1::uuid AND pr.portfolio_id IS NOT NULL))))`
	args := []any{org}
	if strings.TrimSpace(projectID) != "" {
		args = append(args, projectID)
		query += fmt.Sprintf(" AND project_id=$%d::uuid", len(args))
	}
	if strings.TrimSpace(portfolioID) != "" {
		args = append(args, portfolioID)
		query += fmt.Sprintf(" AND portfolio_id=$%d::uuid", len(args))
	}
	query += " ORDER BY updated_at DESC, id DESC"
	rows, err := s.pool.Query(ctx, query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []SharedContext{}
	for rows.Next() {
		sc, err := scanSharedContext(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, sc)
	}
	return out, rows.Err()
}

// CreateSharedContext creates a new active shared-context entry.
func (s *Store) CreateSharedContext(ctx context.Context, sc SharedContext, actorID string) (SharedContext, error) {
	if strings.TrimSpace(sc.Category) == "" {
		sc.Category = "domain_rule"
	}
	if sc.Version < 1 {
		sc.Version = 1
	}
	actor := nullableUUIDText(actorID)
	createdBy := nullableUUIDPtr(sc.CreatedBy)
	if actor != nil {
		createdBy = actor
	}
	row := s.pool.QueryRow(ctx, `INSERT INTO shared_contexts (
		id, portfolio_id, project_id, title, category, content, source_url, version,
		is_active, created_by, updated_by, created_at, updated_at)
		VALUES (COALESCE(NULLIF($1::text, '')::uuid, gen_random_uuid()), $2::uuid, $3::uuid,
			$4, $5, $6, $7, $8, true, $9::uuid, $10::uuid, now(), now())
		RETURNING `+sharedContextColumns,
		sc.ID, nullableUUIDPtr(sc.PortfolioID), nullableUUIDPtr(sc.ProjectID),
		sc.Title, sc.Category, sc.Content, sc.SourceURL, sc.Version,
		createdBy, actor)
	return scanSharedContext(row)
}

// UpdateSharedContext updates an existing shared-context entry and bumps its version.
func (s *Store) UpdateSharedContext(ctx context.Context, id string, sc SharedContext, actorID string) (SharedContext, error) {
	if strings.TrimSpace(sc.Category) == "" {
		sc.Category = "domain_rule"
	}
	updatedBy := nullableUUIDText(actorID)
	if updatedBy == nil {
		updatedBy = nullableUUIDPtr(sc.UpdatedBy)
	}
	row := s.pool.QueryRow(ctx, `UPDATE shared_contexts SET
		portfolio_id=$2::uuid, project_id=$3::uuid, title=$4, category=$5,
		content=$6, source_url=$7, is_active=$8, version=version+1,
		updated_by=$9::uuid, updated_at=now()
		WHERE id=$1::uuid
		RETURNING `+sharedContextColumns,
		id, nullableUUIDPtr(sc.PortfolioID), nullableUUIDPtr(sc.ProjectID),
		sc.Title, sc.Category, sc.Content, sc.SourceURL, sc.IsActive, updatedBy)
	return scanSharedContext(row)
}

// DeleteSharedContext removes a shared-context entry by id.
func (s *Store) DeleteSharedContext(ctx context.Context, id string) error {
	tag, err := s.pool.Exec(ctx, `DELETE FROM shared_contexts WHERE id=$1::uuid`, id)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return ErrNotFound
	}
	return nil
}

// ProjectDoDPolicy is a project's definition-of-done and gate policy.
type ProjectDoDPolicy struct {
	ID                     string    `json:"id"`
	ProjectID              string    `json:"project_id"`
	PortfolioID            *string   `json:"portfolio_id"`
	EnabledClauses         []string  `json:"enabled_clauses"`
	EnforceOnDone          bool      `json:"enforce_on_done"`
	RequireSpecGateOnStart bool      `json:"require_spec_gate_on_start"`
	MaxPendingReviewsWarn  int       `json:"max_pending_reviews_warn"`
	MaxPendingReviewsCrit  int       `json:"max_pending_reviews_crit"`
	ReworkRateWarnPct      float64   `json:"rework_rate_warn_pct"`
	ReworkRateCritPct      float64   `json:"rework_rate_crit_pct"`
	UpdatedBy              *string   `json:"updated_by"`
	UpdatedAt              time.Time `json:"updated_at"`
}

const projectDoDPolicyColumns = `id::text, project_id::text, portfolio_id::text,
	enabled_clauses::text, enforce_on_done, require_spec_gate_on_start,
	max_pending_reviews_warn, max_pending_reviews_crit, rework_rate_warn_pct,
	rework_rate_crit_pct, updated_by::text, updated_at`

func defaultProjectDoDPolicy(projectID string) ProjectDoDPolicy {
	return ProjectDoDPolicy{
		ProjectID:              projectID,
		EnabledClauses:         defaultDoDClauseKeys(),
		EnforceOnDone:          true,
		MaxPendingReviewsWarn:  5,
		MaxPendingReviewsCrit:  10,
		ReworkRateWarnPct:      15.0,
		ReworkRateCritPct:      25.0,
		RequireSpecGateOnStart: false,
	}
}

func scanProjectDoDPolicy(row pgx.Row) (ProjectDoDPolicy, error) {
	var policy ProjectDoDPolicy
	var clauses string
	err := row.Scan(&policy.ID, &policy.ProjectID, &policy.PortfolioID, &clauses,
		&policy.EnforceOnDone, &policy.RequireSpecGateOnStart, &policy.MaxPendingReviewsWarn,
		&policy.MaxPendingReviewsCrit, &policy.ReworkRateWarnPct, &policy.ReworkRateCritPct,
		&policy.UpdatedBy, &policy.UpdatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return ProjectDoDPolicy{}, ErrNotFound
	}
	if err != nil {
		return ProjectDoDPolicy{}, err
	}
	policy.EnabledClauses, err = decodeJSONList(clauses)
	if err != nil {
		return ProjectDoDPolicy{}, err
	}
	return policy, nil
}

// GetProjectDoDPolicy returns the project's DoD policy, or sensible defaults
// when the project has not saved one yet.
func (s *Store) GetProjectDoDPolicy(ctx context.Context, projectID string) (ProjectDoDPolicy, error) {
	policy, err := scanProjectDoDPolicy(s.pool.QueryRow(ctx, `SELECT `+
		projectDoDPolicyColumns+` FROM project_dod_policies WHERE project_id=$1::uuid`, projectID))
	if errors.Is(err, ErrNotFound) {
		return defaultProjectDoDPolicy(projectID), nil
	}
	return policy, err
}

// UpsertProjectDoDPolicy saves a project's DoD policy and returns the stored row.
func (s *Store) UpsertProjectDoDPolicy(ctx context.Context, policy ProjectDoDPolicy, actorID string) (ProjectDoDPolicy, error) {
	if strings.TrimSpace(policy.ProjectID) == "" {
		return ProjectDoDPolicy{}, ruleError(422, "project_id is required")
	}
	if policy.EnabledClauses == nil {
		policy.EnabledClauses = defaultDoDClauseKeys()
	}
	if policy.MaxPendingReviewsWarn <= 0 {
		policy.MaxPendingReviewsWarn = 5
	}
	if policy.MaxPendingReviewsCrit <= 0 {
		policy.MaxPendingReviewsCrit = 10
	}
	if policy.ReworkRateWarnPct <= 0 {
		policy.ReworkRateWarnPct = 15.0
	}
	if policy.ReworkRateCritPct <= 0 {
		policy.ReworkRateCritPct = 25.0
	}
	clauses, err := encodeJSONList(policy.EnabledClauses)
	if err != nil {
		return ProjectDoDPolicy{}, err
	}
	row := s.pool.QueryRow(ctx, `INSERT INTO project_dod_policies (
		id, project_id, portfolio_id, enabled_clauses, enforce_on_done,
		require_spec_gate_on_start, max_pending_reviews_warn, max_pending_reviews_crit,
		rework_rate_warn_pct, rework_rate_crit_pct, updated_by, created_at, updated_at)
		VALUES (COALESCE(NULLIF($1::text, '')::uuid, gen_random_uuid()), $2::uuid, $3::uuid,
			$4::jsonb, $5, $6, $7, $8, $9, $10, $11::uuid, now(), now())
		ON CONFLICT (project_id) DO UPDATE SET
			portfolio_id=EXCLUDED.portfolio_id,
			enabled_clauses=EXCLUDED.enabled_clauses,
			enforce_on_done=EXCLUDED.enforce_on_done,
			require_spec_gate_on_start=EXCLUDED.require_spec_gate_on_start,
			max_pending_reviews_warn=EXCLUDED.max_pending_reviews_warn,
			max_pending_reviews_crit=EXCLUDED.max_pending_reviews_crit,
			rework_rate_warn_pct=EXCLUDED.rework_rate_warn_pct,
			rework_rate_crit_pct=EXCLUDED.rework_rate_crit_pct,
			updated_by=EXCLUDED.updated_by,
			updated_at=now()
		RETURNING `+projectDoDPolicyColumns,
		policy.ID, policy.ProjectID, nullableUUIDPtr(policy.PortfolioID), clauses,
		policy.EnforceOnDone, policy.RequireSpecGateOnStart, policy.MaxPendingReviewsWarn,
		policy.MaxPendingReviewsCrit, policy.ReworkRateWarnPct, policy.ReworkRateCritPct,
		nullableUUIDText(actorID))
	return scanProjectDoDPolicy(row)
}

// WorkItemDoDCheck is one definition-of-done clause verification for a work item.
type WorkItemDoDCheck struct {
	ID          string     `json:"id"`
	ProjectID   string     `json:"project_id"`
	WorkItemID  string     `json:"work_item_id"`
	ClauseKey   string     `json:"clause_key"`
	Status      string     `json:"status"`
	AuthorID    *string    `json:"author_id"`
	VerifierID  *string    `json:"verifier_id"`
	SeenRedRef  string     `json:"seen_red_ref"`
	EvidenceURL string     `json:"evidence_url"`
	Note        string     `json:"note"`
	VerifiedAt  *time.Time `json:"verified_at"`
	UpdatedAt   time.Time  `json:"updated_at"`
}

const workItemDoDCheckColumns = `id::text, project_id::text, work_item_id::text,
	clause_key, status, author_id::text, verifier_id::text, seen_red_ref,
	evidence_url, note, verified_at, updated_at`

func scanWorkItemDoDCheck(row pgx.Row) (WorkItemDoDCheck, error) {
	var check WorkItemDoDCheck
	err := row.Scan(&check.ID, &check.ProjectID, &check.WorkItemID, &check.ClauseKey,
		&check.Status, &check.AuthorID, &check.VerifierID, &check.SeenRedRef,
		&check.EvidenceURL, &check.Note, &check.VerifiedAt, &check.UpdatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return WorkItemDoDCheck{}, ErrNotFound
	}
	return check, err
}

// ListWorkItemDoDChecks lists all DoD clause checks recorded for a work item.
func (s *Store) ListWorkItemDoDChecks(ctx context.Context, workItemID string) ([]WorkItemDoDCheck, error) {
	return loadDoDChecks(ctx, s.pool, workItemID)
}

func loadDoDChecks(ctx context.Context, q Querier, workItemID string) ([]WorkItemDoDCheck, error) {
	rows, err := q.Query(ctx, `SELECT `+workItemDoDCheckColumns+
		` FROM work_item_dod_checks WHERE work_item_id=$1::uuid AND project_id=(SELECT project_id FROM work_items WHERE id=$1::uuid) ORDER BY clause_key, id`, workItemID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []WorkItemDoDCheck{}
	for rows.Next() {
		check, err := scanWorkItemDoDCheck(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, check)
	}
	return out, rows.Err()
}

func validateDoDCheck(check WorkItemDoDCheck) error {
	if check.Status != "passed" {
		return nil
	}
	clause, found := findDoDClause(check.ClauseKey)
	if found && clause.RequiresIndependent {
		if !nonEmptyStringPtr(check.AuthorID) || !nonEmptyStringPtr(check.VerifierID) {
			return ruleError(422, "independent clause requires both author_id and verifier_id")
		}
		if strings.TrimSpace(*check.AuthorID) == strings.TrimSpace(*check.VerifierID) {
			return ruleError(422, "author_id and verifier_id must be different")
		}
	}
	if check.ClauseKey == "independent_seen_red_test" && strings.TrimSpace(check.SeenRedRef) == "" {
		return ruleError(422, "independent_seen_red_test requires non-empty seen_red_ref")
	}
	return nil
}

// UpsertWorkItemDoDCheck saves one clause check for a work item, enforcing the
// independence and seen-red requirements for passed clauses.
func (s *Store) UpsertWorkItemDoDCheck(ctx context.Context, check WorkItemDoDCheck, actorID string) (WorkItemDoDCheck, error) {
	if strings.TrimSpace(check.WorkItemID) == "" || strings.TrimSpace(check.ClauseKey) == "" {
		return WorkItemDoDCheck{}, ruleError(422, "work_item_id and clause_key are required")
	}
	if err := validateDoDCheck(check); err != nil {
		return WorkItemDoDCheck{}, err
	}
	projectID, err := s.workItemProjectID(ctx, check.WorkItemID)
	if err != nil {
		return WorkItemDoDCheck{}, err
	}
	if strings.TrimSpace(check.Status) == "" {
		check.Status = "pending"
	}
	authorID := normalizedUUIDPtr(check.AuthorID)
	if authorID == nil && strings.TrimSpace(actorID) != "" {
		trimmed := strings.TrimSpace(actorID)
		authorID = &trimmed
	}
	row := s.pool.QueryRow(ctx, `INSERT INTO work_item_dod_checks (
		id, project_id, work_item_id, clause_key, status, author_id, verifier_id,
		seen_red_ref, evidence_url, note, verified_at, created_at, updated_at)
		VALUES (COALESCE(NULLIF($1::text, '')::uuid, gen_random_uuid()), $2::uuid, $3::uuid,
			$4, $5, $6::uuid, $7::uuid, $8, $9, $10,
			CASE WHEN $5::varchar='passed' THEN now() ELSE NULL END, now(), now())
		ON CONFLICT (work_item_id, clause_key) DO UPDATE SET
			project_id=EXCLUDED.project_id,
			status=EXCLUDED.status,
			author_id=EXCLUDED.author_id,
			verifier_id=EXCLUDED.verifier_id,
			seen_red_ref=EXCLUDED.seen_red_ref,
			evidence_url=EXCLUDED.evidence_url,
			note=EXCLUDED.note,
			verified_at=CASE WHEN EXCLUDED.status='passed' THEN now() ELSE NULL END,
			updated_at=now()
		RETURNING `+workItemDoDCheckColumns,
		check.ID, projectID, check.WorkItemID, check.ClauseKey, check.Status,
		authorID, nullableUUIDPtr(check.VerifierID), check.SeenRedRef,
		check.EvidenceURL, check.Note)
	return scanWorkItemDoDCheck(row)
}

// DoDGateEvent is one recorded gate evaluation event.
type DoDGateEvent struct {
	ID             string    `json:"id"`
	ProjectID      string    `json:"project_id"`
	WorkItemID     string    `json:"work_item_id"`
	GateType       string    `json:"gate_type"`
	Outcome        string    `json:"outcome"`
	MissingClauses []string  `json:"missing_clauses"`
	TargetStatus   string    `json:"target_status"`
	ActorID        *string   `json:"actor_id"`
	Reason         string    `json:"reason"`
	Source         string    `json:"source"`
	CreatedAt      time.Time `json:"created_at"`
}

// The gate event table has no source column, so the winning norm source is
// persisted as a trailing marker inside the reason text and decoded back into
// Source on read. Existing rows without the marker decode to an empty source.
const dodGateSourceMarker = "\n[source="

func encodeGateReason(reason, source string) string {
	if source == "" {
		return reason
	}
	return reason + dodGateSourceMarker + source + "]"
}

func decodeGateReason(raw string) (string, string) {
	index := strings.LastIndex(raw, dodGateSourceMarker)
	if index >= 0 && strings.HasSuffix(raw, "]") {
		return raw[:index], raw[index+len(dodGateSourceMarker) : len(raw)-1]
	}
	return raw, ""
}

// GateEvaluationResult is the outcome of evaluating a work item gate.
type GateEvaluationResult struct {
	Allowed        bool          `json:"allowed"`
	GateType       string        `json:"gate_type"`
	MissingClauses []string      `json:"missing_clauses"`
	Event          *DoDGateEvent `json:"event,omitempty"`
}

const dodGateEventColumns = `id::text, project_id::text, work_item_id::text, gate_type,
	outcome, missing_clauses::text, target_status, actor_id::text, reason, created_at`

func scanDoDGateEvent(row pgx.Row) (DoDGateEvent, error) {
	var event DoDGateEvent
	var missing string
	err := row.Scan(&event.ID, &event.ProjectID, &event.WorkItemID, &event.GateType,
		&event.Outcome, &missing, &event.TargetStatus, &event.ActorID, &event.Reason,
		&event.CreatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return DoDGateEvent{}, ErrNotFound
	}
	if err != nil {
		return DoDGateEvent{}, err
	}
	event.MissingClauses, err = decodeJSONList(missing)
	if err != nil {
		return DoDGateEvent{}, err
	}
	event.Reason, event.Source = decodeGateReason(event.Reason)
	return event, nil
}

func missingDoDClauses(checks []WorkItemDoDCheck, enabled []string) []string {
	passed := map[string]bool{}
	for _, check := range checks {
		if check.Status == "passed" {
			passed[check.ClauseKey] = true
		}
	}
	missing := []string{}
	for _, clause := range enabled {
		if !passed[clause] {
			missing = append(missing, clause)
		}
	}
	return missing
}

func isDoneTarget(targetStatus string) bool {
	return strings.EqualFold(strings.TrimSpace(targetStatus), "done")
}

func isStartTarget(targetStatus string) bool {
	switch strings.ToLower(strings.TrimSpace(targetStatus)) {
	case "in_progress", "start", "started":
		return true
	}
	return false
}

// workItemTeamID returns the work item's team, or nil when it has none.
func (s *Store) workItemTeamID(ctx context.Context, workItemID string) (*string, error) {
	var teamID *string
	err := s.pool.QueryRow(ctx, `SELECT team_id::text FROM work_items WHERE id=$1::uuid`, workItemID).Scan(&teamID)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, ErrNotFound
	}
	return teamID, err
}

// resolvedGatePolicy overlays the resolved effective norm (team norms win over
// the project DoD policy, which wins over the system default) on the project
// policy. The returned source names the winning precedence level.
func (s *Store) resolvedGatePolicy(ctx context.Context, projectID, workItemID string) (ProjectDoDPolicy, string, error) {
	teamID, err := s.workItemTeamID(ctx, workItemID)
	if err != nil {
		return ProjectDoDPolicy{}, "", err
	}
	norm, err := s.ResolveEffectiveNorm(ctx, projectID, teamID)
	if err != nil {
		return ProjectDoDPolicy{}, "", err
	}
	policy, err := s.GetProjectDoDPolicy(ctx, projectID)
	if err != nil {
		return ProjectDoDPolicy{}, "", err
	}
	applyNormsToPolicy(&policy, norm.Norms)
	return policy, norm.Source, nil
}

func (s *Store) evaluateSpecGate(ctx context.Context, projectID, workItemID, targetStatus, actorID, waiveReason string, recordEvent bool) (GateEvaluationResult, error) {
	gate, err := s.GetWorkItemSpecGate(ctx, workItemID)
	if err != nil {
		return GateEvaluationResult{}, err
	}
	source := "system"
	if teamID, terr := s.workItemTeamID(ctx, workItemID); terr == nil {
		if norm, nerr := s.ResolveEffectiveNorm(ctx, projectID, teamID); nerr == nil {
			source = norm.Source
		}
	}
	missing := gate.MissingFields
	if missing == nil {
		missing = []string{}
	}
	result := GateEvaluationResult{GateType: "spec_gate", MissingClauses: missing}
	outcome := "passed"
	result.Allowed = len(missing) == 0
	if !result.Allowed {
		if strings.TrimSpace(waiveReason) != "" {
			result.Allowed = true
			outcome = "waived"
		} else {
			outcome = "blocked"
		}
	}
	if recordEvent {
		event, err := s.recordDoDGateEventWithSource(ctx, projectID, workItemID, "spec_gate",
			outcome, missing, targetStatus, actorID, waiveReason, source)
		if err != nil {
			return GateEvaluationResult{}, err
		}
		result.Event = event
	}
	return result, nil
}

func (s *Store) evaluateDoDGate(ctx context.Context, projectID, workItemID, targetStatus, actorID, waiveReason string, recordEvent bool) (GateEvaluationResult, error) {
	policy, source, err := s.resolvedGatePolicy(ctx, projectID, workItemID)
	if err != nil {
		return GateEvaluationResult{}, err
	}
	missing := []string{}
	if isDoneTarget(targetStatus) && policy.EnforceOnDone {
		checks, err := s.ListWorkItemDoDChecks(ctx, workItemID)
		if err != nil {
			return GateEvaluationResult{}, err
		}
		missing = missingDoDClauses(checks, policy.EnabledClauses)
	}
	result := GateEvaluationResult{GateType: "dod_gate", MissingClauses: missing}
	outcome := "passed"
	result.Allowed = len(missing) == 0
	if !result.Allowed {
		if strings.TrimSpace(waiveReason) != "" {
			result.Allowed = true
			outcome = "waived"
		} else {
			outcome = "blocked"
		}
	}
	if recordEvent {
		event, err := s.recordDoDGateEventWithSource(ctx, projectID, workItemID, "dod_gate",
			outcome, missing, targetStatus, actorID, waiveReason, source)
		if err != nil {
			return GateEvaluationResult{}, err
		}
		result.Event = event
	}
	return result, nil
}

func (s *Store) recordDoDGateEvent(ctx context.Context, projectID, workItemID, gateType, outcome string, missing []string, targetStatus, actorID, reason string) (*DoDGateEvent, error) {
	return insertGateEventWithSource(ctx, s.pool, projectID, workItemID, gateType, outcome, missing, targetStatus, actorID, reason, "")
}

func (s *Store) recordDoDGateEventWithSource(ctx context.Context, projectID, workItemID, gateType, outcome string, missing []string, targetStatus, actorID, reason, source string) (*DoDGateEvent, error) {
	return insertGateEventWithSource(ctx, s.pool, projectID, workItemID, gateType, outcome, missing, targetStatus, actorID, reason, source)
}

func insertGateEvent(ctx context.Context, q Querier, projectID, workItemID, gateType, outcome string, missing []string, targetStatus, actorID, reason string) (*DoDGateEvent, error) {
	return insertGateEventWithSource(ctx, q, projectID, workItemID, gateType, outcome, missing, targetStatus, actorID, reason, "")
}

func insertGateEventWithSource(ctx context.Context, q Querier, projectID, workItemID, gateType, outcome string, missing []string, targetStatus, actorID, reason, source string) (*DoDGateEvent, error) {
	encoded, err := encodeJSONList(missing)
	if err != nil {
		return nil, err
	}
	row := q.QueryRow(ctx, `INSERT INTO dod_gate_events (
		id, project_id, work_item_id, gate_type, outcome, missing_clauses,
		target_status, actor_id, reason, created_at)
		VALUES (gen_random_uuid(), $1::uuid, $2::uuid, $3, $4, $5::jsonb,
			$6, $7::uuid, $8, now())
		RETURNING `+dodGateEventColumns,
		projectID, workItemID, gateType, outcome, encoded, targetStatus,
		nullableUUIDText(actorID), encodeGateReason(reason, source))
	event, err := scanDoDGateEvent(row)
	if err != nil {
		return nil, err
	}
	return &event, nil
}

// EvaluateWorkItemDoDGate evaluates the applicable gate for a target status
// and optionally records the resulting event.
func (s *Store) EvaluateWorkItemDoDGate(ctx context.Context, workItemID, targetStatus, actorID, waiveReason string, recordEvent bool) (GateEvaluationResult, error) {
	projectID, err := s.workItemProjectID(ctx, workItemID)
	if err != nil {
		return GateEvaluationResult{}, err
	}
	policy, _, err := s.resolvedGatePolicy(ctx, projectID, workItemID)
	if err != nil {
		return GateEvaluationResult{}, err
	}
	if policy.RequireSpecGateOnStart && isStartTarget(targetStatus) {
		return s.evaluateSpecGate(ctx, projectID, workItemID, targetStatus, actorID, waiveReason, recordEvent)
	}
	return s.evaluateDoDGate(ctx, projectID, workItemID, targetStatus, actorID, waiveReason, recordEvent)
}

// ListProjectDoDGateEvents lists recent gate events for a project, newest first.
func (s *Store) ListProjectDoDGateEvents(ctx context.Context, projectID string, limit int) ([]DoDGateEvent, error) {
	if limit <= 0 {
		limit = 100
	}
	rows, err := s.pool.Query(ctx, `SELECT `+dodGateEventColumns+
		` FROM dod_gate_events WHERE project_id=$1::uuid
		ORDER BY created_at DESC, id DESC LIMIT $2`, projectID, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []DoDGateEvent{}
	for rows.Next() {
		event, err := scanDoDGateEvent(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, event)
	}
	return out, rows.Err()
}
