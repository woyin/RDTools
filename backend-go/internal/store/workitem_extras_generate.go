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

type ExtraDraftGeneration struct {
	Kind, ItemID, Mode, Project, Text, SourceType string
	URL, Reference                                *string
	Stub                                          bool
}

func (s *Store) GenerateWorkItemExtraDrafts(ctx context.Context, p authz.Principal, input ExtraDraftGeneration, generate GenerateFunc, provider, model string) ([]RefinementDraft, error) {
	kind := input.Kind
	feature, prompt, usagePrompt, task := "requirement.create", "po-agent-v2", "intake.po_draft.v1", "intake_draft"
	action, permission := authz.ActionView, authz.ActionCreate
	instruction := "整理来源需求，返回 JSON 对象。字段包括 title、description、type、priority、acceptance_criteria、intent_summary、clarification_questions、scope、non_goals、edge_cases、executable_specs。至少提出一个澄清问题和一个边界情况。给出三条可执行规格，每条含 given_clause、when_clause、then_clause 和 assertion_type。"
	switch kind {
	case "intake_batch":
		kind, prompt, usagePrompt = "intake", "requirement.parse.v9", "requirement.parse.v9"
		instruction = "提取 1 至 20 条需求，返回 JSON 对象，包含 requirements 数组，每条包含 title、description、type、priority、acceptance_criteria、clarification_questions。"
	case "work_item_decomposition":
		feature, prompt, task = "requirement.decompose", "requirement.decompose.v11", kind
		instruction = "拆分事项，返回 JSON 对象，包含 items 数组，每条包含 id、title、type、description、story_points、estimate_basis、acceptance_criteria、depends_on、reason。depends_on 引用该数组中的 id，类型必须符合父子层级。"
		if input.Mode == "acceptance" {
			prompt = "requirement.acceptance-items.v1"
			instruction = "生成可验证的验收清单，返回 JSON 对象，包含 items 数组，每条包含 id 和 text。"
		}
		usagePrompt = prompt
	case "work_item_triage":
		feature, prompt, usagePrompt, task = "work_item.triage", "work-item-triage.v2", "work-item-triage.v1", kind
		action, permission = authz.ActionEdit, authz.ActionEdit
		instruction = "根据事项、候选成员和选项分诊。返回 JSON 对象，包含 recommendations（user_id、score、reason）、best_match、suggested_type、suggested_priority、suggested_component_id、suggested_label_ids、suggested_parent_id 和各字段的理由。仅使用给定候选 ID。"
	}
	project := input.Project
	var item WorkItem
	var revision *int
	var sourceRef, sourceHash string
	content := map[string]any{"raw_text": input.Text, "source_type": input.SourceType, "source_reference": input.Reference}
	if input.ItemID != "" {
		var err error
		item, err = s.WorkItemByID(ctx, input.ItemID)
		if err != nil {
			return nil, err
		}
		if err = EnsureWorkItemAccess(ctx, s.pool, p.UserID, p.IsAdmin, item, action); err != nil {
			return nil, err
		}
		if kind == "intake" && (item.ProjectID == nil || *item.ProjectID != project) {
			return nil, aiRefusal(422, "来源事项与草稿项目不一致")
		}
		if item.ProjectID == nil {
			return nil, ErrAIItemWithoutProject
		}
		project = *item.ProjectID
		if kind == "work_item_decomposition" && input.Mode == "children" && item.Type == "subtask" {
			return nil, aiRefusal(422, "subtask 不能继续拆分层级")
		}
		snapshot, err := extraDraftSnapshot(kind, item)
		if err != nil {
			return nil, err
		}
		sourceHash, err = snapshotHash(snapshot)
		if err != nil {
			return nil, err
		}
		sourceRef, revision = "work_item:"+item.ID, &item.Revision
		content["work_item"] = snapshot
	} else {
		sourceHash = fmt.Sprintf("%x", sha256.Sum256([]byte(input.Text)))
		sourceRef = "intake_text:" + sourceHash
	}
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, &project, authz.ResourceWorkItems, permission); err != nil {
		return nil, err
	}
	var options map[string][]map[string]any
	if kind == "work_item_triage" {
		var err error
		options, err = s.extraTriageOptions(ctx, item)
		if err != nil {
			return nil, err
		}
		content["candidates"] = options
	}
	encoded, err := json.Marshal(content)
	if err != nil {
		return nil, err
	}
	messages := []ai.Message{{Role: "system", Content: instruction}, {Role: "user", Content: string(encoded)}}
	const maxTokens = 4096
	var reservation *BudgetReservation
	var completion ai.Completion
	started := time.Now()
	if input.Stub {
		fixture, err := json.Marshal(extraDraftFixture(input, item, options))
		if err != nil {
			return nil, err
		}
		completion.Content = string(fixture)
	} else {
		reservation, err = s.ReserveAIBudget(ctx, project, feature, messages, maxTokens, model)
		if err != nil {
			return nil, err
		}
		completion, err = generate(ctx, messages, maxTokens)
	}
	latency := int(time.Since(started).Milliseconds())
	usage := refinementUsage(completion, model, provider)
	usage.ProjectID, usage.UserID, usage.TaskType, usage.FeatureID = project, &p.UserID, task, feature
	usage.PromptVersion, usage.LatencyMS = usagePrompt, &latency
	if input.ItemID != "" {
		usage.WorkItemID, usage.SubjectID = &input.ItemID, &input.ItemID
	}
	if reservation != nil {
		usage.BudgetReservationID = &reservation.ID
	}
	if err != nil {
		if input.Stub {
			return nil, err
		}
		usage.OutcomeStatus = "error"
		return nil, errors.Join(err, s.persistExtraDraftGeneration(context.WithoutCancel(ctx), usage, reservation, true))
	}
	generated, err := ai.ParseJSONObject(completion.Content)
	var payloads []map[string]any
	version := 1
	if err == nil {
		switch kind {
		case "intake":
			version = 2
			payloads, err = s.extraIntakePayloads(ctx, input, item, generated)
		case "work_item_decomposition":
			var payload map[string]any
			payload, err = s.extraDecompositionPayload(ctx, input, item, generated)
			payloads = []map[string]any{payload}
			if generated["protocol_version"] == float64(2) {
				version = 2
			}
		case "work_item_triage":
			var payload map[string]any
			payload, err = extraTriagePayload(generated, options)
			payloads = []map[string]any{payload}
		}
	}
	if err != nil {
		if input.Stub {
			return nil, err
		}
		usage.OutcomeStatus = "error"
		return nil, errors.Join(err, s.persistExtraDraftGeneration(context.WithoutCancel(ctx), usage, reservation, true))
	}
	drafts, err := s.insertExtraDrafts(ctx, p, kind, prompt, model, project, sourceRef, sourceHash, revision, version, payloads, usage, reservation, action, permission, input.Stub)
	if err != nil {
		if input.Stub {
			return nil, err
		}
		usage.OutcomeStatus = "error"
		return nil, errors.Join(err, s.persistExtraDraftGeneration(context.WithoutCancel(ctx), usage, reservation, true))
	}
	return drafts, nil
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
