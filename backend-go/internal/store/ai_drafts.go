package store

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"reflect"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// Draft kinds and generation markers the Go draft path writes.
const (
	AIDraftKindRequirementRefinement = "requirement_refinement"
	// RefinementFeatureID is the projects.ai_settings feature this path gates on.
	RefinementFeatureID = "requirement.refine"
	// RefinementPromptVersion marks the single built-in prompt this port uses
	// instead of Python's prompt template体系 (design §5.2 note 1).
	RefinementPromptVersion = "go-min-1"
	// RefinementGenerationMode names the real call path; the stub path never
	// reaches this code.
	RefinementGenerationMode = "llm"
	// defaultRefinementMaxTokens matches the provider client default, so the
	// reservation ceiling and the request ask for the same output budget.
	defaultRefinementMaxTokens = 4096
)

// ErrAIItemWithoutProject mirrors the Python 422 for projectless items.
var ErrAIItemWithoutProject = errors.New("AI 需求草稿需要项目内事项")

// RefinementDraft is one ai_drafts row as the API layer returns it.
type RefinementDraft struct {
	ID                   string
	ProjectID            string
	Kind                 string
	CreatedBy            string
	PayloadSchemaVersion int
	Payload              json.RawMessage
	Revision             int
	SourceRef            *string
	SourceRevision       *int
	SourceHash           *string
	GenerationMode       *string
	GenerationModel      *string
	PromptVersion        string
	Status               string
	DecisionNote         *string
	CreatedAt            time.Time
	UpdatedAt            time.Time
}

const aiDraftSelect = `SELECT id::text, project_id::text, kind, created_by::text,
	payload_schema_version, payload::text, revision, source_ref, source_revision,
	source_hash, generation_mode, generation_model, prompt_version, status,
	decision_note, created_at, updated_at FROM ai_drafts`

func scanAIDraftRow(row pgx.Row) (RefinementDraft, error) {
	var draft RefinementDraft
	var payload string
	err := row.Scan(&draft.ID, &draft.ProjectID, &draft.Kind, &draft.CreatedBy,
		&draft.PayloadSchemaVersion, &payload, &draft.Revision, &draft.SourceRef,
		&draft.SourceRevision, &draft.SourceHash, &draft.GenerationMode,
		&draft.GenerationModel, &draft.PromptVersion, &draft.Status,
		&draft.DecisionNote, &draft.CreatedAt, &draft.UpdatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return RefinementDraft{}, ErrNotFound
	}
	draft.Payload = json.RawMessage(payload)
	return draft, err
}

// GenerateRequest is one "generate a refinement draft" call.
type GenerateRequest struct {
	WorkItemID string
	MaxTokens  int
}

// GenerateFunc performs the provider call. The store owns the budget
// reservation, persistence and settlement around it, so a failure here leaves
// no draft row and no reserved budget behind.
type GenerateFunc func(ctx context.Context, messages []ai.Message, maxTokens int) (ai.Completion, error)

// GenerateRefinementDraft runs the fixed order of design §5.2: work item
// visibility, feature gate and row-locked budget reservation, the provider
// call, payload validation, then the draft row and usage record.
func (s *Store) GenerateRefinementDraft(
	ctx context.Context,
	p authz.Principal,
	input GenerateRequest,
	generate GenerateFunc,
	providerName, model string,
) (RefinementDraft, error) {
	item, err := s.WorkItemByID(ctx, input.WorkItemID)
	if err != nil {
		return RefinementDraft{}, err
	}
	if err := EnsureWorkItemAccess(ctx, s.pool, p.UserID, p.IsAdmin, item, authz.ActionView); err != nil {
		return RefinementDraft{}, err
	}
	if item.ProjectID == nil {
		return RefinementDraft{}, ErrAIItemWithoutProject
	}
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, item.ProjectID,
		authz.ResourceWorkItems, authz.ActionCreate); err != nil {
		return RefinementDraft{}, err
	}
	if err := s.ensureOrgProject(ctx, p, *item.ProjectID); err != nil {
		return RefinementDraft{}, err
	}
	snapshot, err := refinementSnapshot(item)
	if err != nil {
		return RefinementDraft{}, err
	}
	sourceHash, err := snapshotHash(snapshot)
	if err != nil {
		return RefinementDraft{}, err
	}
	messages := refinementMessages(snapshot)
	maxTokens := input.MaxTokens
	if maxTokens <= 0 {
		maxTokens = defaultRefinementMaxTokens
	}

	reservation, err := s.ReserveAIBudget(ctx, *item.ProjectID, RefinementFeatureID,
		messages, maxTokens, model)
	if err != nil {
		return RefinementDraft{}, err
	}
	reservationID := ""
	if reservation != nil {
		reservationID = reservation.ID
	}

	startedAt := time.Now()
	completion, err := generate(ctx, messages, maxTokens)
	if err != nil {
		if releaseErr := s.ReleaseAIBudget(ctx, reservationID); releaseErr != nil {
			return RefinementDraft{}, errors.Join(err, releaseErr)
		}
		return RefinementDraft{}, err
	}
	latency := int(time.Since(startedAt).Milliseconds())

	parsed, err := ai.ParseJSONObject(completion.Content)
	if err == nil {
		err = ai.ValidateRefinementSuggestions(parsed)
	}
	if err != nil {
		if releaseErr := s.ReleaseAIBudget(ctx, reservationID); releaseErr != nil {
			return RefinementDraft{}, errors.Join(err, releaseErr)
		}
		return RefinementDraft{}, err
	}
	payload, err := refinementPayload(parsed, snapshot)
	if err != nil {
		if releaseErr := s.ReleaseAIBudget(ctx, reservationID); releaseErr != nil {
			return RefinementDraft{}, errors.Join(err, releaseErr)
		}
		return RefinementDraft{}, err
	}

	usage := refinementUsage(completion, model, providerName)
	var draft RefinementDraft
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		_ = s.ReleaseAIBudget(ctx, reservationID)
		return RefinementDraft{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	sourceRef := "work_item:" + item.ID
	revision := item.Revision
	draft, err = scanAIDraftRow(tx.QueryRow(ctx, `INSERT INTO ai_drafts
		(id, project_id, kind, created_by, payload_schema_version, payload, revision,
		 source_ref, source_revision, source_hash, generation_mode, generation_model,
		 prompt_version, status, created_at, updated_at)
		VALUES (gen_random_uuid(), $1::uuid, $2, $3::uuid, 1, $4::json, 1, $5, $6, $7,
		 $8, $9, $10, 'pending', now(), now())
		RETURNING id::text, project_id::text, kind, created_by::text,
		 payload_schema_version, payload::text, revision, source_ref, source_revision,
		 source_hash, generation_mode, generation_model, prompt_version, status,
		 decision_note, created_at, updated_at`,
		*item.ProjectID, AIDraftKindRequirementRefinement, p.UserID, string(payload),
		sourceRef, revision, sourceHash, RefinementGenerationMode, model,
		RefinementPromptVersion))
	if err != nil {
		_ = s.ReleaseAIBudget(ctx, reservationID)
		return RefinementDraft{}, err
	}
	usage.ProjectID = *item.ProjectID
	usage.UserID = &p.UserID
	usage.SubjectID = &item.ID
	usage.WorkItemID = &item.ID
	usage.DraftID = &draft.ID
	usage.Provider = providerName
	usage.Model = model
	usage.PromptVersion = RefinementPromptVersion
	usage.TaskType = AIDraftKindRequirementRefinement
	usage.FeatureID = RefinementFeatureID
	usage.LatencyMS = &latency
	if reservationID != "" {
		usage.BudgetReservationID = &reservationID
	}
	if err := writeAIUsageTx(ctx, tx, usage); err != nil {
		_ = s.ReleaseAIBudget(ctx, reservationID)
		return RefinementDraft{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		_ = s.ReleaseAIBudget(ctx, reservationID)
		return RefinementDraft{}, err
	}
	if err := s.SettleAIBudget(ctx, reservationID, usage.TotalTokens, usage.CostUSD, false); err != nil {
		// The draft and its usage row are already durable; a stuck reservation
		// expires on its own after ten minutes.
		return draft, err
	}
	return draft, nil
}

// refinementSnapshot mirrors ai_requirement_drafts.py::_snapshot.
func refinementSnapshot(item WorkItem) (map[string]any, error) {
	clarifications := any([]any{})
	if len(item.Clarifications) > 0 {
		var decoded any
		if err := json.Unmarshal(item.Clarifications, &decoded); err != nil {
			return nil, err
		}
		if decoded != nil {
			clarifications = decoded
		}
	}
	return map[string]any{
		"id":                      item.ID,
		"revision":                item.Revision,
		"title":                   item.Title,
		"description":             item.Description,
		"type":                    item.Type,
		"priority":                item.Priority,
		"acceptance_criteria":     item.AcceptanceCriteria,
		"risk":                    item.Risk,
		"execution_constraints":   item.ExecutionConstraints,
		"clarification_questions": clarifications,
	}, nil
}

// snapshotHash mirrors _hash_snapshot: canonical JSON with sorted keys and no
// separators whitespace, hashed with SHA-256.
func snapshotHash(snapshot map[string]any) (string, error) {
	buffer := &bytes.Buffer{}
	encoder := json.NewEncoder(buffer)
	encoder.SetEscapeHTML(false)
	if err := encoder.Encode(snapshot); err != nil {
		return "", err
	}
	sum := sha256.Sum256(bytes.TrimRight(buffer.Bytes(), "\n"))
	return hex.EncodeToString(sum[:]), nil
}

// refinementInstructions is the single built-in prompt this port ships
// (design §5.2 note 1: no prompts.yaml, no prompt_versions registry).
const refinementInstructions = `你是需求分析助手。根据用户给出的「事项快照」JSON，给出可逐字段采纳的需求完善建议。
只输出一个合法 JSON 对象，不要输出任何解释文字或顶层多余字段。严格按以下嵌套格式：
{
  "suggestions": {
    "title": {"value": "字符串或 null", "certainty": "fact|assumption|question", "reason": "不超过 2000 字的理由"},
    "description": {"value": "字符串或 null", "certainty": "fact|assumption|question", "reason": "理由"},
    "acceptance_criteria": {"value": "字符串或 null", "certainty": "fact|assumption|question", "reason": "理由"},
    "risk": {"value": "字符串或 null", "certainty": "fact|assumption|question", "reason": "理由"},
    "execution_constraints": {"value": "字符串或 null", "certainty": "fact|assumption|question", "reason": "理由"},
    "clarification_questions": {"value": ["需要人确认的问题"], "certainty": "question", "reason": "理由"}
  }
}
规则：
1. suggestions 下只能出现上述 6 个字段名（可省略无需修改的字段），绝不能把 reason 或 certainty 放到 suggestions 顶层。
2. 每个字段对应的值都必须是包含 value、certainty、reason 三个键的对象；certainty 只能是 "fact"、"assumption" 或 "question"。
3. 除 clarification_questions 的 value 为字符串数组外，其余字段的 value 只能是字符串或 null。
4. 仅当原文支持时才用 fact；推断用 assumption；需要人确认时用 question。不要编造快照里没有的事实。`

// refinementMessages builds the two-message prompt for one snapshot.
func refinementMessages(snapshot map[string]any) []ai.Message {
	encoded, err := json.Marshal(snapshot)
	if err != nil {
		encoded = []byte("{}")
	}
	return []ai.Message{
		{Role: "system", Content: refinementInstructions},
		{Role: "user", Content: string(encoded)},
	}
}

// refinementPayload assembles the stored draft payload, keeping the source
// snapshot so a reviewer can diff current against suggested values.
func refinementPayload(parsed map[string]any, snapshot map[string]any) ([]byte, error) {
	questions := any([]any{})
	if raw, present := parsed["clarification_questions"]; present && raw != nil {
		questions = raw
	}
	return json.Marshal(map[string]any{
		"suggestions":             parsed["suggestions"],
		"clarification_questions": questions,
		"original_values":         snapshot,
	})
}

// refinementUsage turns one completion into the minimal usage row. Cost stays
// unknown for an unpriced model, exactly like Python.
func refinementUsage(completion ai.Completion, model, providerName string) AIUsageInput {
	usage := AIUsageInput{Provider: providerName, OutcomeStatus: "success"}
	if completion.Usage.PromptTokens != nil {
		usage.PromptTokens = completion.Usage.PromptTokens
	}
	if completion.Usage.CompletionTokens != nil {
		usage.CompletionTokens = completion.Usage.CompletionTokens
	}
	if completion.Usage.TotalTokens != nil {
		usage.TotalTokens = completion.Usage.TotalTokens
	}
	if completion.Usage.RequestID != "" {
		requestID := completion.Usage.RequestID
		usage.ProviderRequestID = &requestID
	}
	promptTokens, completionTokens := 0, 0
	if usage.PromptTokens != nil {
		promptTokens = *usage.PromptTokens
	}
	if usage.CompletionTokens != nil {
		completionTokens = *usage.CompletionTokens
	}
	if usage.PromptTokens != nil && usage.CompletionTokens != nil {
		if cost, priced := ai.EstimateCostUSD(model, promptTokens, completionTokens); priced {
			usage.CostUSD = &cost
		}
	}
	if usage.TotalTokens != nil {
		usage.MeasurementStatus = "measured"
	} else {
		usage.MeasurementStatus = "unreported"
	}
	return usage
}

// writeAIUsageTx appends the usage row inside the caller's transaction, so a
// draft row and its usage row commit or roll back together.
func writeAIUsageTx(ctx context.Context, tx pgx.Tx, input AIUsageInput) error {
	_, err := tx.Exec(ctx, `INSERT INTO ai_usage_records
		(id, call_id, project_id, user_id, task_type, feature_id, budget_reservation_id,
		 subject_id, work_item_id, draft_id, provider, model, prompt_version,
		 prompt_tokens, completion_tokens, total_tokens, latency_ms, pricing_version,
		 cost_usd, measurement_status, allocation_status, outcome_status,
		 provider_request_id, created_at, updated_at)
		VALUES (gen_random_uuid(), $1, $2::uuid, $3::uuid, $4, $5, $6::uuid, $7, $8::uuid,
		 $9::uuid, $10, $11, $12, $13, $14, $15, $16, '2026-q1', $17, $18, 'allocated',
		 $19, $20, now(), now())`,
		newCallID(), input.ProjectID, input.UserID, input.TaskType, input.FeatureID,
		input.BudgetReservationID, input.SubjectID, input.WorkItemID, input.DraftID,
		input.Provider, input.Model, input.PromptVersion, input.PromptTokens,
		input.CompletionTokens, input.TotalTokens, input.LatencyMS, input.CostUSD,
		input.MeasurementStatus, input.OutcomeStatus, input.ProviderRequestID)
	return err
}

// AIDraftByID loads one draft for the review and decision endpoints.
func (s *Store) AIDraftByID(ctx context.Context, draftID string) (RefinementDraft, error) {
	return scanAIDraftRow(s.pool.QueryRow(ctx, aiDraftSelect+` WHERE id = $1::uuid`, draftID))
}

// AIStatusError is one store refusal carrying the HTTP status the reference
// service answers with, so the api layer never re-derives a rule the store
// already enforced.
type AIStatusError struct {
	Status int
	Detail string
}

// Error returns the rejection detail for callers.
func (e *AIStatusError) Error() string { return e.Detail }

func aiRefusal(status int, detail string) error {
	return &AIStatusError{Status: status, Detail: detail}
}

// ReviewRefinementInput is one reviewed payload the human saved.
type ReviewRefinementInput struct {
	ExpectedRevision       int
	Suggestions            map[string]any
	ClarificationQuestions []any
}

// DecisionInput decides one draft under the shared protocol.
type DecisionInput struct {
	Decision         string
	ExpectedRevision int
	OperationID      string
	Note             *string
	SelectedFields   []string
}

// DecisionOutcome is the durable result of one decision.
type DecisionOutcome struct {
	Replayed   bool
	ReceiptID  string
	Created    []map[string]any
	WorkItemID string
}

// ReviewRefinementDraft saves a reviewed payload under a compare-and-set on
// the draft revision (put-refinement semantics of the reference service).
func (s *Store) ReviewRefinementDraft(
	ctx context.Context, p authz.Principal, draftID string, input ReviewRefinementInput,
) (RefinementDraft, error) {
	draft, err := s.AIDraftByID(ctx, draftID)
	if err != nil {
		return RefinementDraft{}, err
	}
	if draft.Kind != AIDraftKindRequirementRefinement {
		return RefinementDraft{}, ErrNotFound
	}
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, &draft.ProjectID,
		authz.ResourceWorkItems, authz.ActionEdit); err != nil {
		return RefinementDraft{}, err
	}
	if err := s.ensureOrgProject(ctx, p, draft.ProjectID); err != nil {
		return RefinementDraft{}, err
	}
	if draft.Status != "pending" {
		return RefinementDraft{}, aiRefusal(http.StatusConflict, "草稿已决策，不能继续编辑")
	}
	if err := ai.ValidateRefinementReview(input.Suggestions); err != nil {
		return RefinementDraft{}, aiRefusal(http.StatusUnprocessableEntity, "草稿包含不支持的字段")
	}
	current, err := draftPayloadMap(draft)
	if err != nil {
		return RefinementDraft{}, err
	}
	questions := input.ClarificationQuestions
	if questions == nil {
		questions = []any{}
	}
	priorSuggestions, _ := current["suggestions"].(map[string]any)
	for field, raw := range input.Suggestions {
		reviewed := raw.(map[string]any)
		delete(reviewed, "provenance")
		prior, _ := priorSuggestions[field].(map[string]any)
		if provenance, ok := prior["provenance"].(map[string]any); ok {
			if !reflect.DeepEqual(prior["value"], reviewed["value"]) {
				provenance["review_status"] = "human_edited"
				for _, rawCriterion := range extraDraftRows(provenance["criteria"]) {
					if criterion, ok := rawCriterion.(map[string]any); ok {
						criterion["review_status"] = "human_edited"
					}
				}
			}
			reviewed["provenance"] = provenance
		}
	}
	current["suggestions"] = input.Suggestions
	current["clarification_questions"] = questions
	encoded, err := json.Marshal(current)
	if err != nil {
		return RefinementDraft{}, err
	}
	reviewed, err := scanAIDraftRow(s.pool.QueryRow(ctx, `UPDATE ai_drafts
		SET payload = $2::json, revision = revision + 1, updated_at = now()
		WHERE id = $1::uuid AND kind = $3 AND status = 'pending' AND revision = $4
		RETURNING id::text, project_id::text, kind, created_by::text, payload_schema_version,
		 payload::text, revision, source_ref, source_revision, source_hash, generation_mode,
		 generation_model, prompt_version, status, decision_note, created_at, updated_at`,
		draftID, string(encoded), AIDraftKindRequirementRefinement, input.ExpectedRevision))
	if errors.Is(err, ErrNotFound) {
		return RefinementDraft{}, aiRefusal(http.StatusConflict, "草稿版本已更新，请刷新后重试")
	}
	return reviewed, err
}

func draftPayloadMap(draft RefinementDraft) (map[string]any, error) {
	payload := map[string]any{}
	if len(draft.Payload) == 0 {
		return payload, nil
	}
	if err := json.Unmarshal(draft.Payload, &payload); err != nil {
		return nil, err
	}
	return payload, nil
}

// decisionHash mirrors the reference request digest: sorted selected fields and
// an empty note instead of null.
func decisionHash(draftID string, input DecisionInput) string {
	selected := append([]string(nil), input.SelectedFields...)
	sort.Strings(selected)
	note := ""
	if input.Note != nil {
		note = *input.Note
	}
	// Python digests this with json.dumps(sort_keys=True) and its default
	// separators (comma-space and colon-space). json.Marshal uses compact
	// separators, so a legitimate replay would never match the stored hash
	// and would be rejected as a different request. Build the canonical text
	// from sorted keys and the same separators instead.
	quoted := make([]string, 0, len(selected))
	for _, field := range selected {
		quoted = append(quoted, pythonJSONString(field))
	}
	parts := []string{
		pythonJSONString("decision") + ": " + pythonJSONString(input.Decision),
		pythonJSONString("draft_id") + ": " + pythonJSONString(draftID),
		pythonJSONString("expected_revision") + ": " + strconv.Itoa(input.ExpectedRevision),
		pythonJSONString("note") + ": " + pythonJSONString(note),
		pythonJSONString("selected_fields") + ": [" + strings.Join(quoted, ", ") + "]",
	}
	canonical := "{" + strings.Join(parts, ", ") + "}"
	sum := sha256.Sum256([]byte(canonical))
	return hex.EncodeToString(sum[:])
}

// pythonJSONString encodes one string the way json.dumps does with
// ensure_ascii=False: no HTML escaping, non-ASCII kept as literal UTF-8, and
// control characters written as \u00XX. strconv.Quote would emit \x07 style
// escapes that can never match the digest Python stores.
func pythonJSONString(value string) string {
	var encoded strings.Builder
	encoded.WriteByte('"')
	for _, r := range value {
		switch r {
		case '"':
			encoded.WriteString("\\\"")
		case '\\':
			encoded.WriteString("\\\\")
		case '\b':
			encoded.WriteString("\\b")
		case '\f':
			encoded.WriteString("\\f")
		case '\n':
			encoded.WriteString("\\n")
		case '\r':
			encoded.WriteString("\\r")
		case '\t':
			encoded.WriteString("\\t")
		default:
			if r < 0x20 {
				encoded.WriteString(fmt.Sprintf("\\u%04x", r))
				continue
			}
			encoded.WriteRune(r)
		}
	}
	encoded.WriteByte('"')
	return encoded.String()
}

// DecideRefinementDraft decides one pending draft: a compare-and-set on the
// draft, the writer that applies only the selected fields, then the receipt,
// the ledger entry and the audit row in the same transaction.
func (s *Store) DecideRefinementDraft(
	ctx context.Context, p authz.Principal, draftID string, input DecisionInput,
) (DecisionOutcome, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return DecisionOutcome{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()

	draft, err := scanAIDraftRow(tx.QueryRow(ctx, aiDraftSelect+` WHERE id = $1::uuid FOR UPDATE`, draftID))
	if err != nil {
		return DecisionOutcome{}, err
	}
	if draft.Kind != AIDraftKindRequirementRefinement {
		return DecisionOutcome{}, ErrNotFound
	}
	if err := authz.EnsureProjectPermission(ctx, tx, p, &draft.ProjectID,
		authz.ResourceWorkItems, authz.ActionEdit); err != nil {
		return DecisionOutcome{}, err
	}
	if err := s.ensureOrgProjectQ(ctx, tx, p, draft.ProjectID); err != nil {
		return DecisionOutcome{}, err
	}

	requestHash := decisionHash(draftID, input)
	if input.OperationID != "" {
		replay, replayErr := replayDraftReceipt(ctx, tx, draftID, input.OperationID, requestHash)
		if replayErr != nil {
			return DecisionOutcome{}, replayErr
		}
		if replay != nil {
			// A replay keeps the same work item the accepted call reported.
			if draft.SourceRef != nil {
				if _, rawID, found := strings.Cut(*draft.SourceRef, ":"); found {
					replay.WorkItemID = rawID
				}
			}
			return *replay, nil
		}
	}
	if draft.Status != "pending" {
		return DecisionOutcome{}, aiRefusal(http.StatusConflict, "草稿已被处理，不能重复决策")
	}

	nextStatus := "rejected"
	if input.Decision == "accept" {
		nextStatus = "accepted"
	}
	var claimed int
	if err := tx.QueryRow(ctx, `UPDATE ai_drafts
		SET status = $2, decision_note = $3, revision = revision + 1, updated_at = now()
		WHERE id = $1::uuid AND status = 'pending' AND revision = $4
		RETURNING revision`, draftID, nextStatus, input.Note, input.ExpectedRevision).Scan(&claimed); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return DecisionOutcome{}, aiRefusal(http.StatusConflict, "草稿已被处理，不能重复决策")
		}
		return DecisionOutcome{}, err
	}

	created := []map[string]any{}
	if input.Decision == "accept" {
		created, err = s.applyRefinementSelection(ctx, tx, p, draft, input.SelectedFields)
		if err != nil {
			return DecisionOutcome{}, err
		}
	}

	createdIDs := make([]string, 0, len(created))
	for _, entry := range created {
		createdIDs = append(createdIDs, fmt.Sprint(entry["id"]))
	}
	encodedIDs, err := json.Marshal(createdIDs)
	if err != nil {
		return DecisionOutcome{}, err
	}
	var receiptID string
	if err := tx.QueryRow(ctx, `INSERT INTO ai_draft_adoptions
		(id, draft_id, operation_id, request_hash, decision, decided_by, created_case_ids,
		 feedback, quality_feedback, created_at, updated_at)
		VALUES (gen_random_uuid(), $1::uuid, $2, $3, $4, $5::uuid, $6::json, $7, NULL, now(), now())
		RETURNING id::text`,
		draftID, nullableString(input.OperationID), requestHash, input.Decision == "accept",
		p.UserID, string(encodedIDs), input.Note).Scan(&receiptID); err != nil {
		return DecisionOutcome{}, err
	}

	if err := writeDraftDecisionLedger(ctx, tx, draft, input); err != nil {
		return DecisionOutcome{}, err
	}
	if err := writeDraftDecisionAudit(ctx, tx, p, draft, input); err != nil {
		return DecisionOutcome{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return DecisionOutcome{}, err
	}
	workItemID := ""
	if draft.SourceRef != nil {
		if _, rawID, found := strings.Cut(*draft.SourceRef, ":"); found {
			workItemID = rawID
		}
	}
	return DecisionOutcome{Replayed: false, ReceiptID: receiptID, Created: created, WorkItemID: workItemID}, nil
}

func nullableString(value string) *string {
	if value == "" {
		return nil
	}
	return &value
}

func replayDraftReceipt(
	ctx context.Context, tx pgx.Tx, draftID, operationID, requestHash string,
) (*DecisionOutcome, error) {
	var receiptID, storedHash string
	var createdIDs []byte
	err := tx.QueryRow(ctx, `SELECT id::text, COALESCE(request_hash, ''), COALESCE(created_case_ids::text, '[]')
		FROM ai_draft_adoptions WHERE draft_id = $1::uuid AND operation_id = $2`,
		draftID, operationID).Scan(&receiptID, &storedHash, &createdIDs)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	if storedHash != requestHash {
		return nil, aiRefusal(http.StatusConflict, "操作 ID 已被其他请求使用，且请求内容不一致")
	}
	var ids []string
	if err := json.Unmarshal(createdIDs, &ids); err != nil {
		return nil, err
	}
	created := make([]map[string]any, 0, len(ids))
	for _, id := range ids {
		created = append(created, map[string]any{"id": id, "kind": "work_item"})
	}
	outcome := &DecisionOutcome{Replayed: true, ReceiptID: receiptID, Created: created}
	return outcome, nil
}

// applyRefinementSelection writes only the reviewed fields the human selected.
func (s *Store) applyRefinementSelection(
	ctx context.Context, tx pgx.Tx, p authz.Principal, draft RefinementDraft, selected []string,
) ([]map[string]any, error) {
	if draft.SourceRef == nil {
		return nil, aiRefusal(http.StatusConflict, "草稿来源事项无效")
	}
	prefix, rawItemID, found := strings.Cut(*draft.SourceRef, ":")
	if !found || prefix != "work_item" {
		return nil, aiRefusal(http.StatusConflict, "草稿来源事项无效")
	}
	// Lock the item row first: the projection query joins other tables, and
	// PostgreSQL refuses FOR UPDATE on the nullable side of an outer join.
	var lockedID string
	if err := tx.QueryRow(ctx, `SELECT id::text FROM work_items WHERE id = $1::uuid FOR UPDATE`,
		rawItemID).Scan(&lockedID); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, aiRefusal(http.StatusConflict, "草稿来源事项无效")
		}
		return nil, err
	}
	item, err := scanWorkItemRow(tx.QueryRow(ctx, workItemSelect+` WHERE w.id = $1::uuid`, rawItemID))
	if err != nil {
		return nil, err
	}
	if item.ProjectID == nil || *item.ProjectID != draft.ProjectID {
		return nil, aiRefusal(http.StatusConflict, "事项已更新，当前草稿已失效")
	}
	if draft.SourceRevision == nil || item.Revision != *draft.SourceRevision {
		return nil, aiRefusal(http.StatusConflict, "事项已更新，当前草稿已失效")
	}
	freshSnapshot, err := refinementSnapshot(item)
	if err != nil {
		return nil, err
	}
	freshHash, err := snapshotHash(freshSnapshot)
	if err != nil {
		return nil, err
	}
	if draft.SourceHash == nil || freshHash != *draft.SourceHash {
		return nil, aiRefusal(http.StatusConflict, "事项内容已更新，当前草稿已失效")
	}

	payload, err := draftPayloadMap(draft)
	if err != nil {
		return nil, err
	}
	suggestions, _ := payload["suggestions"].(map[string]any)
	fields, err := selectedRefinementFields(suggestions, selected)
	if err != nil {
		return nil, err
	}
	if err := writeSelectedWorkItemFields(ctx, tx, item.ID, fields); err != nil {
		return nil, err
	}
	return []map[string]any{{"id": item.ID, "kind": "work_item"}}, nil
}

// selectedRefinementFields validates the selection and returns the values.
func selectedRefinementFields(
	suggestions map[string]any, selected []string,
) (map[string]any, error) {
	if len(selected) == 0 {
		return nil, aiRefusal(http.StatusUnprocessableEntity, "请选择至少一个不同的建议字段")
	}
	seen := map[string]bool{}
	for _, field := range selected {
		if seen[field] {
			return nil, aiRefusal(http.StatusUnprocessableEntity, "请选择至少一个不同的建议字段")
		}
		seen[field] = true
	}
	values := make(map[string]any, len(selected))
	for _, field := range selected {
		candidate, present := suggestions[field]
		if !present {
			return nil, aiRefusal(http.StatusUnprocessableEntity, "选择了草稿中不存在的字段")
		}
		entry, ok := candidate.(map[string]any)
		if !ok {
			return nil, aiRefusal(http.StatusUnprocessableEntity, "选择了草稿中不存在的字段")
		}
		if field != "clarification_questions" {
			if certainty, _ := entry["certainty"].(string); certainty == "question" {
				return nil, aiRefusal(http.StatusUnprocessableEntity, "待确认问题不能作为已确认字段采纳")
			}
		}
		values[field] = entry["value"]
	}
	return values, nil
}

// refinementColumns maps the adopted field names onto work_items columns. The
// list is closed, so no other column can be written.
var refinementColumns = map[string]string{
	"title":                   "title",
	"description":             "description",
	"acceptance_criteria":     "acceptance_criteria",
	"risk":                    "risk",
	"execution_constraints":   "execution_constraints",
	"clarification_questions": "clarification_questions",
}

func writeSelectedWorkItemFields(
	ctx context.Context, tx pgx.Tx, itemID string, fields map[string]any,
) error {
	setClauses := make([]string, 0, len(fields)+2)
	args := make([]any, 0, len(fields)+2)
	for _, field := range sortedFieldNames(fields) {
		column, known := refinementColumns[field]
		if !known {
			continue
		}
		value := fields[field]
		if field == "clarification_questions" {
			normalized, err := normalizeClarificationQuestions(value)
			if err != nil {
				return err
			}
			encoded, err := json.Marshal(normalized)
			if err != nil {
				return err
			}
			args = append(args, string(encoded))
			setClauses = append(setClauses, fmt.Sprintf("%s = $%d::json", column, len(args)))
			continue
		}
		if value != nil {
			if _, isText := value.(string); !isText {
				return aiRefusal(http.StatusUnprocessableEntity, "选择了草稿中不存在的字段")
			}
		}
		args = append(args, value)
		setClauses = append(setClauses, fmt.Sprintf("%s = $%d", column, len(args)))
	}
	if len(setClauses) == 0 {
		return aiRefusal(http.StatusUnprocessableEntity, "请选择至少一个不同的建议字段")
	}
	args = append(args, itemID)
	statement := fmt.Sprintf(`UPDATE work_items SET %s, revision = revision + 1, updated_at = now()
		WHERE id = $%d::uuid`, strings.Join(setClauses, ", "), len(args))
	_, err := tx.Exec(ctx, statement, args...)
	return err
}

func sortedFieldNames(values map[string]any) []string {
	keys := make([]string, 0, len(values))
	for key := range values {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	return keys
}

// normalizeClarificationQuestions keeps objects and wraps plain strings the
// way the reference writer does.
func normalizeClarificationQuestions(value any) ([]any, error) {
	if value == nil {
		return []any{}, nil
	}
	rows, ok := value.([]any)
	if !ok {
		return nil, aiRefusal(http.StatusUnprocessableEntity, "澄清问题格式无效")
	}
	questions := make([]any, 0, len(rows))
	for _, row := range rows {
		if _, isObject := row.(map[string]any); isObject {
			questions = append(questions, row)
			continue
		}
		questions = append(questions, map[string]any{
			"id":       newCallID(),
			"question": fmt.Sprint(row),
			"answer":   nil,
			"required": true,
		})
	}
	return questions, nil
}

func writeDraftDecisionLedger(
	ctx context.Context, tx pgx.Tx, draft RefinementDraft, input DecisionInput,
) error {
	decision := "rejected"
	if input.Decision == "accept" {
		decision = "accepted"
	}
	_, err := tx.Exec(ctx, `INSERT INTO ai_decision_events
		(id, subject_type, subject_id, project_id, decision, generation_batch_id,
		 task_type, prompt_version, generated_at, user_id, note, decided_at)
		VALUES (gen_random_uuid(), 'ai_draft', $1::uuid, $2::uuid, $3, $1::uuid, $4, $5,
		 $6, $7::uuid, $8, now())`,
		draft.ID, draft.ProjectID, decision, draft.Kind, draft.PromptVersion,
		draft.CreatedAt, draft.CreatedBy, input.Note)
	return err
}

func writeDraftDecisionAudit(
	ctx context.Context, tx pgx.Tx, p authz.Principal, draft RefinementDraft, input DecisionInput,
) error {
	selected := append([]string(nil), input.SelectedFields...)
	sort.Strings(selected)
	adoptedCount := 0
	if input.Decision == "accept" {
		// A rejection adopts nothing, so its audit row records no field.
		adoptedCount = len(selected)
	} else {
		selected = []string{}
	}
	changes, err := json.Marshal(map[string]any{
		"entrypoint":           "http",
		"from_status":          nil,
		"to_status":            nil,
		"before_revision":      nil,
		"after_revision":       nil,
		"changed_fields":       []string{},
		"correlation_id":       nil,
		"kind":                 draft.Kind,
		"decision":             input.Decision,
		"selected_fields":      selected,
		"adopted_fields_count": adoptedCount,
	})
	if err != nil {
		return err
	}
	_, err = tx.Exec(ctx, `INSERT INTO audit_logs
		(id, user_id, action, entity_type, entity_id, changes, created_at, actor_type)
		VALUES (gen_random_uuid(), $1::uuid, 'ai_draft.decision', 'work_item', $2, $3, now(), $4)`,
		p.UserID, draft.ID, string(changes), actorTypeFor(p))
	return err
}

// actorTypeFor mirrors the reference actor type of an authz principal: an
// administrator is still a human actor.
func actorTypeFor(p authz.Principal) string {
	return "human"
}

// CreateStubRefinementDraft writes the frozen non-production stub draft: no
// provider call, no budget reservation, no usage row.
func (s *Store) CreateStubRefinementDraft(
	ctx context.Context, p authz.Principal, itemID string,
) (RefinementDraft, error) {
	item, err := s.WorkItemByID(ctx, itemID)
	if err != nil {
		return RefinementDraft{}, err
	}
	if err := EnsureWorkItemAccess(ctx, s.pool, p.UserID, p.IsAdmin, item, authz.ActionView); err != nil {
		return RefinementDraft{}, err
	}
	if item.ProjectID == nil {
		return RefinementDraft{}, ErrAIItemWithoutProject
	}
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, item.ProjectID,
		authz.ResourceWorkItems, authz.ActionCreate); err != nil {
		return RefinementDraft{}, err
	}
	if err := s.ensureOrgProject(ctx, p, *item.ProjectID); err != nil {
		return RefinementDraft{}, err
	}
	snapshot, err := refinementSnapshot(item)
	if err != nil {
		return RefinementDraft{}, err
	}
	sourceHash, err := snapshotHash(snapshot)
	if err != nil {
		return RefinementDraft{}, err
	}
	quote := item.Title
	if item.Description != nil && strings.TrimSpace(*item.Description) != "" {
		quote = *item.Description
	}
	questions := []string{"切换状态是否需要在下次访问时保留？"}
	payload, err := refinementPayload(map[string]any{
		"suggestions": map[string]any{
			"title": map[string]any{
				"value": item.Title, "certainty": "fact", "reason": "stub",
			},
			"acceptance_criteria": map[string]any{
				"value": "用户可观察到主题切换结果。", "certainty": "fact",
				"reason": "原事项提到主题切换，但没有说明验证方式。", "provenance": stubDraftProvenance(quote, 1),
			},
			"execution_constraints": map[string]any{
				"value": "E2E 待确认范围", "certainty": "assumption", "reason": "固定待确认建议，用于审阅边界测试",
			},
			"clarification_questions": map[string]any{
				"value": questions, "certainty": "question", "reason": "当前描述未说明状态持久化。",
			},
		},
		"clarification_questions": questions,
	}, snapshot)
	if err != nil {
		return RefinementDraft{}, err
	}
	sourceRef := "work_item:" + item.ID
	revision := item.Revision
	return scanAIDraftRow(s.pool.QueryRow(ctx, `INSERT INTO ai_drafts
		(id, project_id, kind, created_by, payload_schema_version, payload, revision,
		 source_ref, source_revision, source_hash, generation_mode, generation_model,
		 prompt_version, status, created_at, updated_at)
		VALUES (gen_random_uuid(), $1::uuid, $2, $3::uuid, 2, $4::json, 1, $5, $6, $7,
		 'stub', 'stub', 'stub', 'pending', now(), now())
		RETURNING id::text, project_id::text, kind, created_by::text, payload_schema_version,
		 payload::text, revision, source_ref, source_revision, source_hash, generation_mode,
		 generation_model, prompt_version, status, decision_note, created_at, updated_at`,
		*item.ProjectID, AIDraftKindRequirementRefinement, p.UserID, string(payload),
		sourceRef, revision, sourceHash))
}
