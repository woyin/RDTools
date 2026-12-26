package execution

import (
	"context"
	"encoding/json"
	"errors"
	"regexp"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/config"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterProjectReportDraftHandler enables the project report draft worker.
func RegisterProjectReportDraftHandler(handlers map[HandlerKey]JobHandler, db *store.Store, settings config.AISettings) {
	handlers[HandlerKey{Action: store.ProjectReportDraftAction}] = projectReportDraftHandler{db: db, settings: settings}
}

type projectReportDraftHandler struct {
	db       *store.Store
	settings config.AISettings
}

var reportJobUUID = regexp.MustCompile(`(?i)^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$`)

// Validate checks the report draft action and its project and user bindings.
func (h projectReportDraftHandler) Validate(job Job) error {
	var p store.ProjectReportDraftJob
	invalid := &Failure{Code: "invalid_report_draft_payload"}
	if json.Unmarshal(job.Payload, &p) != nil || p.Kind != store.ProjectReportDraftAction || p.ProjectID != job.ProjectID || !reportJobUUID.MatchString(p.UserID) {
		return invalid
	}
	switch p.ReportType {
	case "daily", "weekly":
		from, fromErr := time.Parse(time.DateOnly, p.DateFrom)
		to, toErr := time.Parse(time.DateOnly, p.DateTo)
		if fromErr != nil || toErr != nil || to.Before(from) || p.SprintID != "" || (p.ReportType == "daily" && !from.Equal(to)) || (p.ReportType == "weekly" && to.Sub(from) > 6*24*time.Hour) {
			return invalid
		}
	case "retrospective":
		if !reportJobUUID.MatchString(p.SprintID) || p.DateFrom != "" || p.DateTo != "" {
			return invalid
		}
	case "pilot":
		from, fromErr := time.Parse(time.DateOnly, p.DateFrom)
		to, toErr := time.Parse(time.DateOnly, p.DateTo)
		if fromErr != nil || toErr != nil || to.Before(from) || p.SprintID != "" || to.Sub(from) > 366*24*time.Hour {
			return invalid
		}
	default:
		return invalid
	}
	return nil
}

// Execute generates the report draft and persists its result under the job lease.
func (h projectReportDraftHandler) Execute(ctx context.Context, job Job) error {
	var request store.ProjectReportDraftJob
	if err := json.Unmarshal(job.Payload, &request); err != nil {
		return err
	}
	tx, err := h.db.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	if err := MarkRunningTx(ctx, tx, job.Lease); err != nil {
		return err
	}
	if err := tx.Commit(ctx); err != nil {
		return err
	}
	user, err := h.db.UserByID(ctx, request.UserID)
	if errors.Is(err, store.ErrNotFound) || (err == nil && !user.IsActive) {
		return h.finish(ctx, job, "report_actor_unavailable", nil)
	}
	if err != nil {
		return err
	}
	payload, source, err := h.db.ProjectReportInputs(ctx, store.Principal(user.ID, user.Role == "admin"), request)
	if err != nil {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		return h.finish(ctx, job, "report_inputs_unavailable", nil)
	}
	raw, err := json.Marshal(payload)
	if err != nil {
		return err
	}
	usage := store.AIUsageInput{ProjectID: request.ProjectID, UserID: &request.UserID, SubjectID: &job.ID, TaskType: "project_report_draft", FeatureID: "report.draft", PromptVersion: "project-report.v1"}
	systemPrompt := "生成中文项目报告。只依据输入。返回 JSON，包含 summary、highlights、risks、next_steps。每个条目包含 text 和 work_item_ids，引用输入 references 中的事项。数字必须通过占位符引用，例如 {{period.start}} 或 {{metrics.<指标路径>}}。"
	if request.ReportType == "pilot" {
		systemPrompt = "生成中文 AI 试点报告。只依据输入，综合 metrics.pilot 治理指标与 metrics.finops 成本、人工投入、返工与收益四段。返回 JSON，包含 summary、highlights、risks、next_steps。每个条目包含 text 和 work_item_ids，引用输入 references 中的事项。数字必须通过占位符引用，例如 {{period.start}} 或 {{metrics.finops.cost_status}}；缺失值（null）不得写成零。"
	}
	messages := []ai.Message{{Role: "system", Content: systemPrompt}, {Role: "user", Content: string(raw)}}
	attempts := []map[string]any{}
	var narrative map[string]any
	for i := 1; i <= 2; i++ {
		completion, callErr := h.db.CompleteScopedAI(ctx, h.settings, usage, messages, 4096, true)
		if callErr != nil {
			if ctx.Err() != nil {
				return ctx.Err()
			}
			code := "report_generation_failed"
			var rejected *ai.Error
			if errors.As(callErr, &rejected) {
				code = rejected.Code
			}
			attempts = append(attempts, map[string]any{"attempt": i, "status": "failed", "error_code": code})
			return h.finish(ctx, job, code, attempts)
		}
		narrative, err = store.DecodeScopedAIObject(completion.Content)
		if err == nil {
			narrative, err = store.NormalizeProjectReportNarrative(payload, narrative, false)
		}
		if err == nil {
			attempts = append(attempts, map[string]any{"attempt": i, "status": "succeeded"})
			break
		}
		attempts = append(attempts, map[string]any{"attempt": i, "status": "rejected", "error_code": "report_narrative_invalid"})
		messages = append(messages, ai.Message{Role: "assistant", Content: completion.Content}, ai.Message{Role: "user", Content: "修复上次输出。仅使用有效的指标占位符，给出完整 JSON。校验结果：" + err.Error()})
	}
	if err != nil {
		return h.finish(ctx, job, "report_narrative_invalid", attempts)
	}
	payload["narrative"] = narrative
	tx, err = h.db.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	if err := EnsureLease(ctx, tx, job.Lease, true); err != nil {
		return err
	}
	model := h.settings.Providers[h.settings.DefaultProvider].Model
	draft, err := h.db.PersistProjectReportDraftTx(ctx, tx, request, payload, source, h.settings.DefaultProvider, model)
	if err != nil {
		return err
	}
	if err := reportJobCheckpoint(ctx, tx, job.ID, draft.ID, attempts); err != nil {
		return err
	}
	if err := CompleteTx(ctx, tx, job.Lease, "succeeded", "", ""); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

func reportJobCheckpoint(ctx context.Context, tx pgx.Tx, jobID, draftID string, attempts []map[string]any) error {
	if attempts == nil {
		attempts = []map[string]any{}
	}
	checkpoint := map[string]any{"attempt_count": len(attempts), "attempts": attempts}
	if draftID != "" {
		checkpoint["draft_id"] = draftID
	}
	_, err := tx.Exec(ctx, `UPDATE execution_jobs SET payload=(payload::jsonb || $2::jsonb)::json WHERE id=$1::uuid`, jobID, checkpoint)
	return err
}

func (h projectReportDraftHandler) finish(ctx context.Context, job Job, code string, attempts []map[string]any) error {
	tx, err := h.db.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	if err := CompleteTx(ctx, tx, job.Lease, "failed", code, "报告草稿生成失败"); err != nil {
		return err
	}
	if err := reportJobCheckpoint(ctx, tx, job.ID, "", attempts); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

// RecoverTx updates the report draft after job recovery within the caller’s transaction.
func (h projectReportDraftHandler) RecoverTx(ctx context.Context, tx pgx.Tx, job Job) error {
	var cancelled bool
	if err := tx.QueryRow(ctx, `SELECT cancel_requested FROM execution_jobs WHERE id=$1::uuid`, job.ID).Scan(&cancelled); err != nil {
		return err
	}
	status, code, attemptStatus := "pending", "lease_expired", "failed"
	switch {
	case cancelled:
		status, code, attemptStatus = "cancelled", "cancelled", "cancelled"
	case h.Validate(job) != nil:
		status, code = "failed", "invalid_report_draft_payload"
	case job.Attempt >= MaxAttempts:
		status, code = "failed", "retry_exhausted"
	default:
		allowed, err := retryBudget(ctx, tx, job.ID, job.ProjectID)
		if err != nil {
			return err
		}
		if !allowed {
			status, code = "failed", "retry_exhausted"
		}
	}
	if err := closeExpiredAttempt(ctx, tx, job.ID, job.Lease.Token, code, attemptStatus); err != nil {
		return err
	}
	_, err := tx.Exec(ctx, `UPDATE execution_jobs SET status=$2::text,error_code=CASE WHEN $2::text='pending' THEN NULL ELSE $3 END,error_detail=NULL,lease_owner=NULL,lease_token=NULL,lease_expires_at=NULL,available_at=clock_timestamp()+$4*interval '1 second',finished_cancel=CASE WHEN $2::text='cancelled' THEN clock_timestamp() ELSE NULL END,updated_at=now() WHERE id=$1::uuid`, job.ID, status, code, (5 * time.Second).Seconds())
	if err != nil {
		return err
	}
	return audit(ctx, tx, job.ID, "execution_recovered", map[string]any{"status": status, "code": code})
}
