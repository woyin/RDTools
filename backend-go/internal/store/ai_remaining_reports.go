package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

const ProjectReportDraftAction = "project_report_draft"

// ProjectReportDraftJob identifies the requester, project, and reporting period for an asynchronous draft.
type ProjectReportDraftJob struct {
	Kind       string `json:"kind"`
	ProjectID  string `json:"project_id"`
	UserID     string `json:"user_id"`
	ReportType string `json:"report_type"`
	DateFrom   string `json:"date_from,omitempty"`
	DateTo     string `json:"date_to,omitempty"`
	SprintID   string `json:"sprint_id,omitempty"`
}

// ResolvePeriod resolves the sprint or validates the calendar dates for the requested report type.
func (j ProjectReportDraftJob) ResolvePeriod(ctx context.Context, q Querier) (time.Time, time.Time, error) {
	if j.ReportType == "pilot" {
		// AI pilot reports default to the trailing 30-day window; explicit dates
		// may widen the window up to a year.
		to := time.Now().UTC().Truncate(24 * time.Hour)
		from := to.AddDate(0, 0, -29)
		if j.SprintID != "" {
			return time.Time{}, time.Time{}, aiRefusal(422, "AI 试点报告不接受迭代参数")
		}
		if j.DateFrom != "" || j.DateTo != "" {
			parsedFrom, fromErr := time.Parse(time.DateOnly, j.DateFrom)
			parsedTo, toErr := time.Parse(time.DateOnly, j.DateTo)
			if fromErr != nil || toErr != nil || parsedTo.Before(parsedFrom) || parsedTo.Sub(parsedFrom) > 366*24*time.Hour {
				return time.Time{}, time.Time{}, aiRefusal(422, "AI 试点报告日期区间无效")
			}
			return parsedFrom, parsedTo, nil
		}
		return from, to, nil
	}
	if j.ReportType == "retrospective" {
		var from, to *time.Time
		err := q.QueryRow(ctx, `SELECT start_date,end_date FROM sprints WHERE id=$1::uuid AND project_id=$2::uuid`, j.SprintID, j.ProjectID).Scan(&from, &to)
		if errors.Is(err, pgx.ErrNoRows) {
			return time.Time{}, time.Time{}, aiRefusal(404, "项目迭代不存在")
		}
		if err != nil {
			return time.Time{}, time.Time{}, err
		}
		if from == nil || to == nil {
			return time.Time{}, time.Time{}, aiRefusal(422, "迭代回顾需要迭代开始和结束日期")
		}
		return *from, *to, nil
	}
	from, fromErr := time.Parse(time.DateOnly, j.DateFrom)
	to, toErr := time.Parse(time.DateOnly, j.DateTo)
	if fromErr != nil || toErr != nil || to.Before(from) || j.SprintID != "" || (j.ReportType == "daily" && !from.Equal(to)) || (j.ReportType == "weekly" && to.Sub(from) > 6*24*time.Hour) || (j.ReportType != "daily" && j.ReportType != "weekly") {
		return time.Time{}, time.Time{}, aiRefusal(422, "报告类型或日期区间无效")
	}
	return from, to, nil
}

// EnqueueProjectReportDraft checks the feature and period before creating a report generation job.
func (s *Store) EnqueueProjectReportDraft(ctx context.Context, j ProjectReportDraftJob) (map[string]any, error) {
	if err := s.EnsureAICoreFeature(ctx, j.ProjectID, "report.draft"); err != nil {
		return nil, err
	}
	from, to, err := j.ResolvePeriod(ctx, s.pool)
	if err != nil {
		return nil, err
	}
	if j.ReportType != "retrospective" {
		// Normalise the resolved window so the worker and the draft inputs agree
		// on the exact calendar dates (pilot may have defaulted them).
		j.DateFrom = from.Format(time.DateOnly)
		j.DateTo = to.Format(time.DateOnly)
	}
	j.Kind = ProjectReportDraftAction
	var id string
	err = s.pool.QueryRow(ctx, `INSERT INTO execution_jobs (id,project_id,action,payload,lineage_status,status,cancel_requested,attempt_count) VALUES(gen_random_uuid(),$1::uuid,$2,$3::json,'system','pending',false,0) RETURNING id::text`, j.ProjectID, ProjectReportDraftAction, j).Scan(&id)
	if err != nil {
		return nil, err
	}
	return s.ProjectReportDraftTask(ctx, j.ProjectID, id, false)
}

// ProjectReportDraftTask reads a project report job and can request cancellation in a transaction.
func (s *Store) ProjectReportDraftTask(ctx context.Context, project, id string, cancel bool) (map[string]any, error) {
	var q Querier = s.pool
	var tx pgx.Tx
	var err error
	if cancel {
		tx, err = s.pool.Begin(ctx)
		if err != nil {
			return nil, err
		}
		defer tx.Rollback(ctx)
		q = tx
		_, err = tx.Exec(ctx, `UPDATE execution_jobs SET cancel_requested=true,status=CASE WHEN status='pending' THEN 'cancelled' ELSE status END,finished_cancel=CASE WHEN status='pending' THEN now() ELSE NULL END,updated_at=now() WHERE id=$1::uuid AND project_id=$2::uuid AND action=$3 AND status IN ('pending','leased','running')`, id, project, ProjectReportDraftAction)
		if err != nil {
			return nil, err
		}
	}
	var result map[string]any
	err = q.QueryRow(ctx, `SELECT json_build_object('task_id',id,'status',CASE status WHEN 'pending' THEN 'queued' WHEN 'leased' THEN 'generating' WHEN 'running' THEN 'generating' WHEN 'awaiting_approval' THEN 'generating' ELSE status END,'draft_id',payload->'draft_id','error_code',error_code,'error_detail',error_detail,'attempt_count',payload->'attempt_count','attempts',coalesce(payload->'attempts','[]'::json)) FROM execution_jobs WHERE id=$1::uuid AND project_id=$2::uuid AND action=$3`, id, project, ProjectReportDraftAction).Scan(&result)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, aiRefusal(404, "报告任务不存在")
	}
	if err != nil {
		return nil, err
	}
	if tx != nil {
		err = tx.Commit(ctx)
	}
	return result, err
}

func projectReportValues(payload map[string]any) map[string]any {
	values := map[string]any{"period.start": payload["date_from"], "period.end": payload["date_to"], "period.as_of": payload["as_of"], "period.report_type": payload["report_type"]}
	var add func(string, any, int)
	add = func(path string, value any, depth int) {
		if depth > 4 {
			return
		}
		switch v := value.(type) {
		case map[string]any:
			for key, item := range v {
				switch key {
				case "project_id", "date_from", "date_to", "as_of", "activity_events", "sprint_history", "warnings":
					continue
				}
				add(path+"."+key, item, depth+1)
			}
		case string, bool, float64:
			values[path] = v
		}
	}
	add("metrics", payload["metrics"], 0)
	return values
}

var reportPlaceholder = regexp.MustCompile(`\{\{([^{}]*)\}\}`)
var reportDigits = regexp.MustCompile(`[0-9０-９]|[零一二两三四五六七八九十百千万]+[项个条天小时周月年次成]`)

// NormalizeProjectReportNarrative resolves placeholders against the saved metrics.
func NormalizeProjectReportNarrative(payload, narrative map[string]any, edited bool) (map[string]any, error) {
	values := projectReportValues(payload)
	allowed := map[string]bool{}
	if refs, ok := payload["references"].([]any); ok {
		for _, entry := range refs {
			if row, ok := entry.(map[string]any); ok {
				if id, ok := row["id"].(string); ok {
					allowed[id] = true
				}
			}
		}
	}
	used := map[string]any{}
	invalid := func(detail string) error { return aiRefusal(422, detail) }
	render := func(raw any, maxLength int) (string, string, error) {
		return projectReportRenderText(raw, maxLength, values, used)
	}
	text, content, err := render(narrative["summary"], 5000)
	if err != nil {
		return nil, err
	}
	rendered := map[string]any{"summary": content}
	output := map[string]any{"summary": text, "rendered": rendered, "placeholders": used}
	for _, section := range []string{"highlights", "risks", "next_steps"} {
		raw, ok := narrative[section].([]any)
		if (!ok && !edited) || len(raw) > 50 {
			return nil, invalid("报告章节无效")
		}
		entries, renderedEntries := []any{}, []any{}
		for _, entry := range raw {
			row, ok := entry.(map[string]any)
			if !ok {
				return nil, invalid("报告条目无效")
			}
			text, content, err := render(row["text"], 2000)
			if err != nil {
				return nil, err
			}
			refs, _ := row["work_item_ids"].([]any)
			if len(refs) > 20 {
				return nil, invalid("报告引用过多")
			}
			ids := []string{}
			seen := map[string]bool{}
			for _, ref := range refs {
				id, _ := ref.(string)
				if edited && (!allowed[id] || seen[id]) {
					return nil, invalid("报告引用未知事项")
				}
				if allowed[id] && !seen[id] {
					ids = append(ids, id)
					seen[id] = true
				}
			}
			if len(ids) == 0 {
				if edited {
					return nil, invalid("每条报告结论都必须引用事项")
				}
				continue
			}
			entries = append(entries, map[string]any{"text": text, "work_item_ids": ids})
			renderedEntries = append(renderedEntries, map[string]any{"text": content, "work_item_ids": ids})
		}
		output[section], rendered[section] = entries, renderedEntries
	}
	return output, nil
}

// ProjectReportInputs checks project view permission and captures metrics and visible item references for the report.
func (s *Store) ProjectReportInputs(ctx context.Context, p authz.Principal, j ProjectReportDraftJob) (map[string]any, string, error) {
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, &j.ProjectID, authz.ResourceProjects, authz.ActionView); err != nil {
		return nil, "", err
	}
	if err := s.ensureOrgProject(ctx, p, j.ProjectID); err != nil {
		return nil, "", err
	}
	from, to, err := j.ResolvePeriod(ctx, s.pool)
	if err != nil {
		return nil, "", err
	}
	asOf := time.Now().UTC().Truncate(24 * time.Hour)
	metrics, err := s.ReportsManagement(ctx, p, j.ProjectID, from, to, asOf)
	if err != nil {
		return nil, "", err
	}
	windowDays := int(to.Sub(from).Hours()/24) + 1
	canFinOps, err := s.CanViewAIFinOps(ctx, p, j.ProjectID)
	if err != nil {
		return nil, "", err
	}
	if canFinOps {
		finops, err := s.GetProjectAIFinOpsReport(ctx, p, j.ProjectID, windowDays)
		if err != nil {
			return nil, "", err
		}
		metrics["finops"] = finops
	}
	if j.ReportType == "pilot" {
		pilot, err := s.BuildAIGovernancePilotReport(ctx, p, j.ProjectID, windowDays)
		if err != nil {
			return nil, "", err
		}
		metrics["pilot"] = pilot
	}
	items, err := s.projectCRUDItems(ctx, p, j.ProjectID)
	if err != nil {
		return nil, "", err
	}
	refs := []any{}
	for _, item := range items[:min(len(items), 20)] {
		refs = append(refs, map[string]any{"id": item.ID, "key": item.Key, "title": item.Title, "status": item.Status})
	}
	ids := make([]string, 0, len(items))
	for _, item := range items {
		ids = append(ids, item.ID)
	}
	rows, err := s.pool.Query(ctx, `SELECT json_build_object('work_item_id',a.entity_id,'action',a.action,'title',a.entity_title,'actor',coalesce(nullif(u.full_name,''),u.username),'occurred_at',a.created_at) FROM activity_logs a LEFT JOIN users u ON u.id=a.user_id WHERE a.project_id=$1::uuid AND a.entity_type='work_item' AND a.entity_id=ANY($2::uuid[]) AND a.created_at >= $3 AND a.created_at < $4 ORDER BY a.created_at DESC,a.id DESC LIMIT 200`, j.ProjectID, ids, from, to.AddDate(0, 0, 1))
	if err != nil {
		return nil, "", err
	}
	activity, err := pgx.CollectRows(rows, pgx.RowTo[map[string]any])
	if err != nil {
		return nil, "", err
	}
	metrics["activity_events"] = activity
	if j.SprintID != "" {
		burndown, err := s.Burndown(ctx, j.SprintID)
		if err != nil {
			return nil, "", err
		}
		flow, err := s.CumulativeFlow(ctx, j.SprintID)
		if err != nil {
			return nil, "", err
		}
		metrics["sprint_history"] = map[string]any{"burndown": burndown, "cumulative_flow": flow}
	}
	source := j.SprintID
	if source == "" {
		source = j.ReportType + ":" + from.Format(time.DateOnly) + ":" + to.Format(time.DateOnly)
	}
	payload := map[string]any{"report_type": j.ReportType, "date_from": from.Format(time.DateOnly), "date_to": to.Format(time.DateOnly), "as_of": asOf.Format(time.DateOnly), "metrics": metrics, "references": refs}
	// Use the same JSON types when generating and when reopening the draft.
	raw, err := json.Marshal(payload)
	if err != nil {
		return nil, "", err
	}
	err = json.Unmarshal(raw, &payload)
	return payload, source, err
}

// PersistProjectReportDraftTx records the report inputs and their hash in the caller's transaction.
func (s *Store) PersistProjectReportDraftTx(ctx context.Context, tx pgx.Tx, j ProjectReportDraftJob, payload map[string]any, source, mode, model string) (RefinementDraft, error) {
	raw, err := json.Marshal(payload)
	if err != nil {
		return RefinementDraft{}, err
	}
	hash, err := snapshotHash(payload)
	if err != nil {
		return RefinementDraft{}, err
	}
	return insertCoreAIDraft(ctx, tx, RefinementDraft{ProjectID: j.ProjectID, CreatedBy: j.UserID, Kind: ProjectReportDraftKind, Payload: raw, SourceRef: &source, SourceHash: &hash, GenerationMode: &mode, GenerationModel: &model, PromptVersion: "project-report.v1"})
}

// ReviewProjectReportDraft locks a pending draft, checks edit access and revision, and validates the narrative against its captured inputs.
func (s *Store) ReviewProjectReportDraft(ctx context.Context, p authz.Principal, id string, revision int, narrative map[string]any) (RefinementDraft, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return RefinementDraft{}, err
	}
	defer tx.Rollback(ctx)
	draft, err := loadCoreDraft(ctx, tx, p, id, ProjectReportDraftKind, authz.ResourceProjects, authz.ActionEdit, true)
	if err != nil {
		return draft, err
	}
	if err := s.ensureOrgProject(ctx, p, draft.ProjectID); err != nil {
		return draft, err
	}
	if draft.Status != "pending" || draft.Revision != revision {
		return draft, aiRefusal(409, "报告草稿版本冲突或已处理")
	}
	payload, err := draftPayloadMap(draft)
	if err != nil {
		return draft, err
	}
	canFinOps, err := s.CanViewAIFinOps(ctx, p, draft.ProjectID)
	if err != nil {
		return draft, err
	}
	validation := payload
	if !canFinOps {
		validation = reportPayloadWithoutFinOps(payload)
	}
	payload["narrative"], err = NormalizeProjectReportNarrative(validation, narrative, true)
	if err != nil {
		return draft, err
	}
	draft, err = reviseCoreAIDraft(ctx, tx, draft, payload)
	if err != nil {
		return draft, err
	}
	if !canFinOps {
		draft.Payload = SanitizeProjectReportDraftPayload(draft.Payload)
	}
	return draft, tx.Commit(ctx)
}

// ensureReportDraftOrg resolves the draft's project and refuses it when it
// lies outside the caller's strict organization.
func (s *Store) ensureReportDraftOrg(ctx context.Context, p authz.Principal, id string) error {
	var project string
	err := s.pool.QueryRow(ctx, `SELECT project_id::text FROM ai_drafts WHERE id=$1::uuid AND kind=$2`, id, ProjectReportDraftKind).Scan(&project)
	if errors.Is(err, pgx.ErrNoRows) {
		return ErrNotFound
	}
	if err != nil {
		return err
	}
	return s.ensureOrgProject(ctx, p, project)
}

// DecideProjectReportDraft decides a report draft through the shared locked review and publication workflow.
func (s *Store) DecideProjectReportDraft(ctx context.Context, p authz.Principal, id string, input DecisionInput) (DecisionOutcome, error) {
	if err := s.ensureReportDraftOrg(ctx, p, id); err != nil {
		return DecisionOutcome{}, err
	}
	return s.decideCoreDraft(ctx, p, id, ProjectReportDraftKind, authz.ResourceProjects, authz.ActionEdit, input, s.publishCoreReport, func(context.Context, pgx.Tx, string) (string, error) { return ProjectReportDraftKind, nil })
}

func (s *Store) publishCoreReport(ctx context.Context, tx pgx.Tx, p authz.Principal, draft RefinementDraft) ([]map[string]any, error) {
	payload, err := draftPayloadMap(draft)
	if err != nil {
		return nil, err
	}
	canFinOps, err := s.CanViewAIFinOps(ctx, p, draft.ProjectID)
	if err != nil {
		return nil, err
	}
	narrative, _ := payload["narrative"].(map[string]any)
	validation := payload
	if !canFinOps {
		validation = reportPayloadWithoutFinOps(payload)
	}
	narrative, err = NormalizeProjectReportNarrative(validation, narrative, true)
	if err != nil {
		return nil, err
	}
	if !canFinOps {
		if metrics, ok := payload["metrics"].(map[string]any); ok {
			StripFinOpsMetrics(metrics)
		}
	}
	var id string
	err = tx.QueryRow(ctx, `INSERT INTO project_reports (id,project_id,draft_id,report_type,date_from,date_to,as_of,metrics,narrative,created_by,published_by,published_at) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3,$4::text::date,$5::text::date,$6::text::date,$7::json,$8::json,$9::uuid,$10::uuid,now()) RETURNING id::text`, draft.ProjectID, draft.ID, payload["report_type"], payload["date_from"], payload["date_to"], payload["as_of"], payload["metrics"], narrative, draft.CreatedBy, p.UserID).Scan(&id)
	if err != nil {
		return nil, err
	}
	return []map[string]any{{"id": id, "kind": ProjectReportDraftKind}}, nil
}

// ListPublishedProjectReports returns published report rows for the supplied
// project. Callers without the explicit ai_finops grant receive rows with the
// financial segment removed from their metrics.
func (s *Store) ListPublishedProjectReports(ctx context.Context, p authz.Principal, project string) ([]map[string]any, error) {
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, &project, authz.ResourceProjects, authz.ActionView); err != nil {
		return nil, err
	}
	if err := s.ensureOrgProject(ctx, p, project); err != nil {
		return nil, err
	}
	canFinOps, err := s.CanViewAIFinOps(ctx, p, project)
	if err != nil {
		return nil, err
	}
	rows, err := s.pool.Query(ctx, `SELECT row_to_json(report) FROM project_reports report WHERE project_id=$1::uuid ORDER BY published_at DESC,id DESC`, project)
	if err != nil {
		return nil, err
	}
	out, err := pgx.CollectRows(rows, pgx.RowTo[map[string]any])
	if err != nil {
		return nil, err
	}
	if !canFinOps {
		for _, row := range out {
			if metrics, ok := row["metrics"].(map[string]any); ok {
				StripFinOpsMetrics(metrics)
			}
			sanitizeReportNarrativeFinOps(row)
		}
	}
	return out, nil
}

func isFinOpsMetricKey(key string) bool {
	return key == "metrics.finops" || strings.HasPrefix(key, "metrics.finops.") ||
		key == "metrics.pilot.finops" || strings.HasPrefix(key, "metrics.pilot.finops.")
}

// sanitizeReportNarrativeFinOps removes financial placeholder references and
// resolved financial values from a stored narrative so unauthorized readers
// cannot recover cost figures through the rendered text.
func sanitizeReportNarrativeFinOps(container map[string]any) {
	narrative, ok := container["narrative"].(map[string]any)
	if !ok {
		return
	}
	hadFinancial := false
	if used, ok := narrative["placeholders"].(map[string]any); ok {
		for key := range used {
			if isFinOpsMetricKey(key) {
				hadFinancial = true
				delete(used, key)
			}
		}
	}
	var scrub func(any) any
	scrub = func(value any) any {
		switch v := value.(type) {
		case string:
			return reportPlaceholder.ReplaceAllStringFunc(v, func(token string) string {
				key := strings.TrimSpace(token[2 : len(token)-2])
				if isFinOpsMetricKey(key) {
					hadFinancial = true
					return "已隐藏"
				}
				return token
			})
		case []any:
			for i := range v {
				v[i] = scrub(v[i])
			}
			return v
		case map[string]any:
			for key, item := range v {
				v[key] = scrub(item)
			}
			return v
		default:
			return value
		}
	}
	for key, value := range narrative {
		if key == "rendered" || key == "placeholders" {
			continue
		}
		narrative[key] = scrub(value)
	}
	if hadFinancial {
		delete(narrative, "rendered")
	}
}

// reportPayloadWithoutFinOps deep-copies a report payload and removes the
// financial segment so placeholders cannot resolve financial metrics for an
// unauthorized caller.
func reportPayloadWithoutFinOps(payload map[string]any) map[string]any {
	raw, err := json.Marshal(payload)
	if err != nil {
		return payload
	}
	var clone map[string]any
	if json.Unmarshal(raw, &clone) != nil {
		return payload
	}
	if metrics, ok := clone["metrics"].(map[string]any); ok {
		StripFinOpsMetrics(metrics)
	}
	return clone
}

// SanitizeProjectReportDraftPayload removes the financial segment from a
// stored project report draft payload before it is returned to a caller
// without the explicit ai_finops grant.
func SanitizeProjectReportDraftPayload(raw json.RawMessage) json.RawMessage {
	var payload map[string]any
	if json.Unmarshal(raw, &payload) != nil {
		return raw
	}
	if metrics, ok := payload["metrics"].(map[string]any); ok {
		StripFinOpsMetrics(metrics)
	}
	sanitizeReportNarrativeFinOps(payload)
	out, err := json.Marshal(payload)
	if err != nil {
		return raw
	}
	return out
}

func projectReportRenderText(raw any, maxLength int, values, used map[string]any) (string, string, error) {
	text, _ := raw.(string)
	text = strings.TrimSpace(text)
	if text == "" || utf8.RuneCountInString(text) > maxLength {
		return "", "", aiRefusal(422, "报告文本长度无效")
	}
	residual := reportPlaceholder.ReplaceAllString(text, " ")
	if strings.Contains(residual, "{{") || strings.Contains(residual, "}}") {
		return "", "", aiRefusal(422, "报告占位符无效")
	}
	if reportDigits.MatchString(residual) {
		return "", "", aiRefusal(422, "报告包含未经核实的数字")
	}
	bad := false
	rendered := reportPlaceholder.ReplaceAllStringFunc(text, func(token string) string {
		key := strings.TrimSpace(token[2 : len(token)-2])
		value, ok := values[key]
		if !ok || value == nil {
			bad = true
			return token
		}
		display := fmt.Sprint(value)
		if flag, ok := value.(bool); ok {
			display = "否"
			if flag {
				display = "是"
			}
		}
		source := map[string]string{"period.start": "报告期开始日期", "period.end": "报告期结束日期", "period.as_of": "报告生成基准日期", "period.report_type": "报告类型"}[key]
		if source == "" {
			source = "management 接口字段 " + key
		}
		used[key] = map[string]string{"value": display, "source": source}
		return display
	})
	if bad {
		return "", "", aiRefusal(422, "报告引用未知的指标占位符")
	}
	return text, rendered, nil
}
