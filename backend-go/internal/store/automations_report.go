package store

import (
	"context"
	"encoding/json"
	"fmt"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

var automationReportPlaceholder = regexp.MustCompile(`\{\{([^{}]*)\}\}`)
var automationReportPlaceholderKey = regexp.MustCompile(`^[a-z0-9_]+(\.[a-z0-9_]+)*$`)
var automationReportNumber = regexp.MustCompile(`[0-9０-９]|[〇零一二三四五六七八九十百千万亿两]{2,}|[〇零一二三四五六七八九十百千万亿两](种|类|条|个|项|次|位|名|张|台|件|天|周|月|年|点|倍|小时|分钟|秒|元|处)`)
var automationReportIdiom = regexp.MustCompile(`两(种|类|条)`)

func (s *Store) prepareAutomationWeeklyReport(ctx context.Context, tx pgx.Tx, p authz.Principal, project string, in automationJobInput) (automationDraftPlan, error) {
	var plan automationDraftPlan
	from, err := time.Parse(time.DateOnly, in.WeekStart)
	if err != nil {
		return plan, err
	}
	to, err := time.Parse(time.DateOnly, in.WeekEnd)
	if err != nil {
		return plan, err
	}
	if in.Source != "weekly_report:"+in.WeekStart+":"+in.WeekEnd || to.Before(from) {
		return plan, fmt.Errorf("invalid weekly automation source %q", in.Source)
	}
	asOf := time.Now()
	metrics, err := s.ReportsManagement(ctx, p, project, from, to, asOf)
	if err != nil {
		return plan, err
	}
	references, ids, err := automationReportReferences(ctx, tx, p, project)
	if err != nil {
		return plan, err
	}
	events, err := automationReportActivity(ctx, tx, project, ids, from, to)
	if err != nil {
		return plan, err
	}
	metrics["activity_events"] = events
	values := map[string]any{"period.start": in.WeekStart, "period.end": in.WeekEnd, "period.as_of": asOf.Format(time.DateOnly), "period.report_type": "weekly"}
	normalized, err := json.Marshal(metrics)
	if err != nil {
		return plan, err
	}
	var structured map[string]any
	if err = json.Unmarshal(normalized, &structured); err != nil {
		return plan, err
	}
	automationReportPlaceholders("metrics", structured, values, 0)
	keys := make([]string, 0, len(values))
	for key := range values {
		keys = append(keys, key)
	}
	slices.Sort(keys)
	citations := make([]map[string]any, 0, min(20, len(references)))
	for _, ref := range references[:min(20, len(references))] {
		title, _ := ref["title"].(string)
		citations = append(citations, map[string]any{"id": ref["id"], "label": automationReportNumber.ReplaceAllString(title, " "), "type": ref["type"], "status": ref["status"]})
	}
	prompt, err := json.Marshal(map[string]any{"task": "生成中文项目周报。引用指标必须使用 {{key}} 占位符。禁止在叙述中写未经核实的数字。每条结论须引用一个或多个提供的事项 ID。只输出 JSON。", "placeholder_keys": keys, "references": citations, "output_schema": map[string]any{"summary": "text", "highlights": []any{map[string]any{"text": "text", "work_item_ids": []string{"id"}}}, "risks": []any{}, "next_steps": []any{}}})
	if err != nil {
		return plan, err
	}
	subject := in.Source
	return automationDraftPlan{kind: "project_report", taskType: "project_report_weekly", mode: "live", promptVersion: "project-report.v1", subject: &subject, attempts: 2, maxTokens: 4096, messages: []ai.Message{{Role: "user", Content: string(prompt)}}, validate: func(content string) ([]byte, error) {
		raw, err := ai.ParseJSONObject(content)
		if err != nil {
			return nil, err
		}
		narrative, err := normalizeAutomationReport(raw, values, ids)
		if err != nil {
			return nil, err
		}
		payload := map[string]any{"report_type": "weekly", "date_from": in.WeekStart, "date_to": in.WeekEnd, "as_of": asOf.Format(time.DateOnly), "metrics": metrics, "narrative": narrative, "references": references}
		rawPayload, _, err := approvalManifestHash(payload)
		return []byte(rawPayload), err
	}}, nil
}

func automationReportReferences(ctx context.Context, q Querier, p authz.Principal, project string) ([]map[string]any, []string, error) {
	query := `SELECT w.id::text,CASE WHEN w.number IS NOT NULL THEN pr.key||'-'||w.number::text END,w.title,w.type,w.status,w.priority,w.owner_id::text,w.due_date::text,w.story_points,w.description FROM work_items w JOIN projects pr ON pr.id=w.project_id WHERE w.project_id=$1::uuid`
	args := []any{project}
	if !p.IsAdmin {
		query += ` AND ` + authz.VisibilityClause("$2")
		args = append(args, p.UserID)
	}
	rows, err := q.Query(ctx, query+` ORDER BY w.updated_at DESC,w.created_at DESC,w.id LIMIT 200`, args...)
	if err != nil {
		return nil, nil, err
	}
	defer rows.Close()
	result := []map[string]any{}
	ids := []string{}
	for rows.Next() {
		var id, title, kind, status, priority string
		var key, owner, due, description *string
		var points *float64
		if err = rows.Scan(&id, &key, &title, &kind, &status, &priority, &owner, &due, &points, &description); err != nil {
			return nil, nil, err
		}
		result = append(result, map[string]any{"id": id, "key": key, "title": title, "type": kind, "status": status, "priority": priority, "owner_id": owner, "due_date": due, "story_points": points, "description": description})
		ids = append(ids, id)
	}
	return result, ids, rows.Err()
}

func automationReportActivity(ctx context.Context, q Querier, project string, ids []string, from, to time.Time) ([]map[string]any, error) {
	rows, err := q.Query(ctx, `SELECT a.entity_id::text,a.action,a.entity_title,coalesce(nullif(u.full_name,''),u.username),a.created_at FROM activity_logs a LEFT JOIN users u ON u.id=a.user_id WHERE a.project_id=$1::uuid AND a.entity_type='work_item' AND a.entity_id::text=ANY($2::text[]) AND a.created_at >= $3 AND a.created_at < $4 ORDER BY a.created_at DESC,a.id DESC LIMIT 200`, project, ids, from, to.AddDate(0, 0, 1))
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []map[string]any{}
	for rows.Next() {
		var id, action string
		var title, actor *string
		var at time.Time
		if err = rows.Scan(&id, &action, &title, &actor, &at); err != nil {
			return nil, err
		}
		result = append(result, map[string]any{"work_item_id": id, "action": action, "title": title, "actor": actor, "occurred_at": approvalTime(at)})
	}
	return result, rows.Err()
}

func automationReportPlaceholders(prefix string, value any, results map[string]any, depth int) {
	if depth > 4 || len(results) >= 200 {
		return
	}
	switch v := value.(type) {
	case map[string]any:
		keys := make([]string, 0, len(v))
		for key := range v {
			keys = append(keys, key)
		}
		slices.Sort(keys)
		for _, key := range keys {
			switch key {
			case "project_id", "date_from", "date_to", "as_of", "activity_events", "sprint_history", "warnings":
				continue
			}
			automationReportPlaceholders(prefix+"."+key, v[key], results, depth+1)
		}
	case bool, float64, string:
		if automationReportPlaceholderKey.MatchString(prefix) {
			results[prefix] = v
		}
	}
}

// normalizeAutomationReport validates generated weekly report sections and their references against the captured inputs.
func normalizeAutomationReport(raw, values map[string]any, ids []string) (map[string]any, error) {
	used := map[string]map[string]string{}
	summary, summaryRender, err := automationReportRenderText(raw["summary"], "summary", values, used)
	if err != nil {
		return nil, err
	}
	rendered := map[string]any{"summary": summaryRender}
	output := map[string]any{"summary": summary, "rendered": rendered, "placeholders": used}
	for _, section := range []string{"highlights", "risks", "next_steps"} {
		items, renderedItems, err := automationReportSection(section, raw, values, ids, used)
		if err != nil {
			return nil, err
		}
		output[section], rendered[section] = items, renderedItems
	}
	return output, nil
}

// automationReportSection renders up to fifty entries of one narrative section and keeps only the known item references.
func automationReportSection(section string, raw, values map[string]any, ids []string, used map[string]map[string]string) ([]map[string]any, []map[string]any, error) {
	items, renderedItems := []map[string]any{}, []map[string]any{}
	value, present := raw[section]
	if !present {
		return items, renderedItems, nil
	}
	entries, ok := value.([]any)
	if !ok {
		return nil, nil, fmt.Errorf("%s 必须是列表", section)
	}
	for i, entry := range entries[:min(50, len(entries))] {
		item, ok := entry.(map[string]any)
		if !ok {
			continue
		}
		text, parsed, err := automationReportRenderText(item["text"], fmt.Sprintf("%s[%d].text", section, i), values, used)
		if err != nil {
			return nil, nil, err
		}
		filtered := automationReportItemIDs(item["work_item_ids"], ids)
		if len(filtered) == 0 {
			continue
		}
		items = append(items, map[string]any{"text": text, "work_item_ids": filtered})
		renderedItems = append(renderedItems, map[string]any{"text": parsed, "work_item_ids": filtered})
	}
	return items, renderedItems, nil
}

// automationReportItemIDs keeps the known work item ids of one entry once each, in input order.
func automationReportItemIDs(value any, ids []string) []string {
	refs, _ := value.([]any)
	filtered := []string{}
	for _, v := range refs {
		if id, ok := v.(string); ok && slices.Contains(ids, id) && !slices.Contains(filtered, id) {
			filtered = append(filtered, id)
		}
	}
	return filtered
}

// automationReportRenderText validates one narrative text and resolves its metric placeholders.
func automationReportRenderText(value any, field string, values map[string]any, used map[string]map[string]string) (string, string, error) {
	text, ok := value.(string)
	text = strings.TrimSpace(text)
	if !ok || text == "" || utf8.RuneCountInString(text) > 5000 {
		return "", "", fmt.Errorf("%s 必须是非空文本", field)
	}
	residual := automationReportPlaceholder.ReplaceAllString(text, " ")
	if strings.Contains(residual, "{{") || strings.Contains(residual, "}}") {
		return "", "", fmt.Errorf("%s 包含无法解析的占位符", field)
	}
	if automationReportNumber.MatchString(automationReportIdiom.ReplaceAllString(residual, " ")) {
		return "", "", fmt.Errorf("%s 包含未经核实的数字", field)
	}
	var invalid string
	rendered := automationReportPlaceholder.ReplaceAllStringFunc(text, func(token string) string {
		key := strings.TrimSpace(token[2 : len(token)-2])
		v, ok := values[key]
		if !ok || !automationReportPlaceholderKey.MatchString(key) {
			invalid = token
			return token
		}
		result := automationReportPlaceholderValue(v)
		used[key] = map[string]string{"value": result, "source": key}
		return result
	})
	if invalid != "" {
		return "", "", fmt.Errorf("%s 引用了未知的指标占位符 %s", field, invalid)
	}
	return text, rendered, nil
}

// automationReportPlaceholderValue formats one metric value for the rendered narrative text.
func automationReportPlaceholderValue(v any) string {
	result := fmt.Sprint(v)
	switch metric := v.(type) {
	case bool:
		result = "否"
		if metric {
			result = "是"
		}
	case float64:
		result = strconv.FormatFloat(metric, 'g', 6, 64)
	}
	return result
}

// prepareAutomationPilotReport builds the E26 AI pilot report draft plan from
// the trailing pilot window; the metrics carry the governance summary plus the
// E25 FinOps cost / labour / rework / benefit segment.
func (s *Store) prepareAutomationPilotReport(ctx context.Context, tx pgx.Tx, p authz.Principal, project string, in automationJobInput) (automationDraftPlan, error) {
	job := ProjectReportDraftJob{ReportType: "pilot", ProjectID: project, DateFrom: in.DateFrom, DateTo: in.DateTo}
	from, to, err := job.ResolvePeriod(ctx, tx)
	if err != nil {
		return automationDraftPlan{}, err
	}
	fromText, toText := from.Format(time.DateOnly), to.Format(time.DateOnly)
	expected := "pilot_report:" + fromText + ":" + toText
	return s.prepareAutomationProjectReport(ctx, tx, p, project, "pilot", fromText, toText, "", expected, in)
}

// prepareAutomationRetrospectiveReport builds the E26 sprint retrospective
// report draft plan for a closed sprint.
func (s *Store) prepareAutomationRetrospectiveReport(ctx context.Context, tx pgx.Tx, p authz.Principal, project string, in automationJobInput) (automationDraftPlan, error) {
	if !automationUUID(in.SprintID) {
		return automationDraftPlan{}, fmt.Errorf("invalid retrospective sprint %q", in.SprintID)
	}
	job := ProjectReportDraftJob{ReportType: "retrospective", ProjectID: project, SprintID: in.SprintID}
	from, to, err := job.ResolvePeriod(ctx, tx)
	if err != nil {
		return automationDraftPlan{}, err
	}
	expected := "sprint_closed:" + in.SprintID
	return s.prepareAutomationProjectReport(ctx, tx, p, project, "retrospective", from.Format(time.DateOnly), to.Format(time.DateOnly), in.SprintID, expected, in)
}

// prepareAutomationProjectReport captures the same report inputs as the manual
// report draft job and validates the generated narrative against them.
func (s *Store) prepareAutomationProjectReport(ctx context.Context, tx pgx.Tx, p authz.Principal, project, reportType, from, to, sprintID, expectedSource string, in automationJobInput) (automationDraftPlan, error) {
	var plan automationDraftPlan
	if in.Source != expectedSource {
		return plan, fmt.Errorf("invalid %s automation source %q", reportType, in.Source)
	}
	job := ProjectReportDraftJob{Kind: ProjectReportDraftAction, ProjectID: project, UserID: p.UserID, ReportType: reportType, SprintID: sprintID}
	if reportType != "retrospective" {
		job.DateFrom, job.DateTo = from, to
	}
	payload, _, err := s.ProjectReportInputs(ctx, p, job)
	if err != nil {
		return plan, err
	}
	metrics, _ := payload["metrics"].(map[string]any)
	if metrics == nil {
		metrics = map[string]any{}
	}
	references := []map[string]any{}
	ids := []string{}
	if refs, ok := payload["references"].([]any); ok {
		for _, entry := range refs {
			row, ok := entry.(map[string]any)
			if !ok {
				continue
			}
			references = append(references, row)
			if id, ok := row["id"].(string); ok {
				ids = append(ids, id)
			}
		}
	}
	asOf, _ := payload["as_of"].(string)
	dateFrom, _ := payload["date_from"].(string)
	dateTo, _ := payload["date_to"].(string)
	values := map[string]any{"period.start": dateFrom, "period.end": dateTo, "period.as_of": asOf, "period.report_type": reportType}
	automationReportPlaceholders("metrics", metrics, values, 0)
	keys := make([]string, 0, len(values))
	for key := range values {
		keys = append(keys, key)
	}
	slices.Sort(keys)
	citations := make([]map[string]any, 0, min(20, len(references)))
	for _, ref := range references[:min(20, len(references))] {
		title, _ := ref["title"].(string)
		citations = append(citations, map[string]any{"id": ref["id"], "label": automationReportNumber.ReplaceAllString(title, " "), "type": ref["type"], "status": ref["status"]})
	}
	task := "生成中文项目迭代复盘报告。引用指标必须使用 {{key}} 占位符。禁止在叙述中写未经核实的数字。每条结论须引用一个或多个提供的事项 ID。只输出 JSON。"
	if reportType == "pilot" {
		task = "生成中文 AI 试点报告。综合 metrics.pilot 治理指标与 metrics.finops 成本、人工投入、返工与收益四段；缺失值（null）不得写成零。引用指标必须使用 {{key}} 占位符。禁止在叙述中写未经核实的数字。每条结论须引用一个或多个提供的事项 ID。只输出 JSON。"
	}
	prompt, err := json.Marshal(map[string]any{"task": task, "placeholder_keys": keys, "references": citations, "output_schema": map[string]any{"summary": "text", "highlights": []any{map[string]any{"text": "text", "work_item_ids": []string{"id"}}}, "risks": []any{}, "next_steps": []any{}}})
	if err != nil {
		return plan, err
	}
	subject := in.Source
	return automationDraftPlan{kind: "project_report", taskType: "project_report_" + reportType, mode: "live", promptVersion: "project-report.v1", subject: &subject, attempts: 2, maxTokens: 4096, messages: []ai.Message{{Role: "user", Content: string(prompt)}}, validate: func(content string) ([]byte, error) {
		raw, err := ai.ParseJSONObject(content)
		if err != nil {
			return nil, err
		}
		narrative, err := normalizeAutomationReport(raw, values, ids)
		if err != nil {
			return nil, err
		}
		out := map[string]any{"report_type": reportType, "date_from": dateFrom, "date_to": dateTo, "as_of": asOf, "metrics": metrics, "narrative": narrative, "references": references}
		rawPayload, _, err := approvalManifestHash(out)
		return []byte(rawPayload), err
	}}, nil
}
