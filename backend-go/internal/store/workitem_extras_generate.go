package store

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// ExtraDraftGeneration describes one extra draft generation request: the draft
// kind, the optional source item, the decomposition or triage mode, the target
// project and the raw input text with its source metadata. Stub selects the
// deterministic fixture instead of a model call.
type ExtraDraftGeneration struct {
	Kind, ItemID, Mode, Project, Text, SourceType string
	URL, Reference                                *string
	Stub                                          bool
}

// wiExtraGenerationPlan is the per-kind prompt, feature and permission table of
// one generation request.
type wiExtraGenerationPlan struct {
	Kind        string
	Feature     string
	Prompt      string
	UsagePrompt string
	Task        string
	Action      string
	Permission  string
	Instruction string
}

// wiExtraGenerationPlanFor maps the requested kind to its prompt, usage and
// permission settings. "intake_batch" is normalized to the "intake" draft kind,
// and a decomposition in acceptance mode switches to the acceptance prompt.
func wiExtraGenerationPlanFor(input ExtraDraftGeneration) wiExtraGenerationPlan {
	plan := wiExtraGenerationPlan{
		Kind:        input.Kind,
		Feature:     "requirement.create",
		Prompt:      "po-agent-v2",
		UsagePrompt: "intake.po_draft.v1",
		Task:        "intake_draft",
		Action:      authz.ActionView,
		Permission:  authz.ActionCreate,
		Instruction: "整理来源需求，返回 JSON 对象。字段包括 title、description、type、priority、acceptance_criteria、intent_summary、clarification_questions、scope、non_goals、edge_cases、executable_specs。至少提出一个澄清问题和一个边界情况。给出三条可执行规格，每条含 given_clause、when_clause、then_clause 和 assertion_type。",
	}
	switch input.Kind {
	case "intake_batch":
		plan.Kind, plan.Prompt, plan.UsagePrompt = "intake", "requirement.parse.v9", "requirement.parse.v9"
		plan.Instruction = "提取 1 至 20 条需求，返回 JSON 对象，包含 requirements 数组，每条包含 title、description、type、priority、acceptance_criteria、clarification_questions。"
	case "work_item_decomposition":
		plan.Feature, plan.Prompt, plan.Task = "requirement.decompose", "requirement.decompose.v11", plan.Kind
		plan.Instruction = "拆分事项，返回 JSON 对象，包含 items 数组，每条包含 id、title、type、description、story_points、estimate_basis、acceptance_criteria、depends_on、reason。depends_on 引用该数组中的 id，类型必须符合父子层级。"
		if input.Mode == "acceptance" {
			plan.Prompt = "requirement.acceptance-items.v1"
			plan.Instruction = "生成可验证的验收清单，返回 JSON 对象，包含 items 数组，每条包含 id 和 text。"
		}
		plan.UsagePrompt = plan.Prompt
	case "work_item_triage":
		plan.Feature, plan.Prompt, plan.UsagePrompt, plan.Task = "work_item.triage", "work-item-triage.v2", "work-item-triage.v1", plan.Kind
		plan.Action, plan.Permission = authz.ActionEdit, authz.ActionEdit
		plan.Instruction = "根据事项、候选成员和选项分诊。返回 JSON 对象，包含 recommendations（user_id、score、reason）、best_match、suggested_type、suggested_priority、suggested_component_id、suggested_label_ids、suggested_parent_id 和各字段的理由。仅使用给定候选 ID。"
	}
	return plan
}

// wiExtraGenerationSource is the resolved source of one generation request: the
// loaded item (empty for raw text), the target project, the source revision, and
// the reference and snapshot hash stored on the draft.
type wiExtraGenerationSource struct {
	Item     WorkItem
	Project  string
	Revision *int
	Ref      string
	Hash     string
}

// GenerateWorkItemExtraDrafts runs one extra draft generation and stores its
// drafts. It resolves the source item or raw text, checks item and project
// permission, loads the triage candidates and renders the request. A stub
// request uses the fixture instead of a model call. A model failure records the
// usage and the failed budget settlement before returning the joined error; a
// stub failure returns immediately because it has no usage row. The drafts are
// written in one transaction that re-reads the source item FOR UPDATE and
// rejects a changed revision or snapshot with 409.
func (s *Store) GenerateWorkItemExtraDrafts(ctx context.Context, p authz.Principal, input ExtraDraftGeneration, generate GenerateFunc, provider, model string) ([]RefinementDraft, error) {
	plan := wiExtraGenerationPlanFor(input)
	content := map[string]any{"raw_text": input.Text, "source_type": input.SourceType, "source_reference": input.Reference}
	source, err := s.wiExtraResolveSource(ctx, p, plan, input, content)
	if err != nil {
		return nil, err
	}
	if err = authz.EnsureProjectPermission(ctx, s.pool, p, &source.Project, authz.ResourceWorkItems, plan.Permission); err != nil {
		return nil, err
	}
	options, err := s.wiExtraTriageCandidates(ctx, plan, source.Item, content)
	if err != nil {
		return nil, err
	}
	encoded, err := json.Marshal(content)
	if err != nil {
		return nil, err
	}
	messages := []ai.Message{{Role: "system", Content: plan.Instruction}, {Role: "user", Content: string(encoded)}}
	const maxTokens = 4096
	var reservation *BudgetReservation
	var completion ai.Completion
	started := time.Now()
	if input.Stub {
		completion, err = wiExtraStubCompletion(input, source.Item, options)
		if err != nil {
			return nil, err
		}
	} else {
		reservation, err = s.ReserveAIBudget(ctx, source.Project, plan.Feature, messages, maxTokens, model)
		if err != nil {
			return nil, err
		}
		completion, err = generate(ctx, messages, maxTokens)
	}
	usage := wiExtraUsage(completion, model, provider, plan, source, p.UserID, input.ItemID, reservation, int(time.Since(started).Milliseconds()))
	if err != nil {
		return s.wiExtraGenerationFailure(ctx, input.Stub, usage, reservation, err)
	}
	payloads, version, err := s.wiExtraExtractPayloads(ctx, plan, input, source.Item, completion, options)
	if err != nil {
		return s.wiExtraGenerationFailure(ctx, input.Stub, usage, reservation, err)
	}
	drafts, err := s.insertExtraDrafts(ctx, p, plan.Kind, plan.Prompt, model, source.Project, source.Ref, source.Hash, source.Revision, version, payloads, usage, reservation, plan.Action, plan.Permission, input.Stub)
	if err != nil {
		return s.wiExtraGenerationFailure(ctx, input.Stub, usage, reservation, err)
	}
	return drafts, nil
}

// wiExtraResolveSource resolves the item or raw text source of one generation and
// records the model input in content. An item source checks view-level item
// access, requires the item project to match the requested project for intake
// drafts, and refuses to decompose a subtask further. It only reads.
func (s *Store) wiExtraResolveSource(ctx context.Context, p authz.Principal, plan wiExtraGenerationPlan, input ExtraDraftGeneration, content map[string]any) (wiExtraGenerationSource, error) {
	source := wiExtraGenerationSource{Project: input.Project}
	if input.ItemID == "" {
		source.Hash = fmt.Sprintf("%x", sha256.Sum256([]byte(input.Text)))
		source.Ref = "intake_text:" + source.Hash
		return source, nil
	}
	item, err := s.WorkItemByID(ctx, input.ItemID)
	if err != nil {
		return source, err
	}
	if err = EnsureWorkItemAccess(ctx, s.pool, p.UserID, p.IsAdmin, item, plan.Action); err != nil {
		return source, err
	}
	if plan.Kind == "intake" && (item.ProjectID == nil || *item.ProjectID != source.Project) {
		return source, aiRefusal(422, "来源事项与草稿项目不一致")
	}
	if item.ProjectID == nil {
		return source, ErrAIItemWithoutProject
	}
	if plan.Kind == "work_item_decomposition" && input.Mode == "children" && item.Type == "subtask" {
		return source, aiRefusal(422, "subtask 不能继续拆分层级")
	}
	snapshot, err := extraDraftSnapshot(plan.Kind, item)
	if err != nil {
		return source, err
	}
	hash, err := snapshotHash(snapshot)
	if err != nil {
		return source, err
	}
	source.Item, source.Project = item, *item.ProjectID
	source.Revision, source.Ref, source.Hash = &item.Revision, "work_item:"+item.ID, hash
	content["work_item"] = snapshot
	return source, nil
}

// wiExtraTriageCandidates loads the assignment candidates of a triage request and
// records them in content. Other kinds take no candidates.
func (s *Store) wiExtraTriageCandidates(ctx context.Context, plan wiExtraGenerationPlan, item WorkItem, content map[string]any) (map[string][]map[string]any, error) {
	if plan.Kind != "work_item_triage" {
		return nil, nil
	}
	options, err := s.extraTriageOptions(ctx, item)
	if err != nil {
		return nil, err
	}
	content["candidates"] = options
	return options, nil
}

// wiExtraStubCompletion renders the deterministic fixture a stub generation
// returns instead of calling the model.
func wiExtraStubCompletion(input ExtraDraftGeneration, item WorkItem, options map[string][]map[string]any) (ai.Completion, error) {
	fixture, err := json.Marshal(extraDraftFixture(input, item, options))
	if err != nil {
		return ai.Completion{}, err
	}
	return ai.Completion{Content: string(fixture)}, nil
}

// wiExtraUsage builds the usage record of one generation attempt. The completion
// supplies the token counts and any provider request id; the plan supplies the
// task, feature and prompt version.
func wiExtraUsage(completion ai.Completion, model, provider string, plan wiExtraGenerationPlan, source wiExtraGenerationSource, userID, itemID string, reservation *BudgetReservation, latency int) AIUsageInput {
	usage := refinementUsage(completion, model, provider)
	usage.ProjectID, usage.UserID, usage.TaskType, usage.FeatureID = source.Project, &userID, plan.Task, plan.Feature
	usage.PromptVersion, usage.LatencyMS = plan.UsagePrompt, &latency
	if itemID != "" {
		usage.WorkItemID, usage.SubjectID = &itemID, &itemID
	}
	if reservation != nil {
		usage.BudgetReservationID = &reservation.ID
	}
	return usage
}

// wiExtraGenerationFailure settles the failed generation and returns the joined
// error. A stub request returns the error unchanged because it has no usage row
// to persist.
func (s *Store) wiExtraGenerationFailure(ctx context.Context, stub bool, usage AIUsageInput, reservation *BudgetReservation, err error) ([]RefinementDraft, error) {
	if stub {
		return nil, err
	}
	usage.OutcomeStatus = "error"
	return nil, errors.Join(err, s.persistExtraDraftGeneration(context.WithoutCancel(ctx), usage, reservation, true))
}

// wiExtraExtractPayloads parses the completion and renders the draft payloads of
// the requested kind. Intake drafts and protocol_version 2 decompositions use
// payload schema version 2; every other kind uses version 1.
func (s *Store) wiExtraExtractPayloads(ctx context.Context, plan wiExtraGenerationPlan, input ExtraDraftGeneration, item WorkItem, completion ai.Completion, options map[string][]map[string]any) ([]map[string]any, int, error) {
	generated, err := ai.ParseJSONObject(completion.Content)
	if err != nil {
		return nil, 1, err
	}
	switch plan.Kind {
	case "intake":
		payloads, err := s.extraIntakePayloads(ctx, input, item, generated)
		return payloads, 2, err
	case "work_item_decomposition":
		payload, err := s.extraDecompositionPayload(ctx, input, item, generated)
		version := 1
		if generated["protocol_version"] == float64(2) {
			version = 2
		}
		return []map[string]any{payload}, version, err
	case "work_item_triage":
		payload, err := extraTriagePayload(generated, options)
		return []map[string]any{payload}, 1, err
	}
	return nil, 1, nil
}

func extraDraftSnapshot(kind string, item WorkItem) (map[string]any, error) {
	switch kind {
	case "intake":
		return map[string]any{"title": item.Title, "description": item.Description, "acceptance_criteria": item.AcceptanceCriteria, "revision": item.Revision}, nil
	case "work_item_triage":
		return map[string]any{"id": item.ID, "revision": item.Revision, "title": item.Title, "description": item.Description, "type": item.Type, "priority": item.Priority, "status": item.Status, "owner_id": item.OwnerID, "acceptance_criteria": item.AcceptanceCriteria}, nil
	default:
		return refinementSnapshot(item)
	}
}

func (s *Store) persistExtraDraftGeneration(ctx context.Context, usage AIUsageInput, reservation *BudgetReservation, failed bool) error {
	ctx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	if err = writeAIUsageTx(ctx, tx, usage); err != nil {
		return err
	}
	if err = settleAutomationBudget(ctx, tx, reservation, usage, failed); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

// insertExtraDrafts stores one draft per payload in a single transaction. When
// the request has a source item, it re-reads that item FOR UPDATE and refuses a
// changed revision, project or snapshot hash with 409, so a concurrent edit
// cannot leave a stale draft behind. A stub request commits right after the
// inserts; a model request also writes the usage row and settles the budget
// reservation in the same transaction. It returns the drafts in payload order.
func (s *Store) insertExtraDrafts(ctx context.Context, p authz.Principal, kind, prompt, model, project, sourceRef, sourceHash string, revision *int, version int, payloads []map[string]any, usage AIUsageInput, reservation *BudgetReservation, action, permission string, stub bool) ([]RefinementDraft, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	if err = authz.EnsureProjectPermission(ctx, tx, p, &project, authz.ResourceWorkItems, permission); err != nil {
		return nil, err
	}
	if revision != nil {
		id := strings.TrimPrefix(sourceRef, "work_item:")
		item, err := scanWorkItemRow(tx.QueryRow(ctx, workItemSelect+` WHERE w.id=$1::uuid FOR UPDATE OF w`, id))
		if err != nil {
			return nil, err
		}
		if err = EnsureWorkItemAccess(ctx, tx, p.UserID, p.IsAdmin, item, action); err != nil {
			return nil, err
		}
		if item.Revision != *revision || item.ProjectID == nil || *item.ProjectID != project {
			return nil, aiRefusal(409, "来源事项已更新，请重新生成草稿")
		}
		snapshot, err := extraDraftSnapshot(kind, item)
		if err != nil {
			return nil, err
		}
		currentHash, err := snapshotHash(snapshot)
		if err != nil {
			return nil, err
		}
		if currentHash != sourceHash {
			return nil, aiRefusal(409, "来源事项已更新，请重新生成草稿")
		}
	}
	mode := RefinementGenerationMode
	if stub {
		mode = "stub"
	}
	drafts := make([]RefinementDraft, 0, len(payloads))
	for _, payload := range payloads {
		draft, err := scanAIDraftRow(tx.QueryRow(ctx, `WITH inserted AS (
   INSERT INTO ai_drafts(id,project_id,kind,created_by,payload_schema_version,payload,revision,source_ref,source_revision,source_hash,generation_mode,generation_model,prompt_version,status,created_at,updated_at)
   VALUES(gen_random_uuid(),$1::uuid,$2,$3::uuid,$4,$5::json,1,$6,$7,$8,$11,$9,$10,'pending',now(),now()) RETURNING id,project_id,kind,created_by,payload_schema_version,payload,revision,source_ref,source_revision,source_hash,generation_mode,generation_model,prompt_version,status,decision_note,created_at,updated_at)
   SELECT id::text,project_id::text,kind,created_by::text,payload_schema_version,payload::text,revision,source_ref,source_revision,source_hash,generation_mode,generation_model,prompt_version,status,decision_note,created_at,updated_at FROM inserted`, project, kind, p.UserID, version, payload, sourceRef, revision, sourceHash, model, prompt, mode))
		if err != nil {
			return nil, err
		}
		drafts = append(drafts, draft)
	}
	if stub {
		return drafts, tx.Commit(ctx)
	}
	if usage.PromptVersion == "requirement.parse.v9" {
		var id string
		if err = tx.QueryRow(ctx, `SELECT 'batch:' || gen_random_uuid()::text`).Scan(&id); err != nil {
			return nil, err
		}
		usage.SubjectID = &id
	} else {
		usage.DraftID = &drafts[0].ID
		if kind == "intake" {
			usage.SubjectID = usage.DraftID
		}
	}
	if err = writeAIUsageTx(ctx, tx, usage); err != nil {
		return nil, err
	}
	if err = settleAutomationBudget(ctx, tx, reservation, usage, false); err != nil {
		return nil, err
	}
	return drafts, tx.Commit(ctx)
}

func extraDraftRows(value any) []any {
	rows, _ := value.([]any)
	if rows == nil {
		return []any{}
	}
	return rows
}

func extraDraftText(value any) string {
	text, _ := value.(string)
	return text
}

func extraInvalidDraft(code string) error {
	return &ai.Error{Code: code, Message: "模型返回的草稿无效"}
}

func extraDraftDecode(value any, target any) error {
	raw, err := json.Marshal(value)
	if err != nil {
		return err
	}
	return json.Unmarshal(raw, target)
}

func extraAssignedComponents(ctx context.Context, tx pgx.Tx, project, item string, components []string) error {
	for _, id := range components {
		if !automationUUID(id) {
			return aiRefusal(422, "组件 ID 无效")
		}
		tag, err := tx.Exec(ctx, `INSERT INTO work_item_components(id,work_item_id,component_id) SELECT gen_random_uuid(),$1::uuid,id FROM components WHERE id=$2::uuid AND project_id=$3::uuid ON CONFLICT DO NOTHING`, item, id, project)
		if err != nil {
			return err
		}
		if tag.RowsAffected() != 1 {
			return aiRefusal(422, "组件必须属于当前项目")
		}
	}
	return nil
}
