package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strconv"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// Sprints port app/sprints: sprint CRUD, the start/complete lifecycle with
// carry-over, sprint membership, and the sprint board.
const (
	SprintPlanning  = "planning"
	SprintActive    = "active"
	SprintCompleted = "completed"
	SprintCancelled = "cancelled"
)

var (
	// ErrSprintNotFound reports a missing sprint.
	ErrSprintNotFound = errors.New("sprint not found")
	// ErrSprintItemNotFound reports a membership row that no longer exists.
	ErrSprintItemNotFound = errors.New("sprint item not found")
	// ErrProjectNotFound reports a missing project key.
	ErrProjectNotFound = errors.New("project not found")
)

// Sprint is one sprint row.
type Sprint struct {
	ID        string
	ProjectID string
	Name      string
	Goal      *string
	Status    string
	StartDate *time.Time
	EndDate   *time.Time
	CreatedAt time.Time
	UpdatedAt time.Time
}

// SprintItem projects the membership row plus the linked work item's business
// fields (JR-M09: sprint items store membership only).
type SprintItem struct {
	ID          string
	SprintID    string
	WorkItemID  string
	AssigneeID  *string
	ReviewerID  *string
	CreatedAt   time.Time
	UpdatedAt   time.Time
	ItemType    string
	Title       string
	Description *string
	Status      string
	StoryPoints *float64
	Number      *int
	Key         *string
	OwnerID     *string
	Rank        *string
	Revision    int
	// RemainingEstimate feeds the snapshot's remaining hours.
	RemainingEstimate *float64
}

// SprintCreate is the create payload.
type SprintCreate struct {
	ProjectID string
	Name      string
	Goal      *string
	StartDate *string
	EndDate   *string
}

// SprintUpdate carries only the fields the request set.
type SprintUpdate struct {
	Name      *string
	Goal      *string
	HasGoal   bool
	Status    *string
	StartDate *string
	HasStart  bool
	EndDate   *string
	HasEnd    bool
}

// SprintOutcome is the complete-sprint summary.
type SprintOutcome struct {
	CompletedItems  int
	UnfinishedItems int
	MovedItems      int
	SnapshotDate    time.Time
}

const sprintSelect = `SELECT s.id::text, s.project_id::text, s.name, s.goal, s.status,
	s.start_date, s.end_date, s.created_at, s.updated_at FROM sprints s`

func scanSprintRow(row pgx.Row) (Sprint, error) {
	var sprint Sprint
	err := row.Scan(&sprint.ID, &sprint.ProjectID, &sprint.Name, &sprint.Goal,
		&sprint.Status, &sprint.StartDate, &sprint.EndDate, &sprint.CreatedAt, &sprint.UpdatedAt)
	return sprint, err
}

// SprintByID loads one sprint.
func (s *Store) SprintByID(ctx context.Context, sprintID string) (Sprint, error) {
	sprint, err := scanSprintRow(s.pool.QueryRow(ctx, sprintSelect+` WHERE s.id = $1::uuid`, sprintID))
	if errors.Is(err, pgx.ErrNoRows) {
		return Sprint{}, ErrSprintNotFound
	}
	return sprint, err
}

// loadSprintFor resolves a sprint and checks one project permission on it.
func (s *Store) loadSprintFor(ctx context.Context, p authz.Principal, sprintID, action string) (Sprint, error) {
	sprint, err := s.SprintByID(ctx, sprintID)
	if err != nil {
		return Sprint{}, err
	}
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, ptrString(sprint.ProjectID), authz.ResourceSprints, action); err != nil {
		return Sprint{}, err
	}
	return sprint, nil
}

// ListSprints ports list_sprints; the reference query has no ORDER BY.
func (s *Store) ListSprints(ctx context.Context, p authz.Principal, projectID string, skip, limit int) ([]Sprint, error) {
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, ptrString(projectID), authz.ResourceSprints, authz.ActionView); err != nil {
		return nil, err
	}
	rows, err := s.pool.Query(ctx, sprintSelect+` WHERE s.project_id = $1::uuid OFFSET $2 LIMIT $3`, projectID, skip, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	sprints := []Sprint{}
	for rows.Next() {
		sprint, err := scanSprintRow(rows)
		if err != nil {
			return nil, err
		}
		sprints = append(sprints, sprint)
	}
	return sprints, rows.Err()
}

// GetSprint ports get_sprint.
func (s *Store) GetSprint(ctx context.Context, p authz.Principal, sprintID string) (Sprint, error) {
	return s.loadSprintFor(ctx, p, sprintID, authz.ActionView)
}

// CreateSprint ports create_sprint.
func (s *Store) CreateSprint(ctx context.Context, p authz.Principal, input SprintCreate) (Sprint, error) {
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, ptrString(input.ProjectID), authz.ResourceSprints, authz.ActionCreate); err != nil {
		return Sprint{}, err
	}
	row := s.pool.QueryRow(ctx, `INSERT INTO sprints (id, project_id, name, goal, status, start_date, end_date,
		created_at, updated_at) VALUES (gen_random_uuid(), $1::uuid, $2, $3, $4, $5::date, $6::date, now(), now())
		RETURNING id::text, project_id::text, name, goal, status, start_date, end_date, created_at, updated_at`,
		input.ProjectID, input.Name, input.Goal, SprintPlanning, input.StartDate, input.EndDate)
	var sprint Sprint
	err := row.Scan(&sprint.ID, &sprint.ProjectID, &sprint.Name, &sprint.Goal, &sprint.Status,
		&sprint.StartDate, &sprint.EndDate, &sprint.CreatedAt, &sprint.UpdatedAt)
	return sprint, err
}

// UpdateSprint ports update_sprint, writing only the fields the request set.
func (s *Store) UpdateSprint(ctx context.Context, p authz.Principal, sprintID string, input SprintUpdate) (Sprint, error) {
	if _, err := s.loadSprintFor(ctx, p, sprintID, authz.ActionEdit); err != nil {
		return Sprint{}, err
	}
	sets := []string{"updated_at = now()"}
	args := []any{sprintID}
	add := func(column string, value any, cast string) {
		args = append(args, value)
		sets = append(sets, fmt.Sprintf("%s = $%d%s", column, len(args), cast))
	}
	if input.Name != nil {
		add("name", *input.Name, "")
	}
	if input.HasGoal {
		add("goal", input.Goal, "")
	}
	if input.Status != nil {
		add("status", *input.Status, "")
	}
	if input.HasStart {
		add("start_date", input.StartDate, "::date")
	}
	if input.HasEnd {
		add("end_date", input.EndDate, "::date")
	}
	query := `UPDATE sprints SET ` + joinComma(sets) + ` WHERE id = $1::uuid
		RETURNING id::text, project_id::text, name, goal, status, start_date, end_date, created_at, updated_at`
	var sprint Sprint
	err := s.pool.QueryRow(ctx, query, args...).Scan(&sprint.ID, &sprint.ProjectID, &sprint.Name,
		&sprint.Goal, &sprint.Status, &sprint.StartDate, &sprint.EndDate, &sprint.CreatedAt, &sprint.UpdatedAt)
	return sprint, err
}

// DeleteSprint ports delete_sprint. Memberships cascade like the reference's
// ORM cascade; snapshots block the delete on the foreign key in both.
func (s *Store) DeleteSprint(ctx context.Context, p authz.Principal, sprintID string) error {
	if _, err := s.loadSprintFor(ctx, p, sprintID, authz.ActionDelete); err != nil {
		return err
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	// Snapshots and memberships are the sprint's own history; the reference
	// removes both with it (T16).
	if _, err := tx.Exec(ctx, `DELETE FROM sprint_snapshots WHERE sprint_id = $1::uuid`, sprintID); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `DELETE FROM sprint_items WHERE sprint_id = $1::uuid`, sprintID); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `DELETE FROM sprints WHERE id = $1::uuid`, sprintID); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

func ptrString(value string) *string { return &value }

// StartSprint ports start_sprint: one active sprint per project.
func (s *Store) StartSprint(ctx context.Context, p authz.Principal, sprintID string) (Sprint, error) {
	if _, err := s.loadSprintFor(ctx, p, sprintID, authz.ActionEdit); err != nil {
		return Sprint{}, err
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return Sprint{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	sprint, err := scanSprintRow(tx.QueryRow(ctx, sprintSelect+` WHERE s.id = $1::uuid FOR UPDATE`, sprintID))
	if err != nil {
		return Sprint{}, err
	}
	if sprint.Status != SprintPlanning {
		return Sprint{}, RuleError{Status: 409, Detail: "只有规划中的迭代可以开始"}
	}
	var activeID *string
	err = tx.QueryRow(ctx, `SELECT id::text FROM sprints WHERE project_id = $1::uuid
		AND status = $2 AND id <> $3::uuid LIMIT 1`, sprint.ProjectID, SprintActive, sprintID).Scan(&activeID)
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		return Sprint{}, err
	}
	if activeID != nil {
		return Sprint{}, RuleError{Status: 409, Detail: "该项目已有进行中的迭代"}
	}
	updated, err := scanSprintRow(tx.QueryRow(ctx, `UPDATE sprints SET status = $2, updated_at = now()
		WHERE id = $1::uuid RETURNING id::text, project_id::text, name, goal, status, start_date, end_date,
		created_at, updated_at`, sprintID, SprintActive))
	if err != nil {
		return Sprint{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return Sprint{}, err
	}
	return updated, nil
}

// doneStatusKeys mirrors done_status_keys: active done-category statuses plus
// the built-in terminal keys.
func (s *Store) doneStatusKeys(ctx context.Context, q Querier, projectID string) (map[string]bool, error) {
	keys := map[string]bool{"done": true, "closed": true}
	rows, err := q.Query(ctx, `SELECT key FROM workflow_statuses
		WHERE project_id = $1::uuid AND category = 'done' AND is_active`, projectID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var key string
		if err := rows.Scan(&key); err != nil {
			return nil, err
		}
		keys[key] = true
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	for key, category := range builtInStatusCategories {
		if category == "done" {
			keys[key] = true
		}
	}
	return keys, nil
}

// resolveNextSprint validates where unfinished memberships go and loads the
// target sprint for the complete-sprint transition.
func (s *Store) resolveNextSprint(
	ctx context.Context, tx pgx.Tx, sprint Sprint, moveUnfinished string, nextSprintID *string,
) (*Sprint, error) {
	switch moveUnfinished {
	case "next_sprint":
		if nextSprintID == nil || *nextSprintID == "" {
			return nil, RuleError{Status: 422, Detail: "请选择承接未完成事项的下一个迭代"}
		}
		candidate, err := scanSprintRow(tx.QueryRow(ctx, sprintSelect+` WHERE s.id = $1::uuid`, *nextSprintID))
		if errors.Is(err, pgx.ErrNoRows) || (err == nil && candidate.ProjectID != sprint.ProjectID) {
			return nil, RuleError{Status: 422, Detail: "下一个迭代必须属于同一项目"}
		}
		if err != nil {
			return nil, err
		}
		if candidate.Status != SprintPlanning && candidate.Status != SprintActive {
			return nil, RuleError{Status: 422, Detail: "下一个迭代必须是规划中或进行中的迭代"}
		}
		return &candidate, nil
	case "backlog":
		return nil, nil
	default:
		return nil, RuleError{Status: 422, Detail: "未完成事项只能移到 backlog 或下一个迭代"}
	}
}

// CompleteSprint ports complete_sprint: settle unfinished memberships, write
// today's snapshot, and close the sprint in one transaction.
func (s *Store) CompleteSprint(
	ctx context.Context, p authz.Principal, sprintID, moveUnfinished string, nextSprintID *string,
) (SprintOutcome, error) {
	if _, err := s.loadSprintFor(ctx, p, sprintID, authz.ActionEdit); err != nil {
		return SprintOutcome{}, err
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return SprintOutcome{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	sprint, err := scanSprintRow(tx.QueryRow(ctx, sprintSelect+` WHERE s.id = $1::uuid FOR UPDATE`, sprintID))
	if err != nil {
		return SprintOutcome{}, err
	}
	if sprint.Status != SprintActive {
		return SprintOutcome{}, RuleError{Status: 409, Detail: "只有进行中的迭代可以完成"}
	}
	nextSprint, err := s.resolveNextSprint(ctx, tx, sprint, moveUnfinished, nextSprintID)
	if err != nil {
		return SprintOutcome{}, err
	}

	items, err := s.sprintItemsWithWorkItem(ctx, tx, sprintID)
	if err != nil {
		return SprintOutcome{}, err
	}
	doneKeys, err := s.doneStatusKeys(ctx, tx, sprint.ProjectID)
	if err != nil {
		return SprintOutcome{}, err
	}
	completed := 0
	unfinished := []SprintItem{}
	for _, item := range items {
		if doneKeys[item.Status] {
			completed++
			continue
		}
		unfinished = append(unfinished, item)
	}
	moved, err := s.moveUnfinishedSprintItems(ctx, tx, unfinished, nextSprint)
	if err != nil {
		return SprintOutcome{}, err
	}
	snapshotDate := time.Now().UTC().Truncate(24 * time.Hour)
	snapshotDate = time.Date(snapshotDate.Year(), snapshotDate.Month(), snapshotDate.Day(), 0, 0, 0, 0, time.UTC)
	if _, err := s.upsertSprintSnapshot(ctx, tx, sprint, items, snapshotDate, doneKeys); err != nil {
		return SprintOutcome{}, err
	}
	if _, err := tx.Exec(ctx, `UPDATE sprints SET status = $2, updated_at = now() WHERE id = $1::uuid`,
		sprintID, SprintCompleted); err != nil {
		return SprintOutcome{}, err
	}
	// Bind the sprint_closed AI retrospective intents inside the closure
	// transaction so a rolled-back completion cannot leave orphaned jobs and a
	// retried closure cannot duplicate them (dedupe key = rule+version+sprint).
	if _, err := s.EnqueueSprintClosedAutomationTx(ctx, tx, sprint.ProjectID, sprintID, &p.UserID); err != nil {
		return SprintOutcome{}, err
	}
	if sprintCompleteHook != nil {
		if err := sprintCompleteHook(); err != nil {
			return SprintOutcome{}, err
		}
	}
	if err := tx.Commit(ctx); err != nil {
		return SprintOutcome{}, err
	}
	return SprintOutcome{
		CompletedItems: completed, UnfinishedItems: len(unfinished), MovedItems: moved, SnapshotDate: snapshotDate,
	}, nil
}

// sprintCompleteHook lets the rollback test fail the last step before commit;
// production leaves it nil.
var sprintCompleteHook func() error

// moveUnfinishedSprintItems settles unfinished memberships and returns how many
// rows moved into the next sprint.
func (s *Store) moveUnfinishedSprintItems(
	ctx context.Context, tx pgx.Tx, unfinished []SprintItem, nextSprint *Sprint,
) (int, error) {
	if len(unfinished) == 0 {
		return 0, nil
	}
	if nextSprint == nil {
		for _, item := range unfinished {
			if _, err := tx.Exec(ctx, `DELETE FROM sprint_items WHERE id = $1::uuid`, item.ID); err != nil {
				return 0, err
			}
		}
		return 0, nil
	}
	existing := map[string]bool{}
	rows, err := tx.Query(ctx, `SELECT work_item_id::text FROM sprint_items WHERE sprint_id = $1::uuid`, nextSprint.ID)
	if err != nil {
		return 0, err
	}
	for rows.Next() {
		var workItemID string
		if err := rows.Scan(&workItemID); err != nil {
			rows.Close()
			return 0, err
		}
		existing[workItemID] = true
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return 0, err
	}
	moved := 0
	for _, item := range unfinished {
		if existing[item.WorkItemID] {
			if _, err := tx.Exec(ctx, `DELETE FROM sprint_items WHERE id = $1::uuid`, item.ID); err != nil {
				return 0, err
			}
			continue
		}
		if _, err := tx.Exec(ctx, `UPDATE sprint_items SET sprint_id = $2::uuid, updated_at = now() WHERE id = $1::uuid`,
			item.ID, nextSprint.ID); err != nil {
			return 0, err
		}
		existing[item.WorkItemID] = true
		moved++
	}
	return moved, nil
}

const sprintItemSelect = `SELECT si.id::text, si.sprint_id::text, si.work_item_id::text,
	si.assignee_id::text, si.reviewer_id::text, si.created_at, si.updated_at,
	w.type, w.title, w.description, w.status, w.story_points, w.number, p.key, w.owner_id::text,
	w.rank, w.revision, w.remaining_estimate
	FROM sprint_items si JOIN work_items w ON w.id = si.work_item_id
	LEFT JOIN projects p ON p.id = w.project_id`

func scanSprintItem(row pgx.Row) (SprintItem, error) {
	var item SprintItem
	err := row.Scan(&item.ID, &item.SprintID, &item.WorkItemID, &item.AssigneeID, &item.ReviewerID,
		&item.CreatedAt, &item.UpdatedAt, &item.ItemType, &item.Title, &item.Description, &item.Status,
		&item.StoryPoints, &item.Number, &item.Key, &item.OwnerID, &item.Rank, &item.Revision,
		&item.RemainingEstimate)
	return item, err
}

func (s *Store) sprintItemsWithWorkItem(ctx context.Context, q Querier, sprintID string) ([]SprintItem, error) {
	rows, err := q.Query(ctx, sprintItemSelect+` WHERE si.sprint_id = $1::uuid`, sprintID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	items := []SprintItem{}
	for rows.Next() {
		item, err := scanSprintItem(rows)
		if err != nil {
			return nil, err
		}
		items = append(items, item)
	}
	return items, rows.Err()
}

// ListSprintItems ports list_sprint_items (no ORDER BY in the reference).
func (s *Store) ListSprintItems(ctx context.Context, p authz.Principal, sprintID string) ([]SprintItem, error) {
	if _, err := s.loadSprintFor(ctx, p, sprintID, authz.ActionView); err != nil {
		return nil, err
	}
	return s.sprintItemsWithWorkItem(ctx, s.pool, sprintID)
}

// SprintItemCreate is the membership payload.
type SprintItemCreate struct {
	WorkItemID string
	AssigneeID *string
	ReviewerID *string
}

// SprintItemUpdate carries only the fields the request set.
type SprintItemUpdate struct {
	AssigneeID  *string
	HasAssignee bool
	ReviewerID  *string
	HasReviewer bool
}

// ensureExecutorEligible ports ensure_executor_eligible: humans must own or
// join the project, agents must be members.
func (s *Store) ensureExecutorEligible(ctx context.Context, q Querier, projectID string, assigneeID *string) error {
	if assigneeID == nil {
		return nil
	}
	var active bool
	var kind string
	err := q.QueryRow(ctx, `SELECT is_active, user_kind FROM users WHERE id = $1::uuid`, *assigneeID).Scan(&active, &kind)
	if errors.Is(err, pgx.ErrNoRows) || (err == nil && !active) {
		return RuleError{Status: 422, Detail: "执行者不存在或已停用"}
	}
	if err != nil {
		return err
	}
	if kind == "agent" {
		if !s.isProjectMember(ctx, q, projectID, *assigneeID) {
			return RuleError{Status: 422, Detail: "Agent 指派对象必须是项目成员"}
		}
		return nil
	}
	var ownerID *string
	err = q.QueryRow(ctx, `SELECT owner_id::text FROM projects WHERE id = $1::uuid`, projectID).Scan(&ownerID)
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		return err
	}
	if ownerID != nil && *ownerID == *assigneeID {
		return nil
	}
	if !s.isProjectMember(ctx, q, projectID, *assigneeID) {
		return RuleError{Status: 422, Detail: "执行者必须是该项目成员"}
	}
	return nil
}

// ensureReviewerEligible ports ensure_reviewer_eligible: reviewers are active
// humans who own or join the project.
func (s *Store) ensureReviewerEligible(ctx context.Context, q Querier, projectID string, reviewerID *string) error {
	if reviewerID == nil {
		return nil
	}
	var active bool
	var kind string
	err := q.QueryRow(ctx, `SELECT is_active, user_kind FROM users WHERE id = $1::uuid`, *reviewerID).Scan(&active, &kind)
	if errors.Is(err, pgx.ErrNoRows) || (err == nil && !active) {
		return RuleError{Status: 422, Detail: "评审人不存在或已停用"}
	}
	if err != nil {
		return err
	}
	if kind == "agent" {
		return RuleError{Status: 422, Detail: "评审人必须是人类成员"}
	}
	var ownerID *string
	err = q.QueryRow(ctx, `SELECT owner_id::text FROM projects WHERE id = $1::uuid`, projectID).Scan(&ownerID)
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		return err
	}
	if ownerID != nil && *ownerID == *reviewerID {
		return nil
	}
	if !s.isProjectMember(ctx, q, projectID, *reviewerID) {
		return RuleError{Status: 422, Detail: "评审人必须是该项目成员"}
	}
	return nil
}

func (s *Store) isProjectMember(ctx context.Context, q Querier, projectID, userID string) bool {
	var exists bool
	err := q.QueryRow(ctx, `SELECT true FROM project_members WHERE project_id = $1::uuid AND user_id = $2::uuid LIMIT 1`,
		projectID, userID).Scan(&exists)
	return err == nil && exists
}

// AddSprintItem ports add_sprint_item with the duplicate and exclusivity rules.
func (s *Store) AddSprintItem(ctx context.Context, p authz.Principal, sprintID string, input SprintItemCreate) (SprintItem, error) {
	sprint, err := s.loadSprintFor(ctx, p, sprintID, authz.ActionEdit)
	if err != nil {
		return SprintItem{}, err
	}
	if err := s.ensureExecutorEligible(ctx, s.pool, sprint.ProjectID, input.AssigneeID); err != nil {
		return SprintItem{}, err
	}
	if err := s.ensureReviewerEligible(ctx, s.pool, sprint.ProjectID, input.ReviewerID); err != nil {
		return SprintItem{}, err
	}
	var projectID *string
	err = s.pool.QueryRow(ctx, `SELECT project_id::text FROM work_items WHERE id = $1::uuid`, input.WorkItemID).Scan(&projectID)
	if errors.Is(err, pgx.ErrNoRows) {
		return SprintItem{}, RuleError{Status: 404, Detail: "工作事项不存在"}
	}
	if err != nil {
		return SprintItem{}, err
	}
	if projectID == nil || *projectID != sprint.ProjectID {
		return SprintItem{}, RuleError{Status: 422, Detail: "工作事项不属于该迭代所在项目"}
	}
	var sameSprint bool
	err = s.pool.QueryRow(ctx, `SELECT true FROM sprint_items WHERE sprint_id = $1::uuid AND work_item_id = $2::uuid LIMIT 1`,
		sprintID, input.WorkItemID).Scan(&sameSprint)
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		return SprintItem{}, err
	}
	if sameSprint {
		return SprintItem{}, RuleError{Status: 422, Detail: "该事项已在迭代中"}
	}
	if sprint.Status == SprintPlanning || sprint.Status == SprintActive {
		var elsewhere bool
		err = s.pool.QueryRow(ctx, `SELECT true FROM sprint_items si JOIN sprints sp ON sp.id = si.sprint_id
			WHERE si.work_item_id = $1::uuid AND sp.status IN ($2, $3) LIMIT 1`,
			input.WorkItemID, SprintPlanning, SprintActive).Scan(&elsewhere)
		if err != nil && !errors.Is(err, pgx.ErrNoRows) {
			return SprintItem{}, err
		}
		if elsewhere {
			return SprintItem{}, RuleError{Status: 409, Detail: "该事项已在进行中的迭代中"}
		}
	}
	var itemID string
	err = s.pool.QueryRow(ctx, `INSERT INTO sprint_items (id, sprint_id, work_item_id, assignee_id, reviewer_id,
		created_at, updated_at) VALUES (gen_random_uuid(), $1::uuid, $2::uuid, $3::uuid, $4::uuid, now(), now())
		RETURNING id::text`, sprintID, input.WorkItemID, input.AssigneeID, input.ReviewerID).Scan(&itemID)
	if err != nil {
		return SprintItem{}, err
	}
	return scanSprintItem(s.pool.QueryRow(ctx, sprintItemSelect+` WHERE si.id = $1::uuid`, itemID))
}

// UpdateSprintItem ports update_sprint_item, auditing a reviewer change.
func (s *Store) UpdateSprintItem(
	ctx context.Context, p authz.Principal, sprintID, itemID string, input SprintItemUpdate,
) (SprintItem, error) {
	sprint, err := s.loadSprintFor(ctx, p, sprintID, authz.ActionEdit)
	if err != nil {
		return SprintItem{}, err
	}
	var previousReviewer *string
	err = s.pool.QueryRow(ctx, `SELECT reviewer_id::text FROM sprint_items WHERE id = $1::uuid AND sprint_id = $2::uuid`,
		itemID, sprintID).Scan(&previousReviewer)
	if errors.Is(err, pgx.ErrNoRows) {
		return SprintItem{}, ErrSprintItemNotFound
	}
	if err != nil {
		return SprintItem{}, err
	}
	if input.HasAssignee {
		if err := s.ensureExecutorEligible(ctx, s.pool, sprint.ProjectID, input.AssigneeID); err != nil {
			return SprintItem{}, err
		}
	}
	if input.HasReviewer {
		if err := s.ensureReviewerEligible(ctx, s.pool, sprint.ProjectID, input.ReviewerID); err != nil {
			return SprintItem{}, err
		}
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return SprintItem{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	sets := []string{"updated_at = now()"}
	args := []any{itemID, sprintID}
	if input.HasAssignee {
		args = append(args, input.AssigneeID)
		sets = append(sets, fmt.Sprintf("assignee_id = $%d::uuid", len(args)))
	}
	if input.HasReviewer {
		args = append(args, input.ReviewerID)
		sets = append(sets, fmt.Sprintf("reviewer_id = $%d::uuid", len(args)))
	}
	if _, err := tx.Exec(ctx, `UPDATE sprint_items SET `+joinComma(sets)+
		` WHERE id = $1::uuid AND sprint_id = $2::uuid`, args...); err != nil {
		return SprintItem{}, err
	}
	if input.HasReviewer {
		changes := map[string]any{"from": previousReviewer, "to": input.ReviewerID}
		encoded, err := json.Marshal(changes)
		if err != nil {
			return SprintItem{}, err
		}
		if _, err := tx.Exec(ctx, `INSERT INTO audit_logs (id, user_id, action, entity_type, entity_id,
			changes, actor_type) VALUES (gen_random_uuid(), $1::uuid, $2, 'sprint_item', $3, $4, 'human')`,
			p.UserID, "sprint_item.reviewer_change", itemID, string(encoded)); err != nil {
			return SprintItem{}, err
		}
	}
	if err := tx.Commit(ctx); err != nil {
		return SprintItem{}, err
	}
	return scanSprintItem(s.pool.QueryRow(ctx, sprintItemSelect+` WHERE si.id = $1::uuid`, itemID))
}

// RemoveSprintItem ports remove_sprint_item.
func (s *Store) RemoveSprintItem(ctx context.Context, p authz.Principal, sprintID, itemID string) error {
	if _, err := s.loadSprintFor(ctx, p, sprintID, authz.ActionDelete); err != nil {
		return err
	}
	tag, err := s.pool.Exec(ctx, `DELETE FROM sprint_items WHERE id = $1::uuid AND sprint_id = $2::uuid`, itemID, sprintID)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return ErrSprintItemNotFound
	}
	return nil
}

// SprintBoardBuckets ports the sprint board: items bucketed by the linked item's
// lifecycle category, with needs_validation shown as its own review bucket.
func (s *Store) SprintBoardBuckets(ctx context.Context, p authz.Principal, sprintID string) (map[string][]SprintItem, error) {
	sprint, err := s.loadSprintFor(ctx, p, sprintID, authz.ActionView)
	if err != nil {
		return nil, err
	}
	items, err := s.sprintItemsWithWorkItem(ctx, s.pool, sprintID)
	if err != nil {
		return nil, err
	}
	buckets := map[string][]SprintItem{
		"todo": {}, "in_progress": {}, "in_review": {}, "done": {},
	}
	for _, item := range items {
		category, err := s.statusCategoryFor(ctx, s.pool, &sprint.ProjectID, item.Status)
		if err != nil {
			return nil, err
		}
		bucket := category
		if item.Status == "needs_validation" {
			bucket = "in_review"
		}
		buckets[bucket] = append(buckets[bucket], item)
	}
	return buckets, nil
}

// SprintSnapshotFact is one item's line in a snapshot's per-item history.
type SprintSnapshotFact struct {
	WorkItemID  string       `json:"work_item_id"`
	StoryPoints *pythonFloat `json:"story_points"`
	Category    string       `json:"category"`
}

// pythonFloat renders a float the way Python's json.dumps does, so a stored
// snapshot reads back identically from both implementations.
type pythonFloat float64

// MarshalJSON keeps the trailing ".0" Python writes for integral floats.
func (f pythonFloat) MarshalJSON() ([]byte, error) {
	return []byte(formatPythonFloat(float64(f))), nil
}

func formatPythonFloat(value float64) string {
	text := strconv.FormatFloat(value, 'f', -1, 64)
	if !strings.Contains(text, ".") {
		text += ".0"
	}
	return text
}

// SprintSnapshot is one persisted daily row.
type SprintSnapshot struct {
	ID              string
	SprintID        string
	SnapshotDate    time.Time
	TotalItems      int
	CompletedItems  int
	TotalPoints     float64
	CompletedPoints float64
	RemainingHours  float64
	SnapshotItems   json.RawMessage
}

const sprintSnapshotSelect = `SELECT id::text, sprint_id::text, snapshot_date, total_items,
	completed_items, total_points, completed_points, remaining_hours, snapshot_items
	FROM sprint_snapshots`

func scanSprintSnapshot(row pgx.Row) (SprintSnapshot, error) {
	var snapshot SprintSnapshot
	err := row.Scan(&snapshot.ID, &snapshot.SprintID, &snapshot.SnapshotDate, &snapshot.TotalItems,
		&snapshot.CompletedItems, &snapshot.TotalPoints, &snapshot.CompletedPoints,
		&snapshot.RemainingHours, &snapshot.SnapshotItems)
	return snapshot, err
}

// BuildSprintSnapshot aggregates one sprint's items the way the reference's
// _build_snapshot does.
func BuildSprintSnapshot(
	sprintID string, items []SprintItem, snapshotDate time.Time,
	doneStatuses map[string]bool, categories map[string]string,
) (SprintSnapshot, error) {
	categoryFor := func(item SprintItem) string {
		if category, ok := categories[item.Status]; ok && category != "" {
			return category
		}
		if doneStatuses[item.Status] {
			return "done"
		}
		if category, ok := builtInStatusCategories[item.Status]; ok {
			return category
		}
		return "todo"
	}
	facts := make([]SprintSnapshotFact, 0, len(items))
	totalPoints := 0.0
	completedPoints := 0.0
	remainingHours := 0.0
	completedItems := 0
	for _, item := range items {
		category := categoryFor(item)
		fact := SprintSnapshotFact{WorkItemID: item.WorkItemID, Category: category}
		if item.StoryPoints != nil {
			points := pythonFloat(*item.StoryPoints)
			fact.StoryPoints = &points
			totalPoints += *item.StoryPoints
			if category == "done" {
				completedPoints += *item.StoryPoints
			}
		}
		if category == "done" {
			completedItems++
		} else if item.RemainingEstimate != nil {
			remainingHours += *item.RemainingEstimate
		}
		facts = append(facts, fact)
	}
	encoded, err := json.Marshal(facts)
	if err != nil {
		return SprintSnapshot{}, err
	}
	return SprintSnapshot{
		SprintID:        sprintID,
		SnapshotDate:    snapshotDate,
		TotalItems:      len(items),
		CompletedItems:  completedItems,
		TotalPoints:     totalPoints,
		CompletedPoints: completedPoints,
		RemainingHours:  remainingHours,
		SnapshotItems:   encoded,
	}, nil
}

// upsertSprintSnapshot writes today's final snapshot, replacing any same-day
// row.
func (s *Store) upsertSprintSnapshot(
	ctx context.Context, tx pgx.Tx, sprint Sprint, items []SprintItem, snapshotDate time.Time,
	doneStatuses map[string]bool,
) (SprintSnapshot, error) {
	if _, err := tx.Exec(ctx, `DELETE FROM sprint_snapshots WHERE sprint_id = $1::uuid AND snapshot_date = $2::date`,
		sprint.ID, snapshotDate.Format("2006-01-02")); err != nil {
		return SprintSnapshot{}, err
	}
	categories := map[string]string{}
	for _, item := range items {
		if _, seen := categories[item.Status]; seen {
			continue
		}
		category, err := s.statusCategoryFor(ctx, tx, &sprint.ProjectID, item.Status)
		if err != nil {
			return SprintSnapshot{}, err
		}
		categories[item.Status] = category
	}
	snapshot, err := BuildSprintSnapshot(sprint.ID, items, snapshotDate, doneStatuses, categories)
	if err != nil {
		return SprintSnapshot{}, err
	}
	var snapshotID string
	err = tx.QueryRow(ctx, `INSERT INTO sprint_snapshots (id, sprint_id, snapshot_date, total_items,
		completed_items, total_points, completed_points, remaining_hours, snapshot_items, created_at, updated_at)
		VALUES (gen_random_uuid(), $1::uuid, $2::date, $3, $4, $5, $6, $7, $8::jsonb, now(), now())
		RETURNING id::text`, sprint.ID, snapshotDate.Format("2006-01-02"), snapshot.TotalItems,
		snapshot.CompletedItems, snapshot.TotalPoints, snapshot.CompletedPoints, snapshot.RemainingHours,
		string(snapshot.SnapshotItems)).Scan(&snapshotID)
	if err != nil {
		return SprintSnapshot{}, err
	}
	snapshot.ID = snapshotID
	return snapshot, nil
}

// SprintSnapshots loads a sprint's snapshots in report order.
func (s *Store) SprintSnapshots(ctx context.Context, sprintID string) ([]SprintSnapshot, error) {
	rows, err := s.pool.Query(ctx, sprintSnapshotSelect+
		` WHERE sprint_id = $1::uuid ORDER BY snapshot_date, id`, sprintID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	snapshots := []SprintSnapshot{}
	for rows.Next() {
		snapshot, err := scanSprintSnapshot(rows)
		if err != nil {
			return nil, err
		}
		snapshots = append(snapshots, snapshot)
	}
	return snapshots, rows.Err()
}

// RequireSprintProjectPermission resolves a sprint and checks a projects
// permission on it; the sprint reports guard with projects.view.
func (s *Store) RequireSprintProjectPermission(
	ctx context.Context, p authz.Principal, sprintID, action string,
) error {
	sprint, err := s.SprintByID(ctx, sprintID)
	if err != nil {
		return err
	}
	return authz.EnsureProjectPermission(ctx, s.pool, p, &sprint.ProjectID, authz.ResourceProjects, action)
}

// RequireProjectPermission checks a projects permission on a known project id.
func (s *Store) RequireProjectPermission(
	ctx context.Context, p authz.Principal, projectID, action string,
) error {
	return authz.EnsureProjectPermission(ctx, s.pool, p, &projectID, authz.ResourceProjects, action)
}

// SprintBrief is the sprint summary attached to work item responses.
type SprintBrief struct {
	ID     string `json:"id"`
	Name   string `json:"name"`
	Status string `json:"status"`
}

// SprintBriefs maps work item ids to their planning/active sprint.
func (s *Store) SprintBriefs(ctx context.Context, workItemIDs []string) (map[string]SprintBrief, error) {
	briefs := map[string]SprintBrief{}
	if len(workItemIDs) == 0 {
		return briefs, nil
	}
	rows, err := s.pool.Query(ctx, `SELECT si.work_item_id::text, sp.id::text, sp.name, sp.status
		FROM sprint_items si JOIN sprints sp ON sp.id = si.sprint_id
		WHERE si.work_item_id = ANY($1::uuid[]) AND sp.status IN ($2, $3)`,
		workItemIDs, SprintPlanning, SprintActive)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var workItemID string
		var brief SprintBrief
		if err := rows.Scan(&workItemID, &brief.ID, &brief.Name, &brief.Status); err != nil {
			return nil, err
		}
		briefs[workItemID] = brief
	}
	return briefs, rows.Err()
}
