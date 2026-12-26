package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/scheduler"
)

// AIAutomationOutcome reports the recorded terminal status and reason code of an automation run.
type AIAutomationOutcome struct{ Status, Code string }

type automationJobInput struct {
	RuleID      string  `json:"rule_id"`
	RuleVersion int     `json:"rule_version"`
	Reviewer    *string `json:"reviewer_id"`
	Trigger     string  `json:"trigger"`
	Kind        string  `json:"draft_kind"`
	Source      string  `json:"source_ref"`
	Revision    *int    `json:"source_revision"`
	WeekStart   string  `json:"week_start"`
	WeekEnd     string  `json:"week_end"`
	DateFrom    string  `json:"date_from"`
	DateTo      string  `json:"date_to"`
	SprintID    string  `json:"sprint_id"`
}

// ExecuteAIAutomationTx executes a queued automation with its draft and usage in
// one transaction. The execution worker must fence this transaction with the
// current lease and close the job and attempt before committing it.
func (s *Store) ExecuteAIAutomationTx(ctx context.Context, tx pgx.Tx, job, project, key string, raw []byte, generate GenerateFunc, provider, model string) (AIAutomationOutcome, error) {
	payload, err := scheduler.Validate(project, key, raw)
	if err != nil {
		return AIAutomationOutcome{}, err
	}
	if payload.Kind != scheduler.AIAutomation {
		return AIAutomationOutcome{}, errors.New("invalid automation job kind")
	}
	var in automationJobInput
	if err = json.Unmarshal(raw, &in); err != nil {
		return AIAutomationOutcome{}, err
	}
	if !automationUUID(in.RuleID) || in.RuleVersion < 1 {
		return AIAutomationOutcome{}, errors.New("invalid automation rule binding")
	}
	var run string
	err = tx.QueryRow(ctx, `SELECT id::text FROM automation_runs WHERE job_id=$1::uuid AND rule_id=$2::uuid AND idempotency_key=$3`, job, in.RuleID, key).Scan(&run)
	if err != nil {
		return AIAutomationOutcome{}, err
	}
	finish := func(status, code, message string, draft *string) (AIAutomationOutcome, error) {
		var usedModel *string
		if draft != nil {
			usedModel = &model
		}
		_, err := tx.Exec(ctx, `UPDATE automation_runs SET status=$2::text,error_code=nullif($3,''),result=$4,draft_id=$5::uuid,model_name=$6,executed_at=now(),updated_at=now() WHERE id=$1::uuid`, run, status, code, message, draft, usedModel)
		return AIAutomationOutcome{Status: status, Code: code}, err
	}
	var author *string
	var ruleProject, trigger, action, config string
	var version int
	var active bool
	err = tx.QueryRow(ctx, `SELECT project_id::text,trigger,action,coalesce(action_config,''),is_active,version,created_by_id::text FROM automation_rules WHERE id=$1::uuid`, in.RuleID).Scan(&ruleProject, &trigger, &action, &config, &active, &version, &author)
	if err == pgx.ErrNoRows || err == nil && project != ruleProject {
		return finish("skipped", "automation_rule_missing", "规则已删除或项目范围已变化", nil)
	}
	if err != nil {
		return AIAutomationOutcome{}, err
	}
	feature, err := validateAutomationConfig(trigger, action, config)
	expectedKind, _, _ := aiAutomationDraftKind(trigger)
	if err != nil || !automationRuleMatchesJob(in, feature, active, version, trigger, expectedKind, author) {
		return finish("skipped", "automation_rule_changed", "规则已停用或版本已更新", nil)
	}
	if generate == nil {
		return finish("failed", "ai_not_configured", "模型未配置，未生成草稿", nil)
	}
	return s.automationExecuteAuthorizedDraft(ctx, tx, job, project, feature, in, version, author, generate, provider, model, finish)
}

// automationExecuteAuthorizedDraft rechecks the reviewer and source inside tx before reserving budget or calling the model.
func (s *Store) automationExecuteAuthorizedDraft(ctx context.Context, tx pgx.Tx, job, project, feature string, in automationJobInput, version int, author *string, generate GenerateFunc, provider, model string, finish func(string, string, string, *string) (AIAutomationOutcome, error)) (AIAutomationOutcome, error) {
	if author == nil {
		return finish("skipped", "automation_reviewer_unavailable", "审阅人不可用，未生成草稿", nil)
	}
	var enabled bool
	var role string
	err := tx.QueryRow(ctx, `SELECT is_active,role FROM users WHERE id=$1::uuid`, author).Scan(&enabled, &role)
	if err == pgx.ErrNoRows || err == nil && !enabled {
		return finish("skipped", "automation_reviewer_unavailable", "审阅人不可用，未生成草稿", nil)
	}
	if err != nil {
		return AIAutomationOutcome{}, err
	}
	p := authz.Principal{UserID: *author, IsAdmin: role == "admin"}
	var settingsRaw []byte
	if err = tx.QueryRow(ctx, `SELECT ai_settings FROM projects WHERE id=$1::uuid`, project).Scan(&settingsRaw); err != nil {
		return AIAutomationOutcome{}, err
	}
	settings := decodeAISettings(settingsRaw)
	accessErr := authz.EnsureProjectPermission(ctx, tx, p, &project, authz.ResourceProjects, authz.ActionView)
	if accessErr == nil && in.Kind == "requirement_refinement" {
		accessErr = authz.EnsureProjectPermission(ctx, tx, p, &project, authz.ResourceWorkItems, authz.ActionCreate)
	}
	if !settings.featureEnabled(feature) || automationPermissionDenied(accessErr) {
		return finish("skipped", "automation_authorization_changed", "项目权限或 AI 功能开关已变化，未生成草稿", nil)
	}
	if accessErr != nil {
		return AIAutomationOutcome{}, accessErr
	}
	var plan automationDraftPlan
	switch in.Kind {
	case "requirement_refinement":
		plan, err = prepareAutomationRefinement(ctx, tx, p, project, in)
	case "weekly_report":
		plan, err = s.prepareAutomationWeeklyReport(ctx, tx, p, project, in)
	case "pilot_report":
		plan, err = s.prepareAutomationPilotReport(ctx, tx, p, project, in)
	case "retrospective_report":
		plan, err = s.prepareAutomationRetrospectiveReport(ctx, tx, p, project, in)
	}
	if automationPermissionDenied(err) {
		return finish("skipped", "automation_authorization_changed", "项目权限或 AI 功能开关已变化，未生成草稿", nil)
	}
	if err != nil {
		return AIAutomationOutcome{}, err
	}
	if plan.validate == nil {
		return finish("skipped", "automation_source_changed", "事项已变化，旧版本草稿未生成", nil)
	}

	data, calls, failureCode, failureDetail, validationErr, err := automationGenerateDraft(ctx, tx, project, feature, plan, generate, provider, model)
	if err != nil {
		return AIAutomationOutcome{}, err
	}
	return automationPersistDraftOutcome(ctx, tx, job, project, feature, model, in, version, author, plan, data, calls, failureCode, failureDetail, validationErr, finish)
}

func automationRuleMatchesJob(in automationJobInput, feature string, active bool, version int, trigger, expectedKind string, author *string) bool {
	return feature != "" && active && version == in.RuleVersion && trigger == in.Trigger &&
		in.Kind == expectedKind && approvalSameString(author, in.Reviewer)
}

func automationGenerateDraft(ctx context.Context, tx pgx.Tx, project, feature string, plan automationDraftPlan, generate GenerateFunc, provider, model string) ([]byte, []AIUsageInput, string, string, error, error) {
	var calls []AIUsageInput
	var failureCode, failureDetail string
	var data []byte
	var validationErr error
	for attempt := 0; attempt < plan.attempts; attempt++ {
		messages := plan.messages
		if validationErr != nil {
			messages = append(append([]ai.Message{}, messages...), ai.Message{Role: "user", Content: "上一次结果未通过校验。请修复以下问题并只输出 JSON：" + validationErr.Error()})
		}
		reservation, err := reserveAutomationBudget(ctx, tx, project, feature, messages, plan.maxTokens, model)
		if err != nil {
			var ae *ai.Error
			if errors.As(err, &ae) {
				failureCode, failureDetail = string(ae.Code), ae.Message
				break
			}
			return nil, nil, "", "", nil, err
		}
		started := time.Now()
		completion, err := generate(ctx, messages, plan.maxTokens)
		latency := int(time.Since(started).Milliseconds())
		usage := refinementUsage(completion, model, provider)
		if settleErr := settleAutomationBudget(ctx, tx, reservation, usage, err != nil); settleErr != nil {
			return nil, nil, "", "", nil, settleErr
		}
		usage.LatencyMS = &latency
		if reservation != nil {
			usage.BudgetReservationID = &reservation.ID
		}
		if err != nil {
			usage.OutcomeStatus = "failed"
			calls = append(calls, usage)
			failureCode, failureDetail = "llm_unavailable", "模型调用失败，未生成草稿"
			break
		}
		data, validationErr = plan.validate(completion.Content)
		if validationErr != nil {
			usage.OutcomeStatus = "failed"
		}
		calls = append(calls, usage)
		if validationErr == nil {
			break
		}
	}
	return data, calls, failureCode, failureDetail, validationErr, nil
}

// automationPersistDraftOutcome checks cancellation, rule version, and source revision before inserting a reviewable draft and recording usage in tx.
func automationPersistDraftOutcome(ctx context.Context, tx pgx.Tx, job, project, feature, model string, in automationJobInput, version int, author *string, plan automationDraftPlan, data []byte, calls []AIUsageInput, failureCode, failureDetail string, validationErr error, finish func(string, string, string, *string) (AIAutomationOutcome, error)) (AIAutomationOutcome, error) {
	var err error
	var canceled bool
	if err = tx.QueryRow(ctx, `SELECT cancel_requested FROM execution_jobs WHERE id=$1::uuid`, job).Scan(&canceled); err != nil {
		return AIAutomationOutcome{}, err
	}
	var draft *string
	outcome, code, result := "success", "", "已生成待审阅草稿"
	switch {
	case canceled:
		outcome, code, result = "cancelled", "cancelled", "运行期间取消，草稿未保留"
	case failureCode != "":
		outcome, code, result = "failed", failureCode, failureDetail
	case validationErr != nil:
		outcome, code, result = "failed", "invalid_draft_response", "模型返回未通过校验，未生成草稿"
	default:
		var current bool
		if err = tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM automation_rules WHERE id=$1::uuid AND version=$2 AND is_active AND created_by_id=$3::uuid)`, in.RuleID, version, author).Scan(&current); err != nil {
			return AIAutomationOutcome{}, err
		}
		if !current {
			outcome, code, result = "skipped", "automation_rule_changed", "规则已停用或版本已更新"
			break
		}
		if plan.item != nil {
			if err = tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM work_items WHERE id=$1::uuid AND project_id=$2::uuid AND revision=$3)`, plan.item, project, in.Revision).Scan(&current); err != nil {
				return AIAutomationOutcome{}, err
			}
			if !current {
				outcome, code, result = "skipped", "automation_source_changed", "事项已变化，旧版本草稿未生成"
				break
			}
		}
		var id string
		hash := plan.hash
		if hash == "" {
			hash = sha256Hex(data)
		}
		source := in.Source
		switch in.Kind {
		case "weekly_report":
			source = "weekly:" + in.WeekStart + ":" + in.WeekEnd
		case "pilot_report":
			source = "pilot:" + in.DateFrom + ":" + in.DateTo
		case "retrospective_report":
			source = "retrospective:" + in.SprintID
		}
		err = tx.QueryRow(ctx, `INSERT INTO ai_drafts(id,project_id,kind,created_by,payload_schema_version,payload,revision,source_ref,source_revision,source_hash,generation_mode,generation_model,prompt_version,status) VALUES (gen_random_uuid(),$1::uuid,$2,$3::uuid,1,$4::json,1,$5,$6,$7,$8,$9,$10,'pending') RETURNING id::text`, project, plan.kind, author, string(data), source, in.Revision, hash, plan.mode, model, plan.promptVersion).Scan(&id)
		if err != nil {
			return AIAutomationOutcome{}, err
		}
		draft = &id
	}
	for _, usage := range calls {
		usage.ProjectID = project
		usage.UserID = author
		usage.FeatureID = feature
		usage.TaskType = plan.taskType
		usage.Model = model
		usage.WorkItemID = plan.item
		usage.SubjectID = plan.subject
		usage.DraftID = draft
		usage.PromptVersion = plan.promptVersion
		if err = writeAutomationUsage(ctx, tx, job, usage); err != nil {
			return AIAutomationOutcome{}, err
		}
	}
	return finish(outcome, code, result, draft)
}

func automationPermissionDenied(err error) bool {
	return errors.Is(err, authz.ErrPermissionDenied) || errors.Is(err, authz.ErrNotProjectMember) || errors.Is(err, authz.ErrProjectNotFound) || errors.Is(err, ErrNoItemAccess)
}

type automationDraftPlan struct {
	kind, taskType, mode, promptVersion, hash string
	item, subject                             *string
	attempts, maxTokens                       int
	messages                                  []ai.Message
	validate                                  func(string) ([]byte, error)
}

func prepareAutomationRefinement(ctx context.Context, tx pgx.Tx, p authz.Principal, project string, in automationJobInput) (automationDraftPlan, error) {
	kind, id, ok := strings.Cut(in.Source, ":")
	if !ok || kind != "work_item" || !automationUUID(id) || in.Revision == nil {
		return automationDraftPlan{}, errors.New("automation_source_invalid")
	}
	item, err := scanWorkItemRow(tx.QueryRow(ctx, workItemSelect+` WHERE w.id=$1::uuid AND w.project_id=$2::uuid AND w.revision=$3`, id, project, *in.Revision))
	if err == pgx.ErrNoRows {
		return automationDraftPlan{}, nil
	}
	if err != nil {
		return automationDraftPlan{}, err
	}
	if err = EnsureWorkItemAccess(ctx, tx, p.UserID, p.IsAdmin, item, authz.ActionView); err != nil {
		return automationDraftPlan{}, err
	}
	snapshot, err := refinementSnapshot(item)
	if err != nil {
		return automationDraftPlan{}, err
	}
	hash, err := snapshotHash(snapshot)
	if err != nil {
		return automationDraftPlan{}, err
	}
	return automationDraftPlan{kind: AIDraftKindRequirementRefinement, taskType: AIDraftKindRequirementRefinement, mode: RefinementGenerationMode, promptVersion: RefinementPromptVersion, hash: hash, item: &id, subject: &id, attempts: 1, maxTokens: defaultRefinementMaxTokens, messages: refinementMessages(snapshot), validate: func(content string) ([]byte, error) {
		parsed, err := ai.ParseJSONObject(content)
		if err != nil {
			return nil, err
		}
		if err = ai.ValidateRefinementSuggestions(parsed); err != nil {
			return nil, err
		}
		return refinementPayload(parsed, snapshot)
	}}, nil
}

func reserveAutomationBudget(ctx context.Context, tx pgx.Tx, project, feature string, messages []ai.Message, maxTokens int, model string) (*BudgetReservation, error) {
	var raw []byte
	if err := tx.QueryRow(ctx, `SELECT ai_settings FROM projects WHERE id=$1::uuid FOR UPDATE`, project).Scan(&raw); err != nil {
		return nil, err
	}
	settings := decodeAISettings(raw)
	if !settings.featureEnabled(feature) {
		return nil, &ai.Error{Code: ai.CodeFeatureDisabled, Message: "该项目已关闭此 AI 功能"}
	}
	if settings.MonthlyTokenBudget == nil && settings.MonthlyBudgetUSD == nil {
		return nil, nil
	}
	now := time.Now().UTC()
	period := time.Date(now.Year(), now.Month(), 1, 0, 0, 0, 0, time.UTC)
	limits, err := aiUsageTotals(ctx, tx, project, period)
	if err != nil {
		return nil, err
	}
	if settings.MonthlyTokenBudget != nil {
		limit := int64(math.Round(*settings.MonthlyTokenBudget))
		limits.TokenLimit = &limit
	}
	limits.USDLimit = settings.MonthlyBudgetUSD
	plan, err := ai.PlanReservation(limits, messages, maxTokens, model)
	if err != nil || plan == nil {
		return nil, err
	}
	result := BudgetReservation{Tokens: plan.Tokens, CostUSD: plan.CostUSD}
	err = tx.QueryRow(ctx, `INSERT INTO ai_budget_reservations(id,project_id,feature_id,period_start,reserved_tokens,reserved_cost_usd,status,expires_at) VALUES(gen_random_uuid(),$1::uuid,$2,$3::date,$4,$5,'reserved',$6) RETURNING id::text`, project, feature, period.Format(time.DateOnly), plan.Tokens, plan.CostUSD, now.Add(10*time.Minute)).Scan(&result.ID)
	return &result, err
}

func settleAutomationBudget(ctx context.Context, tx pgx.Tx, reservation *BudgetReservation, usage AIUsageInput, failed bool) error {
	if reservation == nil {
		return nil
	}
	if failed && usage.TotalTokens == nil && usage.CostUSD == nil {
		_, err := tx.Exec(ctx, `UPDATE ai_budget_reservations SET status='released',updated_at=now() WHERE id=$1::uuid`, reservation.ID)
		return err
	}
	tokens := reservation.Tokens
	if usage.TotalTokens != nil {
		tokens = *usage.TotalTokens
	}
	_, err := tx.Exec(ctx, `UPDATE ai_budget_reservations SET status='settled',settled_tokens=$2,settled_cost_usd=$3,updated_at=now() WHERE id=$1::uuid`, reservation.ID, tokens, usage.CostUSD)
	return err
}

func writeAutomationUsage(ctx context.Context, tx pgx.Tx, job string, usage AIUsageInput) error {
	_, err := tx.Exec(ctx, `INSERT INTO ai_usage_records(id,call_id,project_id,user_id,task_type,feature_id,budget_reservation_id,subject_id,work_item_id,draft_id,job_id,provider,model,prompt_version,prompt_tokens,completion_tokens,total_tokens,latency_ms,pricing_version,cost_usd,measurement_status,allocation_status,outcome_status,provider_request_id) VALUES(gen_random_uuid(),$1,$2::uuid,$3::uuid,$4,$5,$6::uuid,$7,$8::uuid,$9::uuid,$10::uuid,$11,$12,$13,$14,$15,$16,$17,'2026-q1',$18,$19,'allocated',$20,$21)`, newCallID(), usage.ProjectID, usage.UserID, usage.TaskType, usage.FeatureID, usage.BudgetReservationID, usage.SubjectID, usage.WorkItemID, usage.DraftID, job, usage.Provider, usage.Model, usage.PromptVersion, usage.PromptTokens, usage.CompletionTokens, usage.TotalTokens, usage.LatencyMS, usage.CostUSD, usage.MeasurementStatus, usage.OutcomeStatus, usage.ProviderRequestID)
	if err != nil {
		return fmt.Errorf("record automation usage: %w", err)
	}
	return nil
}
