package store

// F5 (§4.5): AI schedule suggestions: real generation (stub non-production
// only), a read endpoint and the atomic apply with a durable receipt.

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"sort"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

const (
	// ScheduleFeatureID is the projects.ai_settings feature this path gates on.
	ScheduleFeatureID = "project.plan"
	// SchedulePromptVersion marks the single built-in schedule prompt.
	SchedulePromptVersion = "go-min-schedule-1"
)

// ScheduleSuggestion is one ai_schedule_suggestions row.
type ScheduleSuggestion struct {
	ID         string
	ProjectID  string
	SprintID   *string
	Suggestion json.RawMessage
	Accepted   *bool
	CreatedAt  time.Time
}

const scheduleSuggestionSelect = `SELECT id::text, project_id::text, sprint_id::text,
	suggestion::text, accepted, created_at FROM ai_schedule_suggestions`

func scanScheduleSuggestion(row pgx.Row) (ScheduleSuggestion, error) {
	var suggestion ScheduleSuggestion
	var payload string
	err := row.Scan(&suggestion.ID, &suggestion.ProjectID, &suggestion.SprintID,
		&payload, &suggestion.Accepted, &suggestion.CreatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return ScheduleSuggestion{}, ErrNotFound
	}
	suggestion.Suggestion = json.RawMessage(payload)
	return suggestion, err
}

// EnsureSprintPermission checks one sprints cell on a project, so the api layer
// can refuse before it touches a suggestion row.
func (s *Store) EnsureSprintPermission(
	ctx context.Context, p authz.Principal, projectID, action string,
) error {
	return authz.EnsureProjectPermission(ctx, s.pool, p, &projectID, authz.ResourceSprints, action)
}

// ScheduleByID loads one suggestion without its sprint-ownership check.
func (s *Store) ScheduleByID(ctx context.Context, suggestionID string) (ScheduleSuggestion, error) {
	return scanScheduleSuggestion(s.pool.QueryRow(ctx,
		scheduleSuggestionSelect+` WHERE id = $1::uuid`, suggestionID))
}

// GenerateScheduleInput is one suggest-schedule call.
type GenerateScheduleInput struct {
	ProjectID           string
	SprintID            *string
	CapacityStoryPoints *float64
}

// GenerateScheduleSuggestion runs the fixed order of design §5.2 for the
// schedule surface and stores one reviewable suggestion row.
func (s *Store) GenerateScheduleSuggestion(
	ctx context.Context, p authz.Principal, input GenerateScheduleInput, generate GenerateFunc,
	providerName, model string,
) (ScheduleSuggestion, error) {
	// Reading candidates is a view action in the reference service.
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, &input.ProjectID,
		authz.ResourceWorkItems, authz.ActionView); err != nil {
		return ScheduleSuggestion{}, err
	}
	inputs, err := s.collectScheduleInputs(ctx, input.ProjectID, input.SprintID,
		input.CapacityStoryPoints)
	if err != nil {
		return ScheduleSuggestion{}, err
	}
	messages, err := schedulePromptMessages(inputs)
	if err != nil {
		return ScheduleSuggestion{}, err
	}
	reservation, err := s.ReserveAIBudget(ctx, input.ProjectID, ScheduleFeatureID,
		messages, defaultRefinementMaxTokens, model)
	if err != nil {
		return ScheduleSuggestion{}, err
	}
	reservationID := ""
	if reservation != nil {
		reservationID = reservation.ID
	}
	startedAt := time.Now()
	completion, err := generate(ctx, messages, defaultRefinementMaxTokens)
	if err != nil {
		_ = s.ReleaseAIBudget(ctx, reservationID)
		return ScheduleSuggestion{}, err
	}
	latency := int(time.Since(startedAt).Milliseconds())
	parsed, err := ai.ParseJSONObject(completion.Content)
	if err != nil {
		_ = s.ReleaseAIBudget(ctx, reservationID)
		return ScheduleSuggestion{}, err
	}
	// Unverifiable entries become needs_correction; the answer is never thrown
	// away because one entry names an unknown item.
	plan := normalizeScheduleSuggestion(parsed, inputs)
	payload, err := scheduleStoredPayload(plan, inputs, "llm", model)
	if err != nil {
		_ = s.ReleaseAIBudget(ctx, reservationID)
		return ScheduleSuggestion{}, err
	}
	usage := refinementUsage(completion, model, providerName)
	usage.ProjectID = input.ProjectID
	usage.UserID = &p.UserID
	usage.TaskType = "schedule"
	usage.FeatureID = ScheduleFeatureID
	usage.PromptVersion = SchedulePromptVersion
	usage.LatencyMS = &latency
	if input.SprintID != nil {
		usage.SubjectID = input.SprintID
	} else {
		subject := input.ProjectID
		usage.SubjectID = &subject
	}
	if reservationID != "" {
		usage.BudgetReservationID = &reservationID
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		_ = s.ReleaseAIBudget(ctx, reservationID)
		return ScheduleSuggestion{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	row, err := scanScheduleSuggestion(tx.QueryRow(ctx, `INSERT INTO ai_schedule_suggestions
		(id, project_id, sprint_id, suggested_by, suggestion, accepted, feedback,
		 created_at, updated_at)
		VALUES (gen_random_uuid(), $1::uuid, $2::uuid, $3::uuid, $4::json, NULL, NULL, now(), now())
		RETURNING id::text, project_id::text, sprint_id::text, suggestion::text, accepted, created_at`,
		input.ProjectID, input.SprintID, p.UserID, string(payload)))
	if err != nil {
		_ = s.ReleaseAIBudget(ctx, reservationID)
		return ScheduleSuggestion{}, err
	}
	usage.DraftID = nil
	if err := writeAIUsageTx(ctx, tx, usage); err != nil {
		_ = s.ReleaseAIBudget(ctx, reservationID)
		return ScheduleSuggestion{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		_ = s.ReleaseAIBudget(ctx, reservationID)
		return ScheduleSuggestion{}, err
	}
	if err := s.SettleAIBudget(ctx, reservationID, usage.TotalTokens, usage.CostUSD, false); err != nil {
		return row, err
	}
	return row, nil
}

// CreateStubScheduleSuggestion writes the frozen non-production stub through
// the same normalisation, so the stub and the real path share one shape.
func (s *Store) CreateStubScheduleSuggestion(
	ctx context.Context, p authz.Principal, input GenerateScheduleInput,
) (ScheduleSuggestion, error) {
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, &input.ProjectID,
		authz.ResourceWorkItems, authz.ActionView); err != nil {
		return ScheduleSuggestion{}, err
	}
	inputs, err := s.collectScheduleInputs(ctx, input.ProjectID, input.SprintID,
		input.CapacityStoryPoints)
	if err != nil {
		return ScheduleSuggestion{}, err
	}
	assignments := []any{}
	if len(inputs.Candidates) > 0 {
		assignments = append(assignments, map[string]any{
			"item_id": inputs.Candidates[0].ID, "assignee_id": nil, "reason": "stub",
		})
	}
	plan := normalizeScheduleSuggestion(map[string]any{
		"assignments":      assignments,
		"warnings":         []any{},
		"risks":            []any{},
		"needs_correction": []any{},
	}, inputs)
	payload, err := scheduleStoredPayload(plan, inputs, "stub", "stub")
	if err != nil {
		return ScheduleSuggestion{}, err
	}
	return scanScheduleSuggestion(s.pool.QueryRow(ctx, `INSERT INTO ai_schedule_suggestions
		(id, project_id, sprint_id, suggested_by, suggestion, accepted, feedback,
		 created_at, updated_at)
		VALUES (gen_random_uuid(), $1::uuid, $2::uuid, $3::uuid, $4::json, NULL, NULL, now(), now())
		RETURNING id::text, project_id::text, sprint_id::text, suggestion::text, accepted, created_at`,
		input.ProjectID, input.SprintID, p.UserID, string(payload)))
}

// scheduleInstructions is the single built-in schedule prompt (gap: the
// reference loads a versioned template file).
const scheduleInstructions = `你是迭代排期助手。根据候选事项、执行者容量与迭代容量，给出逐条可应用的人员分配建议。
只输出一个 JSON 对象，不要解释：{"assignments":[{"item_id":"<候选事项 id>","assignee_id":"<执行者 id 或 null>","reason":"<一句理由>"}],"warnings":[],"risks":[],"needs_correction":[]}
规则：item_id 只能取自 candidates；assignee_id 只能取自 executors，不确定时用 null，不要编造人员 id；blocked_by 中仍未完成的事项应先排或给出风险说明；总点数不要超过 capacity_story_points。`

// ScheduleAssignment is one reviewed entry the human kept selected.
type ScheduleAssignment struct {
	ItemID          string
	AssigneeID      *string
	ReplaceExisting bool
}

// ScheduleApplyInput is the atomic apply body of one suggestion.
type ScheduleApplyInput struct {
	SprintID    string
	OperationID string
	Assignments []ScheduleAssignment
}

// ScheduleApplyOutcome is the durable result of one apply.
type ScheduleApplyOutcome struct {
	Replayed  bool
	ReceiptID string
	Created   []map[string]any
	Updated   []map[string]any
}

func scheduleApplyHash(suggestionID string, input ScheduleApplyInput) string {
	sorted := append([]ScheduleAssignment(nil), input.Assignments...)
	sort.Slice(sorted, func(left, right int) bool {
		return sorted[left].ItemID < sorted[right].ItemID
	})
	// Python digests this with json.dumps(sort_keys=True) and its default
	// separators, so the canonical text is built by hand: compact separators
	// would never match the stored hash and a replay would be answered 409.
	entries := make([]string, 0, len(sorted))
	for _, assignment := range sorted {
		assignee := "null"
		if assignment.AssigneeID != nil {
			assignee = pythonJSONString(*assignment.AssigneeID)
		}
		entries = append(entries, "{"+
			pythonJSONString("assignee_id")+": "+assignee+", "+
			pythonJSONString("item_id")+": "+pythonJSONString(assignment.ItemID)+", "+
			pythonJSONString("replace_existing")+": "+pythonJSONBool(assignment.ReplaceExisting)+
			"}")
	}
	canonical := "{" +
		pythonJSONString("assignments") + ": [" + strings.Join(entries, ", ") + "], " +
		pythonJSONString("sprint_id") + ": " + pythonJSONString(input.SprintID) + ", " +
		pythonJSONString("suggestion_id") + ": " + pythonJSONString(suggestionID) +
		"}"
	return sha256Hex([]byte(canonical))
}

// pythonJSONBool spells booleans the way json.dumps does.
func pythonJSONBool(value bool) string {
	if value {
		return "true"
	}
	return "false"
}

// ApplyScheduleSuggestion applies the reviewed assignments atomically, writing
// the receipt into ai_schedule_adoptions.
//
// Everything runs in one transaction that is rolled back on any error. The
// suggestion row is locked (FOR UPDATE) first, which serializes concurrent
// applies of the same suggestion. The caller needs sprints:edit on the
// suggestion's project. Idempotency: a repeated operation_id with an identical
// request hash replays the stored receipt; a different hash returns 409. Every
// assignment is validated before any write (CAS on candidate_versions revisions,
// executor eligibility, duplicate and cross-sprint conflicts), so a failure
// leaves nothing applied.
func (s *Store) ApplyScheduleSuggestion(
	ctx context.Context, p authz.Principal, suggestionID string, input ScheduleApplyInput,
) (ScheduleApplyOutcome, error) {
	if len(input.Assignments) == 0 || len(input.Assignments) > 100 {
		return ScheduleApplyOutcome{}, aiRefusal(http.StatusUnprocessableEntity, "请至少选择一条建议进行应用")
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return ScheduleApplyOutcome{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	suggestion, err := scanScheduleSuggestion(tx.QueryRow(ctx,
		scheduleSuggestionSelect+` WHERE id = $1::uuid FOR UPDATE`, suggestionID))
	if err != nil {
		return ScheduleApplyOutcome{}, err
	}
	sprintStatus, err := schedApplyAuthorize(ctx, tx, p, suggestion, input)
	if err != nil {
		return ScheduleApplyOutcome{}, err
	}

	requestHash := scheduleApplyHash(suggestionID, input)
	replay, err := replayScheduleReceipt(ctx, tx, suggestionID, input.OperationID, requestHash)
	if err != nil {
		return ScheduleApplyOutcome{}, err
	}
	if replay != nil {
		return *replay, nil
	}

	versions, err := schedApplyCandidateVersions(suggestion)
	if err != nil {
		return ScheduleApplyOutcome{}, err
	}
	existing, err := schedApplyExistingItems(ctx, tx, input.SprintID)
	if err != nil {
		return ScheduleApplyOutcome{}, err
	}
	creates, updates, err := schedApplyPreflight(ctx, tx, suggestion, input, sprintStatus, versions, existing)
	if err != nil {
		return ScheduleApplyOutcome{}, err
	}
	created, updated, err := schedApplyWrite(ctx, tx, p, input, existing, creates, updates)
	if err != nil {
		return ScheduleApplyOutcome{}, err
	}
	receiptID, err := schedApplyRecord(ctx, tx, p, suggestionID, suggestion, input, requestHash, created, updated)
	if err != nil {
		return ScheduleApplyOutcome{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return ScheduleApplyOutcome{}, err
	}
	return ScheduleApplyOutcome{Replayed: false, ReceiptID: receiptID, Created: created, Updated: updated}, nil
}

// schedApplyAuthorize checks that the suggestion belongs to the target sprint,
// that the caller holds sprints:edit on the suggestion's project, and that the
// sprint exists in that project. It returns the sprint status.
func schedApplyAuthorize(
	ctx context.Context, tx pgx.Tx, p authz.Principal, suggestion ScheduleSuggestion, input ScheduleApplyInput,
) (string, error) {
	if suggestion.SprintID != nil && *suggestion.SprintID != input.SprintID {
		return "", aiRefusal(http.StatusNotFound, "建议不属于该迭代")
	}
	if err := authz.EnsureProjectPermission(ctx, tx, p, &suggestion.ProjectID,
		authz.ResourceSprints, authz.ActionEdit); err != nil {
		return "", err
	}
	var sprintStatus string
	var sprintProject string
	if err := tx.QueryRow(ctx, `SELECT project_id::text, status FROM sprints WHERE id = $1::uuid`,
		input.SprintID).Scan(&sprintProject, &sprintStatus); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return "", aiRefusal(http.StatusUnprocessableEntity, "迭代不存在或不属于该项目")
		}
		return "", err
	}
	if sprintProject != suggestion.ProjectID {
		return "", aiRefusal(http.StatusUnprocessableEntity, "迭代不存在或不属于该项目")
	}
	return sprintStatus, nil
}

// schedApplyCandidateVersions extracts the work item revisions the suggestion
// was generated against; they are the expected values for the revision CAS.
func schedApplyCandidateVersions(suggestion ScheduleSuggestion) (map[string]int, error) {
	versions := map[string]int{}
	var stored map[string]any
	if err := json.Unmarshal(suggestion.Suggestion, &stored); err != nil {
		return nil, err
	}
	if rawVersions, ok := stored["candidate_versions"].(map[string]any); ok {
		for itemID, raw := range rawVersions {
			if revision, isNumber := raw.(float64); isNumber {
				versions[itemID] = int(revision)
			}
		}
	}
	return versions, nil
}

// schedApplyExistingItems maps work item id to sprint item id for the items
// already in the sprint.
func schedApplyExistingItems(ctx context.Context, tx pgx.Tx, sprintID string) (map[string]string, error) {
	existing := map[string]string{}
	rows, err := tx.Query(ctx, `SELECT work_item_id::text, id::text FROM sprint_items WHERE sprint_id = $1::uuid`, sprintID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var itemID, sprintItemID string
		if err := rows.Scan(&itemID, &sprintItemID); err != nil {
			return nil, err
		}
		existing[itemID] = sprintItemID
	}
	return existing, rows.Err()
}

// schedApplyPreflight validates every assignment and splits them into creates
// and updates. Nothing is written. Each item must belong to the project and
// match its expected revision (409 on mismatch), the assignee must be an
// eligible executor, duplicates are rejected, items already in the sprint need
// ReplaceExisting, and new items may not sit in another planning or active
// sprint (409).
func schedApplyPreflight(
	ctx context.Context, tx pgx.Tx, suggestion ScheduleSuggestion, input ScheduleApplyInput,
	sprintStatus string, versions map[string]int, existing map[string]string,
) (creates, updates []ScheduleAssignment, err error) {
	creates = []ScheduleAssignment{}
	updates = []ScheduleAssignment{}
	seen := map[string]bool{}
	for _, assignment := range input.Assignments {
		if err := schedApplyCheckItem(ctx, tx, suggestion, assignment, versions); err != nil {
			return nil, nil, err
		}
		if seen[assignment.ItemID] {
			return nil, nil, aiRefusal(http.StatusUnprocessableEntity, "该事项已在迭代中")
		}
		seen[assignment.ItemID] = true
		if _, present := existing[assignment.ItemID]; present {
			if !assignment.ReplaceExisting {
				return nil, nil, aiRefusal(http.StatusUnprocessableEntity, "该事项已在迭代中")
			}
			updates = append(updates, assignment)
			continue
		}
		if sprintStatus == "planning" || sprintStatus == "active" {
			if err := schedApplyCheckOtherSprint(ctx, tx, assignment.ItemID, input.SprintID); err != nil {
				return nil, nil, err
			}
		}
		creates = append(creates, assignment)
	}
	return creates, updates, nil
}

// schedApplyCheckItem verifies one assignment's work item belongs to the
// suggestion's project, still has the revision the suggestion was based on,
// and that its assignee is an eligible executor.
func schedApplyCheckItem(
	ctx context.Context, tx pgx.Tx, suggestion ScheduleSuggestion, assignment ScheduleAssignment, versions map[string]int,
) error {
	var projectID string
	var revision int
	err := tx.QueryRow(ctx, `SELECT COALESCE(project_id::text, ''), revision FROM work_items
			WHERE id = $1::uuid`, assignment.ItemID).Scan(&projectID, &revision)
	if errors.Is(err, pgx.ErrNoRows) || (err == nil && projectID != suggestion.ProjectID) {
		return aiRefusal(http.StatusUnprocessableEntity, "事项不存在或不属于该项目")
	}
	if err != nil {
		return err
	}
	if expected, known := versions[assignment.ItemID]; known && expected != revision {
		return aiRefusal(http.StatusConflict,
			"事项已被其他人更新，建议基于旧版本，请重新生成或复核")
	}
	return ensureExecutorEligibleTx(ctx, tx, suggestion.ProjectID, assignment.AssigneeID)
}

// schedApplyCheckOtherSprint returns a 409 when the item already sits in a
// different planning or active sprint.
func schedApplyCheckOtherSprint(ctx context.Context, tx pgx.Tx, itemID, sprintID string) error {
	var conflict string
	err := tx.QueryRow(ctx, `SELECT si.id::text FROM sprint_items si
				JOIN sprints sp ON sp.id = si.sprint_id
				WHERE si.work_item_id = $1::uuid AND si.sprint_id <> $2::uuid
				  AND sp.status IN ('planning', 'active') LIMIT 1`,
		itemID, sprintID).Scan(&conflict)
	if err == nil {
		return aiRefusal(http.StatusConflict, "该事项已在进行中的迭代中")
	}
	if !errors.Is(err, pgx.ErrNoRows) {
		return err
	}
	return nil
}

// schedApplyWrite inserts the new sprint items and updates the assignee of the
// existing ones, writing an audit row for every real assignee change. It
// returns the created and updated receipt entries.
func schedApplyWrite(
	ctx context.Context, tx pgx.Tx, p authz.Principal, input ScheduleApplyInput,
	existing map[string]string, creates, updates []ScheduleAssignment,
) (created, updated []map[string]any, err error) {
	created = make([]map[string]any, 0, len(creates))
	for _, assignment := range creates {
		var sprintItemID string
		if err := tx.QueryRow(ctx, `INSERT INTO sprint_items
			(id, sprint_id, work_item_id, assignee_id, created_at, updated_at)
			VALUES (gen_random_uuid(), $1::uuid, $2::uuid, $3::uuid, now(), now())
			RETURNING id::text`, input.SprintID, assignment.ItemID, assignment.AssigneeID).Scan(&sprintItemID); err != nil {
			return nil, nil, err
		}
		created = append(created, map[string]any{
			"id": sprintItemID, "kind": "sprint_item", "item_id": assignment.ItemID,
		})
	}
	updated = make([]map[string]any, 0, len(updates))
	for _, assignment := range updates {
		sprintItemID := existing[assignment.ItemID]
		var previous *string
		if err := tx.QueryRow(ctx, `SELECT assignee_id::text FROM sprint_items WHERE id = $1::uuid`,
			sprintItemID).Scan(&previous); err != nil {
			return nil, nil, err
		}
		if _, err := tx.Exec(ctx, `UPDATE sprint_items SET assignee_id = $2::uuid, updated_at = now()
			WHERE id = $1::uuid`, sprintItemID, assignment.AssigneeID); err != nil {
			return nil, nil, err
		}
		if !sameOptionalString(previous, assignment.AssigneeID) {
			if err := writeAssigneeChangeAudit(ctx, tx, p, sprintItemID, previous, assignment.AssigneeID); err != nil {
				return nil, nil, err
			}
		}
		entry := map[string]any{
			"id": sprintItemID, "kind": "sprint_item", "item_id": assignment.ItemID,
		}
		if assignment.AssigneeID != nil {
			entry["assignee_id"] = *assignment.AssigneeID
		} else {
			entry["assignee_id"] = nil
		}
		updated = append(updated, entry)
	}
	return created, updated, nil
}

// schedApplyRecord stores the idempotency receipt (unique per suggestion and
// operation id), the accepted decision event and the accepted flag on the
// suggestion, and returns the receipt id.
func schedApplyRecord(
	ctx context.Context, tx pgx.Tx, p authz.Principal, suggestionID string, suggestion ScheduleSuggestion,
	input ScheduleApplyInput, requestHash string, created, updated []map[string]any,
) (string, error) {
	createdIDs := make([]string, 0, len(created))
	for _, entry := range created {
		createdIDs = append(createdIDs, fmt.Sprint(entry["id"]))
	}
	updatedIDs := make([]string, 0, len(updated))
	for _, entry := range updated {
		updatedIDs = append(updatedIDs, fmt.Sprint(entry["id"]))
	}
	encodedCreated, err := json.Marshal(createdIDs)
	if err != nil {
		return "", err
	}
	encodedUpdated, err := json.Marshal(updatedIDs)
	if err != nil {
		return "", err
	}
	var receiptID string
	if err := tx.QueryRow(ctx, `INSERT INTO ai_schedule_adoptions
		(id, suggestion_id, operation_id, request_hash, decided_by, created_ids,
		 updated_ids, quality_feedback, created_at, updated_at)
		VALUES (gen_random_uuid(), $1::uuid, $2, $3, $4::uuid, $5::json, $6::json, NULL, now(), now())
		RETURNING id::text`,
		suggestionID, input.OperationID, requestHash, p.UserID,
		string(encodedCreated), string(encodedUpdated)).Scan(&receiptID); err != nil {
		return "", err
	}
	note := fmt.Sprintf("applied %d created, %d updated", len(created), len(updated))
	if _, err := tx.Exec(ctx, `INSERT INTO ai_decision_events
		(id, subject_type, subject_id, project_id, decision, generation_batch_id,
		 task_type, prompt_version, generated_at, user_id, note, decided_at)
		VALUES (gen_random_uuid(), 'ai_schedule_suggestion', $1::uuid, $2::uuid, 'accepted',
		 $1::uuid, 'schedule', 'unknown', $3, $4::uuid, $5, now())
		`, suggestionID, suggestion.ProjectID, suggestion.CreatedAt, p.UserID, note); err != nil {
		return "", err
	}
	if _, err := tx.Exec(ctx, `UPDATE ai_schedule_suggestions
		SET accepted = true, updated_at = now() WHERE id = $1::uuid`, suggestionID); err != nil {
		return "", err
	}
	return receiptID, nil
}

func sameOptionalString(left, right *string) bool {
	if left == nil || right == nil {
		return left == nil && right == nil
	}
	return *left == *right
}

func replayScheduleReceipt(
	ctx context.Context, tx pgx.Tx, suggestionID, operationID, requestHash string,
) (*ScheduleApplyOutcome, error) {
	var receiptID, storedHash string
	var createdRaw, updatedRaw []byte
	err := tx.QueryRow(ctx, `SELECT id::text, request_hash, COALESCE(created_ids::text, '[]'),
		COALESCE(updated_ids::text, '[]') FROM ai_schedule_adoptions
		WHERE suggestion_id = $1::uuid AND operation_id = $2`,
		suggestionID, operationID).Scan(&receiptID, &storedHash, &createdRaw, &updatedRaw)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	if storedHash != requestHash {
		return nil, aiRefusal(http.StatusConflict, "操作 ID 已被其他请求使用，且请求内容不一致")
	}
	var createdIDs, updatedIDs []string
	if err := json.Unmarshal(createdRaw, &createdIDs); err != nil {
		return nil, err
	}
	if err := json.Unmarshal(updatedRaw, &updatedIDs); err != nil {
		return nil, err
	}
	created, err := scheduleItemEntries(ctx, tx, createdIDs, false)
	if err != nil {
		return nil, err
	}
	updated, err := scheduleItemEntries(ctx, tx, updatedIDs, true)
	if err != nil {
		return nil, err
	}
	outcome := &ScheduleApplyOutcome{Replayed: true, ReceiptID: receiptID, Created: created, Updated: updated}
	return outcome, nil
}

func scheduleItemEntries(
	ctx context.Context, tx pgx.Tx, ids []string, withAssignee bool,
) ([]map[string]any, error) {
	entries := make([]map[string]any, 0, len(ids))
	for _, id := range ids {
		var workItemID string
		var assignee *string
		err := tx.QueryRow(ctx, `SELECT work_item_id::text, assignee_id::text FROM sprint_items
			WHERE id = $1::uuid`, id).Scan(&workItemID, &assignee)
		if errors.Is(err, pgx.ErrNoRows) {
			entries = append(entries, map[string]any{"id": id, "kind": "sprint_item"})
			continue
		}
		if err != nil {
			return nil, err
		}
		entry := map[string]any{"id": id, "kind": "sprint_item", "item_id": workItemID}
		if withAssignee {
			if assignee != nil {
				entry["assignee_id"] = *assignee
			} else {
				entry["assignee_id"] = nil
			}
		}
		entries = append(entries, entry)
	}
	return entries, nil
}

// ensureExecutorEligibleTx ports the executor rule: active human owner/member
// or an active agent project member.
func ensureExecutorEligibleTx(
	ctx context.Context, tx pgx.Tx, projectID string, assigneeID *string,
) error {
	if assigneeID == nil {
		return nil
	}
	var isActive bool
	var kind string
	if err := tx.QueryRow(ctx, `SELECT is_active, user_kind FROM users WHERE id = $1::uuid`,
		*assigneeID).Scan(&isActive, &kind); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return aiRefusal(http.StatusUnprocessableEntity, "执行者不存在或已停用")
		}
		return err
	}
	if !isActive {
		return aiRefusal(http.StatusUnprocessableEntity, "执行者不存在或已停用")
	}
	var isMember bool
	if err := tx.QueryRow(ctx, `SELECT EXISTS (SELECT 1 FROM project_members
		WHERE project_id = $1::uuid AND user_id = $2::uuid)`, projectID, *assigneeID).Scan(&isMember); err != nil {
		return err
	}
	if kind == "agent" {
		if !isMember {
			return aiRefusal(http.StatusUnprocessableEntity, "Agent 指派对象必须是项目成员")
		}
		return nil
	}
	if isMember {
		return nil
	}
	var isOwner bool
	if err := tx.QueryRow(ctx, `SELECT EXISTS (SELECT 1 FROM projects
		WHERE id = $1::uuid AND owner_id = $2::uuid)`, projectID, *assigneeID).Scan(&isOwner); err != nil {
		return err
	}
	if !isOwner {
		return aiRefusal(http.StatusUnprocessableEntity, "执行者必须是该项目成员")
	}
	return nil
}

func writeAssigneeChangeAudit(
	ctx context.Context, tx pgx.Tx, p authz.Principal, sprintItemID string,
	previous, next *string,
) error {
	changes, err := json.Marshal(map[string]any{
		"from": optionalStringValue(previous),
		"to":   optionalStringValue(next),
	})
	if err != nil {
		return err
	}
	_, err = tx.Exec(ctx, `INSERT INTO audit_logs
		(id, user_id, action, entity_type, entity_id, changes, created_at, actor_type)
		VALUES (gen_random_uuid(), $1::uuid, 'sprint_item.assignee_change', 'sprint_item',
		 $2, $3, now(), 'human')`, p.UserID, sprintItemID, string(changes))
	return err
}

func optionalStringValue(value *string) any {
	if value == nil {
		return nil
	}
	return *value
}

func sha256Hex(payload []byte) string {
	sum := sha256.Sum256(payload)
	return hex.EncodeToString(sum[:])
}
