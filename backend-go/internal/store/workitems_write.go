package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"reflect"
	"sort"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// Write-path errors. The API layer maps each one to the Python reference's
// HTTP status and message.
var (
	ErrRevisionConflict  = errors.New("revision conflict")
	ErrInvalidTransition = errors.New("invalid transition")
	ErrStatusInactive    = errors.New("status inactive")
	ErrStatusUnknown     = errors.New("status unknown")
	ErrBlockedByOpenItem = errors.New("blocked by an open work item")
	ErrNoItemAccess      = errors.New("no access to this work item")
)

// TransitionError carries the Python message that must reach the client.
type TransitionError struct{ Detail string }

// Error implements the error interface with the Python detail text.
func (e TransitionError) Error() string { return e.Detail }

// Unwrap lets callers test a TransitionError with errors.Is(ErrInvalidTransition).
func (e TransitionError) Unwrap() error { return ErrInvalidTransition }

// StatusError carries a status-validation message.
type StatusError struct{ Detail string }

// Error implements the error interface with the status-validation text.
func (e StatusError) Error() string { return e.Detail }

// Unwrap lets callers test a StatusError with errors.Is(ErrStatusUnknown).
func (e StatusError) Unwrap() error { return ErrStatusUnknown }

// Querier is the shared query surface of the pool and a transaction.
type Querier interface {
	QueryRow(ctx context.Context, sql string, args ...any) pgx.Row
	Query(ctx context.Context, sql string, args ...any) (pgx.Rows, error)
	Exec(ctx context.Context, sql string, args ...any) (pgconn.CommandTag, error)
}

// builtInStatusCategories mirrors app/work_items/categories.py.
var builtInStatusCategories = map[string]string{
	"needs_triage":       "todo",
	"needs_review":       "todo",
	"ready_for_planning": "todo",
	"in_progress":        "in_progress",
	"needs_validation":   "in_progress",
	"done":               "done",
	"closed":             "done",
}

// fixedTransitions mirrors ALLOWED_TRANSITIONS in app/work_items/service.py.
var fixedTransitions = map[string][]string{
	"needs_triage":       {"needs_review", "ready_for_planning", "in_progress", "closed"},
	"needs_review":       {"needs_triage", "ready_for_planning", "closed"},
	"ready_for_planning": {"in_progress", "closed"},
	"in_progress":        {"needs_validation", "closed"},
	"needs_validation":   {"in_progress", "done", "closed"},
	"done":               {"closed"},
	"closed":             {},
}

// FixedTransitionAllowed reports whether the built-in workflow permits the hop.
func FixedTransitionAllowed(current, next string) bool {
	if current == next {
		return true
	}
	for _, candidate := range fixedTransitions[current] {
		if candidate == next {
			return true
		}
	}
	return false
}

// ResolutionFor ports the JR-M03 rule: entering the done class without an
// explicit resolution defaults to done; leaving it clears the resolution.
func ResolutionFor(nextCategory string, current *string) (string, bool) {
	if nextCategory == "done" {
		if current == nil || *current == "" {
			return "done", true
		}
		return "", false
	}
	if current != nil {
		return "", true
	}
	return "", false
}

const rankAlphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"

// IncrementRank ports app/work_items/ranking.py's tail-insert helper.
func IncrementRank(rank string) (string, error) {
	for _, r := range rank {
		if !strings.ContainsRune(rankAlphabet, r) {
			return "", fmt.Errorf("rank must only contain base62 ASCII characters")
		}
	}
	if rank == "" {
		return "0", nil
	}
	stripped := strings.TrimRight(rank, "z")
	if stripped == "" {
		return rank + "0", nil
	}
	last := stripped[len(stripped)-1]
	next := strings.IndexByte(rankAlphabet, last) + 1
	return stripped[:len(stripped)-1] + string(rankAlphabet[next]), nil
}

// WorkItemCreate carries the writable create columns.
type WorkItemCreate struct {
	Entrypoint           string
	Title                string
	Description          *string
	Type                 string
	Status               string
	Priority             string
	ProjectID            *string
	PortfolioID          *string
	TeamID               *string
	MilestoneID          *string
	ParentID             *string
	OwnerID              *string
	AcceptanceCriteria   *string
	Risk                 *string
	Tags                 *string
	DueDate              *time.Time
	SourceSummary        *string
	StartDate            *time.Time
	OriginalEstimate     *float64
	RemainingEstimate    *float64
	CompletionPercentage float64
	StoryPoints          *float64
	Resolution           *string
	ExecutionConstraints *string
	Clarifications       json.RawMessage
	TargetRepositoryID   *string
	AcceptanceItems      json.RawMessage
	RequirementKind      *string
	BusinessValue        *string
	ValueOutcome         *string
	ValueMetric          *string
	Stakeholder          *string
	Labels               []string
}

// Create field names in the order Python's sorted(model_dump().keys()) yields.
var workItemCreateChangedFields = []string{
	"acceptance_criteria", "acceptance_items", "business_value", "clarification_questions",
	"completion_percentage", "description", "due_date", "execution_constraints", "labels",
	"milestone_id", "original_estimate", "owner_id", "parent_id", "portfolio_id", "priority",
	"project_id", "remaining_estimate", "requirement_kind", "resolution", "risk",
	"source_summary", "stakeholder", "start_date", "status", "story_points", "tags",
	"target_repository_id", "team_id", "title", "type", "value_metric", "value_outcome",
}

// WorkItemUpdate carries an already-validated partial update.
type WorkItemUpdate struct {
	Email            CommentEmailConfig
	Entrypoint       string
	Fields           map[string]any
	Status           *string
	ExpectedRevision *int
	// Labels is set only when the body carried the key: nil means "leave the
	// labels untouched", an empty slice clears them (replace-all semantics).
	Labels *[]string
}

const auditInsert = `INSERT INTO audit_logs (id, user_id, action, entity_type, entity_id, changes, actor_type)
VALUES (gen_random_uuid(), $1::uuid, $2, 'work_item', $3, $4, $5)`

// auditPayload mirrors AuditService.log_work_item_mutation's JSON shape.
type auditPayload struct {
	Entrypoint     string   `json:"entrypoint"`
	FromStatus     *string  `json:"from_status"`
	ToStatus       *string  `json:"to_status"`
	BeforeRevision *int     `json:"before_revision"`
	AfterRevision  *int     `json:"after_revision"`
	ChangedFields  []string `json:"changed_fields"`
	CorrelationID  *string  `json:"correlation_id"`
	Extra          map[string]any
}

func (p auditPayload) encode() (string, error) {
	payload := map[string]any{
		"entrypoint":      p.Entrypoint,
		"from_status":     p.FromStatus,
		"to_status":       p.ToStatus,
		"before_revision": p.BeforeRevision,
		"after_revision":  p.AfterRevision,
		"changed_fields":  p.ChangedFields,
		"correlation_id":  p.CorrelationID,
	}
	for key, value := range p.Extra {
		payload[key] = value
	}
	encoded, err := json.Marshal(payload)
	return string(encoded), err
}

func scanWorkItemRow(row pgx.Row) (WorkItem, error) {
	var item WorkItem
	err := row.Scan(&item.ID, &item.Title, &item.Description, &item.Type, &item.Status,
		&item.Revision, &item.Priority, &item.PortfolioID, &item.TeamID, &item.ProjectID,
		&item.MilestoneID, &item.ParentID, &item.OwnerID, &item.ReporterID, &item.ProjectKey,
		&item.Number, &item.Rank, &item.AcceptanceCriteria, &item.AcceptanceItems,
		&item.ExecutionConstraints, &item.Clarifications, &item.Risk, &item.Tags,
		&item.DueDate, &item.SourceSummary, &item.StartDate, &item.OriginalEstimate,
		&item.RemainingEstimate, &item.CompletionPercentage, &item.StoryPoints,
		&item.Resolution, &item.RequirementKind, &item.BusinessValue, &item.ValueOutcome,
		&item.ValueMetric, &item.Stakeholder, &item.CreatedAt, &item.UpdatedAt,
		&item.Labels)
	return item, err
}

// WorkItemByID loads one item without applying visibility rules.
func (s *Store) WorkItemByID(ctx context.Context, id string) (WorkItem, error) {
	item, err := scanWorkItemRow(s.pool.QueryRow(ctx, workItemSelect+` WHERE w.id = $1::uuid`, id))
	if errors.Is(err, pgx.ErrNoRows) {
		return WorkItem{}, ErrNotFound
	}
	return item, err
}

// Principal builds the authz principal for a user id and admin flag.
func Principal(userID string, isAdmin bool) authz.Principal {
	return authz.Principal{UserID: userID, IsAdmin: isAdmin}
}

// EnsureWorkItemAccess ports access.py::ensure_work_item_access: project
// membership governs project items, admin or reporter governs projectless ones.
func EnsureWorkItemAccess(ctx context.Context, q Querier, userID string, isAdmin bool, item WorkItem, action string) error {
	if item.ProjectID != nil {
		return authz.EnsureProjectPermission(ctx, q, Principal(userID, isAdmin), item.ProjectID,
			authz.ResourceWorkItems, action)
	}
	if isAdmin || (item.ReporterID != nil && *item.ReporterID == userID) {
		return nil
	}
	return ErrNoItemAccess
}

// StatusCategory resolves one item's current status category.
func (s *Store) StatusCategory(ctx context.Context, item WorkItem) (string, error) {
	return s.statusCategoryFor(ctx, s.pool, item.ProjectID, item.Status)
}

// QueryRow/Query/Exec make *Store usable where a Querier is expected.
func (s *Store) QueryRow(ctx context.Context, sql string, args ...any) pgx.Row {
	return s.pool.QueryRow(ctx, sql, args...)
}

// Query runs a read statement on the pool and returns its rows.
func (s *Store) Query(ctx context.Context, sql string, args ...any) (pgx.Rows, error) {
	return s.pool.Query(ctx, sql, args...)
}

// Exec runs a statement on the pool and returns the command tag.
func (s *Store) Exec(ctx context.Context, sql string, args ...any) (pgconn.CommandTag, error) {
	return s.pool.Exec(ctx, sql, args...)
}

func (s *Store) statusCategoryFor(ctx context.Context, q Querier, projectID *string, key string) (string, error) {
	if projectID != nil {
		var category *string
		err := q.QueryRow(ctx,
			`SELECT category FROM workflow_statuses WHERE project_id = $1::uuid AND key = $2`,
			*projectID, key).Scan(&category)
		if err != nil && !errors.Is(err, pgx.ErrNoRows) {
			return "", err
		}
		if category != nil {
			return *category, nil
		}
	}
	if category, ok := builtInStatusCategories[key]; ok {
		return category, nil
	}
	return "todo", nil
}

func (s *Store) ensureStatusActive(ctx context.Context, q Querier, projectID *string, key string) error {
	_, builtIn := builtInStatusCategories[key]
	if projectID == nil {
		if !builtIn {
			return StatusError{Detail: fmt.Sprintf("无项目事项不支持状态 %s", key)}
		}
		return nil
	}
	var active *bool
	err := q.QueryRow(ctx,
		`SELECT is_active FROM workflow_statuses WHERE project_id = $1::uuid AND key = $2`,
		*projectID, key).Scan(&active)
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		return err
	}
	if active != nil {
		if !*active {
			return StatusError{Detail: fmt.Sprintf("状态 %s 已停用", key)}
		}
		return nil
	}
	if !builtIn {
		return StatusError{Detail: fmt.Sprintf("项目中不存在有效状态 %s", key)}
	}
	return nil
}

// hasOpenBlocker ports status.py::_items_with_open_blockers for one item.
func (s *Store) hasOpenBlocker(ctx context.Context, q Querier, item WorkItem) (bool, error) {
	if item.ProjectID == nil {
		return false, nil
	}
	var enforced bool
	err := q.QueryRow(ctx, `SELECT block_on_dependencies FROM projects WHERE id = $1::uuid`, *item.ProjectID).Scan(&enforced)
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		return false, err
	}
	if !enforced {
		return false, nil
	}
	var blocked bool
	err = q.QueryRow(ctx, `
SELECT EXISTS (
  SELECT 1
  FROM work_item_links l
  JOIN work_items b ON b.id = CASE WHEN l.link_type = 'blocks' THEN l.source_id ELSE l.target_id END
  WHERE l.link_type IN ('blocks', 'blocked_by')
    AND CASE WHEN l.link_type = 'blocks' THEN l.target_id ELSE l.source_id END = $1::uuid
    AND b.project_id = $2::uuid
    AND COALESCE(
      (SELECT ws.category FROM workflow_statuses ws WHERE ws.project_id = b.project_id AND ws.key = b.status),
      CASE b.status WHEN 'done' THEN 'done' WHEN 'closed' THEN 'done' ELSE 'todo' END
    ) <> 'done'
)`, item.ID, *item.ProjectID).Scan(&blocked)
	return blocked, err
}

// ensureTransitionAllowed ports status.py::_ensure_transition_allowed.
func (s *Store) ensureTransitionAllowed(ctx context.Context, q Querier, item WorkItem, nextStatus string) (string, error) {
	if err := s.ensureStatusActive(ctx, q, item.ProjectID, nextStatus); err != nil {
		return "", err
	}
	nextCategory, err := s.statusCategoryFor(ctx, q, item.ProjectID, nextStatus)
	if err != nil {
		return "", err
	}
	if nextCategory == "in_progress" || nextCategory == "done" {
		blocked, err := s.hasOpenBlocker(ctx, q, item)
		if err != nil {
			return "", err
		}
		if blocked {
			return "", TransitionError{Detail: "存在未完成的前置事项"}
		}
	}
	if item.Status == nextStatus {
		return nextCategory, nil
	}
	if item.ProjectID == nil && item.TeamID == nil {
		if !FixedTransitionAllowed(item.Status, nextStatus) {
			return "", TransitionError{Detail: fmt.Sprintf("不允许从 %s 流转到 %s", item.Status, nextStatus)}
		}
		return nextCategory, nil
	}
	var teamID *string
	var nextTeamID *string
	rows, err := q.Query(ctx, `
SELECT team_id::text, to_status FROM workflow_transitions
WHERE entity_type = 'work_item' AND from_status = $1 AND to_status = $2 AND is_active
  AND project_id = $3::uuid AND (team_id IS NULL OR team_id = $4::uuid)`,
		item.Status, nextStatus, *item.ProjectID, item.TeamID)
	if err != nil {
		return "", err
	}
	defer rows.Close()
	matched := false
	teamMatched := false
	for rows.Next() {
		if err := rows.Scan(&teamID, &nextTeamID); err != nil {
			return "", err
		}
		matched = true
		if teamID != nil {
			teamMatched = true
		}
	}
	if err := rows.Err(); err != nil {
		return "", err
	}
	if item.TeamID != nil && teamMatched {
		return nextCategory, nil
	}
	if matched {
		return nextCategory, nil
	}
	_, currentBuiltIn := builtInStatusCategories[item.Status]
	_, nextBuiltIn := builtInStatusCategories[nextStatus]
	if !currentBuiltIn || !nextBuiltIn {
		return "", TransitionError{Detail: fmt.Sprintf("自定义状态必须配置流转规则：%s → %s", item.Status, nextStatus)}
	}
	if !FixedTransitionAllowed(item.Status, nextStatus) {
		return "", TransitionError{Detail: fmt.Sprintf("不允许从 %s 流转到 %s", item.Status, nextStatus)}
	}
	return nextCategory, nil
}

func (s *Store) insertAudit(ctx context.Context, q Querier, userID, action, entityID string, payload auditPayload) error {
	encoded, err := payload.encode()
	if err != nil {
		return err
	}
	_, err = q.Exec(ctx, auditInsert, userID, action, entityID, encoded, "human")
	return err
}

// CreateWorkItem ports commands.create_work_item for the S3 slice: permission,
// status activation, project number, backlog tail rank and the audit row.
func (s *Store) CreateWorkItem(ctx context.Context, userID string, isAdmin bool, input WorkItemCreate) (WorkItem, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return WorkItem{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	item, err := s.CreateWorkItemTx(ctx, tx, userID, isAdmin, input)
	if err != nil {
		return WorkItem{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return WorkItem{}, err
	}
	return item, nil
}

// CreateWorkItemTx preserves governed creation in a caller-owned transaction.
// The caller commits or rolls back all side effects with its own operation.
func (s *Store) CreateWorkItemTx(ctx context.Context, tx pgx.Tx, userID string, isAdmin bool, input WorkItemCreate) (WorkItem, error) {
	if input.Entrypoint == "" {
		input.Entrypoint = "http"
	}
	if input.ProjectID != nil {
		if err := authz.EnsureProjectPermission(ctx, tx, Principal(userID, isAdmin), input.ProjectID,
			authz.ResourceWorkItems, authz.ActionCreate); err != nil {
			return WorkItem{}, err
		}
	}
	if err := s.ensureWorkItemOwner(ctx, tx, input.OwnerID, input.ProjectID); err != nil {
		return WorkItem{}, err
	}
	if err := s.ensureWorkItemAssociations(ctx, tx, input.ProjectID, input.PortfolioID, input.TeamID,
		input.ParentID, input.MilestoneID, nil); err != nil {
		return WorkItem{}, err
	}
	if err := s.validateTypeHierarchy(ctx, tx, input.Type, input.ParentID, input.ProjectID, nil); err != nil {
		return WorkItem{}, err
	}
	if err := s.ensureStatusActive(ctx, tx, input.ProjectID, input.Status); err != nil {
		return WorkItem{}, err
	}
	category, err := s.statusCategoryFor(ctx, tx, input.ProjectID, input.Status)
	if err != nil {
		return WorkItem{}, err
	}
	resolution := input.Resolution
	if value, set := ResolutionFor(category, resolution); set {
		resolution = &value
	}

	var number *int
	var rank *string
	if input.ProjectID != nil {
		var allocated int
		if err := tx.QueryRow(ctx,
			`UPDATE projects SET next_work_item_number = next_work_item_number + 1 WHERE id = $1::uuid RETURNING next_work_item_number`,
			*input.ProjectID).Scan(&allocated); err != nil {
			return WorkItem{}, err
		}
		if err := checkProjectEntry(ctx, tx, input.ProjectID, input.Status); err != nil {
			return WorkItem{}, err
		}
		allocated--
		number = &allocated
		var maxRank *string
		if err := tx.QueryRow(ctx,
			`SELECT max(rank) FROM work_items WHERE project_id = $1::uuid`, *input.ProjectID).Scan(&maxRank); err != nil {
			return WorkItem{}, err
		}
		base := ""
		if maxRank != nil {
			base = *maxRank
		}
		next, err := IncrementRank(base)
		if err != nil {
			return WorkItem{}, err
		}
		rank = &next
	}

	var acceptanceItems any
	if len(input.AcceptanceItems) > 0 {
		acceptanceItems = string(input.AcceptanceItems)
	}
	var clarifications any = "[]"
	if len(input.Clarifications) > 0 {
		clarifications = string(input.Clarifications)
	}
	var createdID string
	err = tx.QueryRow(ctx, `
INSERT INTO work_items (id, title, description, type, status, revision, priority, portfolio_id,
    team_id, project_id, milestone_id, number, rank, parent_id, owner_id, reporter_id,
    acceptance_criteria, risk, tags, due_date, source_summary, start_date,
    original_estimate, remaining_estimate, completion_percentage, story_points, resolution,
    execution_constraints, target_repository_id, acceptance_items, clarification_questions,
    requirement_kind, business_value, value_outcome, value_metric, stakeholder)
VALUES (gen_random_uuid(), $1, $2, $3, $4, 1, $5, $6::uuid, $7::uuid, $8::uuid, $9::uuid, $10, $11, $12::uuid,
    $13::uuid, $14::uuid, $15, $16, $17, $18, $19, $20, $21, $22, $23, $24, $25, $26,
    $27::uuid, $28::json, $29::json, $30, $31, $32, $33, $34)
RETURNING id::text`,
		input.Title, input.Description, input.Type, input.Status, input.Priority,
		input.PortfolioID, input.TeamID, input.ProjectID, input.MilestoneID, number, rank,
		input.ParentID, input.OwnerID, userID, input.AcceptanceCriteria, input.Risk,
		input.Tags, input.DueDate, input.SourceSummary, input.StartDate,
		input.OriginalEstimate, input.RemainingEstimate, input.CompletionPercentage,
		input.StoryPoints, resolution, input.ExecutionConstraints, input.TargetRepositoryID,
		acceptanceItems, clarifications, input.RequirementKind,
		input.BusinessValue, input.ValueOutcome, input.ValueMetric, input.Stakeholder).Scan(&createdID)
	if err != nil {
		return WorkItem{}, err
	}

	if len(input.Labels) > 0 && input.ProjectID != nil {
		if err := s.applyLabels(ctx, tx, createdID, *input.ProjectID, input.Labels); err != nil {
			return WorkItem{}, err
		}
	}

	item, err := scanWorkItemRow(tx.QueryRow(ctx, workItemSelect+` WHERE w.id = $1::uuid`, createdID))
	if err != nil {
		return WorkItem{}, err
	}

	toStatus := item.Status
	afterRevision := item.Revision
	payload := auditPayload{
		Entrypoint:    input.Entrypoint,
		ToStatus:      &toStatus,
		AfterRevision: &afterRevision,
		ChangedFields: workItemCreateChangedFields,
		Extra: map[string]any{
			"title":      item.Title,
			"project_id": item.ProjectID,
			"owner_id":   item.OwnerID,
		},
	}
	if err := s.insertAudit(ctx, tx, userID, "work_item.create", item.ID, payload); err != nil {
		return WorkItem{}, err
	}
	if err := recordWorkItemCreation(ctx, tx, userID, input.Entrypoint, item); err != nil {
		return WorkItem{}, err
	}
	return item, nil
}

// TransitionWorkItem ports change_work_item_status for one item.
func (s *Store) TransitionWorkItem(ctx context.Context, userID string, isAdmin bool, workItemID, nextStatus string, expected *int) (WorkItem, error) {
	return s.TransitionWorkItemFrom(ctx, userID, isAdmin, workItemID, nextStatus, expected, "http")
}

// TransitionWorkItemFrom is TransitionWorkItem with an explicit audit
// entrypoint, so the kanban move records "kanban" like the reference does.
func (s *Store) TransitionWorkItemFrom(ctx context.Context, userID string, isAdmin bool, workItemID, nextStatus string, expected *int, entrypoint string) (WorkItem, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return WorkItem{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	item, err := s.transitionWorkItemTx(ctx, tx, userID, isAdmin, workItemID, nextStatus, expected, entrypoint)
	if err != nil {
		return WorkItem{}, s.finishRejection(ctx, tx, err)
	}
	if err := tx.Commit(ctx); err != nil {
		return WorkItem{}, err
	}
	return item, nil
}

// transitionWorkItemTx is the body of one status change, running inside the
// caller's transaction so a kanban move commits its card record with it.
func (s *Store) transitionWorkItemTx(ctx context.Context, tx pgx.Tx, userID string, isAdmin bool, workItemID, nextStatus string, expected *int, entrypoint string) (WorkItem, error) {
	return s.transitionWorkItemMutationTx(ctx, tx, userID, isAdmin, workItemID, nextStatus, expected, entrypoint, true)
}

// transitionWorkItemMutationTx applies workflow and capacity checks before the revision CAS.
func (s *Store) transitionWorkItemMutationTx(ctx context.Context, tx pgx.Tx, userID string, isAdmin bool, workItemID, nextStatus string, expected *int, entrypoint string, audit bool) (WorkItem, error) {
	item, err := scanWorkItemRow(tx.QueryRow(ctx, workItemSelect+` WHERE w.id = $1::uuid`, workItemID))
	if errors.Is(err, pgx.ErrNoRows) {
		return WorkItem{}, ErrNotFound
	}
	if err != nil {
		return WorkItem{}, err
	}
	if err := EnsureWorkItemAccess(ctx, tx, userID, isAdmin, item, "edit"); err != nil {
		return WorkItem{}, err
	}
	if err := EnsureWorkflowTransitionTx(ctx, tx, Principal(userID, isAdmin), item.ProjectID, "work_item", &item.Status, nextStatus); err != nil {
		return WorkItem{}, err
	}
	nextCategory, err := s.ensureTransitionAllowed(ctx, tx, item, nextStatus)
	if err != nil {
		return WorkItem{}, err
	}
	beforeStatus := item.Status
	beforeRevision := item.Revision
	guard := item.Revision
	if expected != nil {
		guard = *expected
	}
	if err := checkAdmission(ctx, tx, item, nextStatus, userID, guard); err != nil {
		return WorkItem{}, err
	}
	resolutionValue, setResolution := ResolutionFor(nextCategory, item.Resolution)
	query := `UPDATE work_items SET status = $1, revision = revision + 1`
	args := []any{nextStatus}
	if setResolution {
		query += `, resolution = $2`
		if resolutionValue == "" {
			args = append(args, nil)
		} else {
			args = append(args, resolutionValue)
		}
	}
	args = append(args, workItemID, guard)
	query += fmt.Sprintf(` WHERE id = $%d::uuid AND revision = $%d RETURNING id::text`, len(args)-1, len(args))
	var updatedID string
	err = tx.QueryRow(ctx, query, args...).Scan(&updatedID)
	if errors.Is(err, pgx.ErrNoRows) {
		return WorkItem{}, ErrRevisionConflict
	}
	if err != nil {
		return WorkItem{}, err
	}
	updated, err := scanWorkItemRow(tx.QueryRow(ctx, workItemSelect+` WHERE w.id = $1::uuid`, updatedID))
	if err != nil {
		return WorkItem{}, err
	}
	toStatus := updated.Status
	before := beforeStatus
	afterRevision := updated.Revision
	payload := auditPayload{
		Entrypoint:     entrypoint,
		FromStatus:     &before,
		ToStatus:       &toStatus,
		BeforeRevision: &beforeRevision,
		AfterRevision:  &afterRevision,
		ChangedFields:  []string{},
	}
	if audit {
		if err := s.insertAudit(ctx, tx, userID, "work_item.status_change", updated.ID, payload); err != nil {
			return WorkItem{}, err
		}
	}
	if err := recordWorkItemUpdate(ctx, tx, userID, CommentEmailConfig{}, item, updated); err != nil {
		return WorkItem{}, err
	}
	return updated, nil
}

// UpdateWorkItem ports commands.update_work_item for field edits and status
// changes, keeping the single audit row and the single revision bump.
func (s *Store) UpdateWorkItem(ctx context.Context, userID string, isAdmin bool, workItemID string, input WorkItemUpdate) (WorkItem, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return WorkItem{}, err
	}
	defer tx.Rollback(ctx)
	item, err := s.UpdateWorkItemTx(ctx, tx, userID, isAdmin, workItemID, input)
	if err != nil {
		return WorkItem{}, s.finishRejection(ctx, tx, err)
	}
	if err := tx.Commit(ctx); err != nil {
		return WorkItem{}, err
	}
	return item, nil
}

// UpdateWorkItemTx applies a partial update inside the caller's transaction.
// The caller owns Commit and Rollback. Order inside the transaction: row read,
// edit-access check, project move, reference validation, status transition
// (CAS on revision, using ExpectedRevision when given), field update (CAS when
// no status change ran), label replacement, audit row, activity and
// notification effects. A stale revision yields ErrRevisionConflict. An update
// that changes nothing returns the fresh row without audit or revision bump.
func (s *Store) UpdateWorkItemTx(ctx context.Context, tx pgx.Tx, userID string, isAdmin bool, workItemID string, input WorkItemUpdate) (WorkItem, error) {
	if input.Entrypoint == "" {
		input.Entrypoint = "http"
	}

	item, done, err := s.wiWriteUpdatePreconditions(ctx, tx, userID, isAdmin, workItemID, input)
	if err != nil {
		return WorkItem{}, err
	}
	if done {
		return item, nil
	}

	targetProjectID, projectSet := wiWriteTargetProject(item, input.Fields)
	movedNumber, moved, err := s.applyProjectMove(ctx, tx, userID, isAdmin, item, targetProjectID)
	if err != nil {
		return WorkItem{}, err
	}
	if err = s.wiWriteEnsureUpdateReferences(ctx, tx, item, input.Fields, targetProjectID, projectSet); err != nil {
		return WorkItem{}, err
	}

	beforeStatus, beforeRevision := item.Status, item.Revision
	statusChanged := input.Status != nil && *input.Status != item.Status
	if moved {
		status := item.Status
		if input.Status != nil {
			status = *input.Status
		}
		if err := checkProjectEntry(ctx, tx, targetProjectID, status); err != nil {
			return WorkItem{}, err
		}
	}
	if statusChanged {
		if err = s.wiWriteApplyStatusChange(ctx, tx, userID, isAdmin, item, workItemID, input); err != nil {
			return WorkItem{}, err
		}
	}

	changed, err := wiWriteChangedFields(ctx, tx, workItemID, input.Fields)
	if err != nil {
		return WorkItem{}, err
	}
	if wiWriteIsNoopUpdate(input, statusChanged, changed, moved) {
		return scanWorkItemRow(tx.QueryRow(ctx, workItemSelect+` WHERE w.id = $1::uuid`, workItemID))
	}
	if moved {
		changed["number"] = movedNumber
	}
	if err = s.wiWriteApplyChangedFields(ctx, tx, workItemID, item, input, changed, statusChanged); err != nil {
		return WorkItem{}, err
	}
	input.Fields = changed
	if err = s.wiWriteApplyLabels(ctx, tx, workItemID, targetProjectID, input.Labels); err != nil {
		return WorkItem{}, err
	}

	updated, err := scanWorkItemRow(tx.QueryRow(ctx, workItemSelect+` WHERE w.id = $1::uuid`, workItemID))
	if err != nil {
		return WorkItem{}, err
	}
	if err = s.wiWriteAuditUpdate(ctx, tx, userID, input, statusChanged, beforeStatus, beforeRevision, updated); err != nil {
		return WorkItem{}, err
	}
	if err = recordWorkItemUpdate(ctx, tx, userID, input.Email, item, updated); err != nil {
		return WorkItem{}, err
	}
	return updated, nil
}

// wiWriteUpdatePreconditions loads the item, enforces edit access and reports
// whether the request carries nothing to change. It only reads and takes no
// lock, so the caller's transaction owns isolation.
func (s *Store) wiWriteUpdatePreconditions(ctx context.Context, tx pgx.Tx, userID string, isAdmin bool, workItemID string, input WorkItemUpdate) (WorkItem, bool, error) {
	item, err := scanWorkItemRow(tx.QueryRow(ctx, workItemSelect+` WHERE w.id = $1::uuid`, workItemID))
	if errors.Is(err, pgx.ErrNoRows) {
		return WorkItem{}, false, ErrNotFound
	}
	if err != nil {
		return WorkItem{}, false, err
	}
	if err = EnsureWorkItemAccess(ctx, tx, userID, isAdmin, item, "edit"); err != nil {
		return WorkItem{}, false, err
	}
	if wiWriteNoFields(input) {
		return item, true, nil
	}
	if err = ensureEffectiveDateRange(item, input.Fields); err != nil {
		return WorkItem{}, false, err
	}
	return item, false, nil
}

// wiWriteNoFields reports whether the request carries no status, field or label
// change.
func wiWriteNoFields(input WorkItemUpdate) bool {
	return input.Status == nil && len(input.Fields) == 0 && input.Labels == nil
}

// wiWriteTargetProject returns the project the item belongs to after the update
// and whether the request set project_id at all.
func wiWriteTargetProject(item WorkItem, fields map[string]any) (*string, bool) {
	raw, set := fields["project_id"]
	if !set {
		return item.ProjectID, false
	}
	return fieldPtr(raw), true
}

// wiWriteChangedFields keeps the columns whose value differs from the stored row,
// matching the Python "converted value != current attribute" filter. It only
// reads.
func wiWriteChangedFields(ctx context.Context, q Querier, workItemID string, fields map[string]any) (map[string]any, error) {
	changed := map[string]any{}
	if len(fields) == 0 {
		return changed, nil
	}
	previous, err := scanWorkItemRow(q.QueryRow(ctx, workItemSelect+` WHERE w.id = $1::uuid`, workItemID))
	if err != nil {
		return nil, err
	}
	for column, value := range fields {
		if fieldDiffers(previous, column, value) {
			changed[column] = value
		}
	}
	return changed, nil
}

// wiWriteIsNoopUpdate reports whether the request changed nothing, so the caller
// can return the fresh row without an audit row or a revision bump.
func wiWriteIsNoopUpdate(input WorkItemUpdate, statusChanged bool, changed map[string]any, moved bool) bool {
	return !statusChanged && len(changed) == 0 && !moved && input.Labels == nil
}

// wiWriteApplyChangedFields writes the changed columns. A status change already
// bumped the revision, so only the plain field path applies the revision CAS;
// its guard is ExpectedRevision when the caller set one, else the loaded
// revision. A lost CAS yields ErrRevisionConflict.
func (s *Store) wiWriteApplyChangedFields(ctx context.Context, tx pgx.Tx, workItemID string, item WorkItem, input WorkItemUpdate, changed map[string]any, statusChanged bool) error {
	if len(changed) == 0 {
		return nil
	}
	if statusChanged {
		return applyFields(ctx, tx, workItemID, changed)
	}
	guard := item.Revision
	if input.ExpectedRevision != nil {
		guard = *input.ExpectedRevision
	}
	return applyFieldsCAS(ctx, tx, workItemID, changed, guard)
}

// wiWriteApplyLabels replaces the item labels when the request carried the key:
// an empty slice clears them. Labels are project scoped, so a projectless item
// skips the replacement.
func (s *Store) wiWriteApplyLabels(ctx context.Context, tx pgx.Tx, workItemID string, projectID *string, labels *[]string) error {
	if labels == nil || projectID == nil {
		return nil
	}
	return s.applyLabels(ctx, tx, workItemID, *projectID, *labels)
}

// wiWriteEnsureUpdateReferences validates repository, owner, association and
// type-hierarchy references against the target project. It only reads.
func (s *Store) wiWriteEnsureUpdateReferences(ctx context.Context, tx pgx.Tx, item WorkItem, fields map[string]any, targetProjectID *string, projectSet bool) error {
	if repository, ok := fields["target_repository_id"]; ok && repository != nil {
		if repositoryID, ok := repository.(string); ok {
			if err := s.ensureRepositoryInProject(ctx, tx, repositoryID, targetProjectID); err != nil {
				return err
			}
		}
	}
	if _, ok := fields["owner_id"]; ok {
		if err := s.ensureWorkItemOwner(ctx, tx, fieldPtr(fields["owner_id"]), targetProjectID); err != nil {
			return err
		}
	}
	associationsTouched := projectSet
	for _, name := range []string{"parent_id", "team_id", "portfolio_id", "milestone_id"} {
		if _, ok := fields[name]; ok {
			associationsTouched = true
		}
	}
	if associationsTouched {
		if err := s.ensureWorkItemAssociations(ctx, tx, targetProjectID,
			effectiveField(fields, "portfolio_id", item.PortfolioID),
			effectiveField(fields, "team_id", item.TeamID),
			effectiveField(fields, "parent_id", item.ParentID),
			effectiveField(fields, "milestone_id", item.MilestoneID),
			&item.ID); err != nil {
			return err
		}
	}
	_, typeSet := fields["type"]
	_, parentSet := fields["parent_id"]
	if typeSet || parentSet {
		effectiveType := item.Type
		if typeSet {
			if value, ok := fields["type"].(string); ok {
				effectiveType = value
			}
		}
		if err := s.validateTypeHierarchy(ctx, tx, effectiveType,
			effectiveField(fields, "parent_id", item.ParentID), targetProjectID, &item.ID); err != nil {
			return err
		}
	}
	return nil
}

// wiWriteApplyStatusChange checks the workflow rules and writes the new
// status with a revision CAS (guard is ExpectedRevision or the loaded
// revision). It clears "resolution" from input.Fields when the target
// category is not done. A lost CAS returns ErrRevisionConflict.
func (s *Store) wiWriteApplyStatusChange(ctx context.Context, tx pgx.Tx, userID string, isAdmin bool, item WorkItem, workItemID string, input WorkItemUpdate) error {
	if err := EnsureWorkflowTransitionTx(ctx, tx, Principal(userID, isAdmin), item.ProjectID, "work_item", &item.Status, *input.Status); err != nil {
		return err
	}
	nextCategory, err := s.ensureTransitionAllowed(ctx, tx, item, *input.Status)
	if err != nil {
		return err
	}
	if nextCategory != "done" {
		delete(input.Fields, "resolution")
	}
	guard := item.Revision
	if input.ExpectedRevision != nil {
		guard = *input.ExpectedRevision
	}
	target, _ := wiWriteTargetProject(item, input.Fields)
	if sameOptionalUUID(item.ProjectID, target) {
		if err := checkAdmission(ctx, tx, item, *input.Status, userID, guard); err != nil {
			return err
		}
	}
	resolutionValue, setResolution := ResolutionFor(nextCategory, item.Resolution)
	query := `UPDATE work_items SET status = $1, revision = revision + 1`
	args := []any{*input.Status}
	if setResolution {
		query += `, resolution = $2`
		if resolutionValue == "" {
			args = append(args, nil)
		} else {
			args = append(args, resolutionValue)
		}
	}
	args = append(args, workItemID, guard)
	query += fmt.Sprintf(` WHERE id = $%d::uuid AND revision = $%d RETURNING id::text`, len(args)-1, len(args))
	var updatedID string
	err = tx.QueryRow(ctx, query, args...).Scan(&updatedID)
	if errors.Is(err, pgx.ErrNoRows) {
		return ErrRevisionConflict
	}
	return err
}

// wiWriteAuditUpdate writes the work_item.update or status_change audit row
// and then the activity and notification effects, in the caller's transaction.
func (s *Store) wiWriteAuditUpdate(ctx context.Context, tx pgx.Tx, userID string, input WorkItemUpdate, statusChanged bool, beforeStatus string, beforeRevision int, updated WorkItem) error {
	changedFields := make([]string, 0, len(input.Fields)+1)
	for column := range input.Fields {
		if column == "number" {
			continue
		}
		changedFields = append(changedFields, pythonFieldName(column))
	}
	if input.Labels != nil {
		changedFields = append(changedFields, "labels")
	}
	sort.Strings(changedFields)
	toStatus := updated.Status
	from := beforeStatus
	before := beforeRevision
	afterRevision := updated.Revision
	action := "work_item.update"
	if statusChanged {
		action = "work_item.status_change"
	}
	payload := auditPayload{
		Entrypoint:     input.Entrypoint,
		FromStatus:     &from,
		ToStatus:       &toStatus,
		BeforeRevision: &before,
		AfterRevision:  &afterRevision,
		ChangedFields:  changedFields,
	}
	return s.insertAudit(ctx, tx, userID, action, updated.ID, payload)
}

func applyFields(ctx context.Context, q Querier, workItemID string, fields map[string]any) error {
	columns := pythonColumns(fields)
	assignments := make([]string, 0, len(columns))
	args := []any{}
	for position, column := range columns {
		assignments = append(assignments, fmt.Sprintf("%s = $%d", column, position+1))
		args = append(args, fields[column])
	}
	args = append(args, workItemID)
	query := fmt.Sprintf("UPDATE work_items SET %s WHERE id = $%d::uuid", strings.Join(assignments, ", "), len(args))
	_, err := q.Exec(ctx, query, args...)
	return err
}

func applyFieldsCAS(ctx context.Context, q Querier, workItemID string, fields map[string]any, guard int) error {
	columns := pythonColumns(fields)
	assignments := make([]string, 0, len(columns)+1)
	args := []any{}
	for position, column := range columns {
		assignments = append(assignments, fmt.Sprintf("%s = $%d", column, position+1))
		args = append(args, fields[column])
	}
	assignments = append(assignments, "revision = revision + 1")
	args = append(args, workItemID, guard)
	query := fmt.Sprintf("UPDATE work_items SET %s WHERE id = $%d::uuid AND revision = $%d RETURNING id::text",
		strings.Join(assignments, ", "), len(args)-1, len(args))
	var updatedID string
	err := q.QueryRow(ctx, query, args...).Scan(&updatedID)
	if errors.Is(err, pgx.ErrNoRows) {
		return ErrRevisionConflict
	}
	return err
}

func pythonColumns(fields map[string]any) []string {
	columns := make([]string, 0, len(fields))
	for column := range fields {
		columns = append(columns, column)
	}
	sort.Strings(columns)
	return columns
}

// pythonFieldName maps a column to the audit payload's field name.
func pythonFieldName(column string) string {
	return column
}

// TransitionTarget mirrors WorkItemTransitionTarget.
type TransitionTarget struct {
	ToStatus   string
	ToCategory string
	Source     string
}

// AllowedTransitions ports transitions.py::allowed_transitions. It only reads
// (no transaction, no locks). Fixed transitions are labelled "default"; active
// project workflow rules that the caller's role satisfies are labelled
// "workflow_rule". A team rule overrides a project-wide rule for the same
// target status.
func (s *Store) AllowedTransitions(ctx context.Context, userID string, isAdmin bool, item WorkItem) ([]TransitionTarget, error) {
	role := ""
	if item.ProjectID != nil {
		resolved, err := authz.ProjectRole(ctx, s.pool, Principal(userID, isAdmin), item.ProjectID)
		if err != nil {
			return nil, err
		}
		role = resolved
	} else if isAdmin {
		role = "owner"
	}
	targets := map[string]string{}
	for _, next := range fixedTransitions[item.Status] {
		targets[next] = "default"
	}
	if item.ProjectID != nil {
		rules, err := s.wiWriteWorkflowRules(ctx, item)
		if err != nil {
			return nil, err
		}
		wiWriteApplyWorkflowRules(targets, rules, item.TeamID, role)
	}
	names := make([]string, 0, len(targets))
	for name := range targets {
		names = append(names, name)
	}
	sort.Strings(names)
	result := make([]TransitionTarget, 0, len(names))
	for _, name := range names {
		category, err := s.statusCategoryFor(ctx, s.pool, item.ProjectID, name)
		if err != nil {
			return nil, err
		}
		result = append(result, TransitionTarget{ToStatus: name, ToCategory: category, Source: targets[name]})
	}
	return result, nil
}

// wiWriteWorkflowRule is one active workflow_transitions row.
type wiWriteWorkflowRule struct {
	teamID       *string
	toStatus     string
	roleRequired *string
}

// wiWriteWorkflowRules loads the active work_item rules for the item's
// current status, scoped to its project and (team-less or same) team.
func (s *Store) wiWriteWorkflowRules(ctx context.Context, item WorkItem) ([]wiWriteWorkflowRule, error) {
	rows, err := s.pool.Query(ctx, `
SELECT team_id::text, to_status, role_required FROM workflow_transitions
WHERE entity_type = 'work_item' AND from_status = $1 AND is_active
  AND project_id = $2::uuid AND (team_id IS NULL OR team_id = $3::uuid)
ORDER BY to_status`, item.Status, *item.ProjectID, item.TeamID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	rules := []wiWriteWorkflowRule{}
	for rows.Next() {
		var entry wiWriteWorkflowRule
		if err := rows.Scan(&entry.teamID, &entry.toStatus, &entry.roleRequired); err != nil {
			return nil, err
		}
		rules = append(rules, entry)
	}
	return rules, rows.Err()
}

// wiWriteApplyWorkflowRules adds every rule the role satisfies to targets.
// A team-less rule is skipped when a team rule covers the same status.
func wiWriteApplyWorkflowRules(targets map[string]string, rules []wiWriteWorkflowRule, itemTeamID *string, role string) {
	teamTargets := map[string]bool{}
	if itemTeamID != nil {
		for _, entry := range rules {
			if entry.teamID != nil && *entry.teamID == *itemTeamID {
				teamTargets[entry.toStatus] = true
			}
		}
	}
	for _, entry := range rules {
		if itemTeamID != nil && entry.teamID == nil && teamTargets[entry.toStatus] {
			continue
		}
		allowedRole := entry.roleRequired == nil || *entry.roleRequired == "" ||
			*entry.roleRequired == "any" || *entry.roleRequired == role
		if !allowedRole {
			continue
		}
		targets[entry.toStatus] = "workflow_rule"
	}
}

// fieldDiffers compares one column with the loaded item, matching Python's
// "converted value != current attribute" filter. Unknown columns and date
// columns always count as changed.
func fieldDiffers(item WorkItem, column string, value any) bool {
	switch column {
	case "title":
		return value != item.Title
	case "type":
		return value != item.Type
	case "priority":
		return value != item.Priority
	case "status":
		return value != item.Status
	case "clarification_questions":
		return !sameJSON(item.Clarifications, value)
	case "acceptance_items":
		return !sameJSON(item.AcceptanceItems, value)
	}
	if current, ok := wiWriteNullableColumn(item, column); ok {
		return !equalStrings(current, value)
	}
	return true
}

// wiWriteNullableColumn returns the nullable text attribute behind a column
// name. The bool is false when the column is not a nullable text attribute.
func wiWriteNullableColumn(item WorkItem, column string) (*string, bool) {
	switch column {
	case "description":
		return item.Description, true
	case "acceptance_criteria":
		return item.AcceptanceCriteria, true
	case "risk":
		return item.Risk, true
	case "tags":
		return item.Tags, true
	case "source_summary":
		return item.SourceSummary, true
	case "execution_constraints":
		return item.ExecutionConstraints, true
	case "requirement_kind":
		return item.RequirementKind, true
	case "business_value":
		return item.BusinessValue, true
	case "value_outcome":
		return item.ValueOutcome, true
	case "value_metric":
		return item.ValueMetric, true
	case "stakeholder":
		return item.Stakeholder, true
	case "resolution":
		return item.Resolution, true
	case "owner_id":
		return item.OwnerID, true
	case "milestone_id":
		return item.MilestoneID, true
	case "parent_id":
		return item.ParentID, true
	case "portfolio_id":
		return item.PortfolioID, true
	case "team_id":
		return item.TeamID, true
	case "project_id":
		return item.ProjectID, true
	}
	return nil, false
}

// sameJSON compares a JSONB column with the raw JSON text the body carried.
func sameJSON(current []byte, value any) bool {
	text, ok := value.(string)
	if !ok {
		return false
	}
	var left, right any
	if json.Unmarshal(current, &left) != nil || json.Unmarshal([]byte(text), &right) != nil {
		return false
	}
	return reflect.DeepEqual(left, right)
}

func equalStrings(current *string, value any) bool {
	if value == nil {
		return current == nil
	}
	text, ok := value.(string)
	if !ok {
		return false
	}
	return current != nil && *current == text
}
