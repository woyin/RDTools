package api

import (
	"bytes"
	"encoding/csv"
	"encoding/json"
	"fmt"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"html"
	"net/http"
	"sort"
	"strings"
	"time"
)

// RegisterReportsRoutes registers management report and document export endpoints.
func (s *Server) RegisterReportsRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/reports/projects/{project_id}/management", s.reportsManagement)
	mux.HandleFunc("GET /api/v1/reports/projects/{project_id}/management.csv", s.reportsManagement)
	mux.HandleFunc("POST /api/v1/reports/export/pdf", s.reportsExport)
	mux.HandleFunc("POST /api/v1/reports/export/excel", s.reportsExport)
}
func (s *Server) reportsManagement(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	id := r.PathValue("project_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("project_id"), id))
		return
	}
	dates := []time.Time{{}, {}, time.Now()}
	for i, key := range []string{"date_from", "date_to", "as_of"} {
		value := r.URL.Query().Get(key)
		if !r.URL.Query().Has(key) {
			if i < 2 {
				writeFieldErrors(w, missingField("query", key))
				return
			}
			continue
		}
		date, err := time.Parse(time.DateOnly, value)
		if err != nil {
			writeFieldErrors(w, fieldError{Type: "date_from_datetime_parsing", Loc: queryLoc(key), Msg: "Input should be a valid date or datetime", Input: value})
			return
		}
		dates[i] = date
	}
	result, err := s.store.ReportsManagement(r.Context(), principal(user), id, dates[0], dates[1], dates[2])
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if strings.HasSuffix(r.URL.Path, ".csv") {
		w.Header().Set("Content-Type", "text/csv; charset=utf-8")
		w.Header().Set("Content-Disposition", "attachment; filename=project-management-report.csv")
		_, _ = w.Write([]byte("\ufeff" + reportsManagementCSV(result)))
		return
	}
	writeJSON(w, 200, result)
}

// reportsManagementCSV renders a management report as CSV, including phase timing, work-item counts, and risk details.
func reportsManagementCSV(report map[string]any) string {
	var buf bytes.Buffer
	writer := csv.NewWriter(&buf)
	writer.UseCRLF = true
	add := func(values ...any) {
		row := make([]string, len(values))
		for i, v := range values {
			if v != nil {
				row[i] = fmt.Sprint(v)
			}
		}
		_ = writer.Write(row)
	}
	add("类别", "日期", "事项/人员", "指标", "值")
	hours := report["work_hours"].(map[string]any)
	for _, v := range []struct{ key, label string }{{"original_estimate_hours", "原始估算工时"}, {"remaining_estimate_hours", "剩余估算工时"}, {"actual_hours", "实际工时"}} {
		add("工时汇总", "", "项目", v.label, hours[v.key])
	}
	for _, row := range hours["daily_actual"].([]map[string]any) {
		add("每日实际工时", row["logged_date"], "", "工时", row["hours"])
	}
	for _, row := range hours["actual_by_person"].([]map[string]any) {
		add("人员实际工时", "", row["user_name"], "工时", row["hours"])
	}
	window := fmt.Sprint(report["date_from"]) + "–" + fmt.Sprint(report["date_to"])
	for _, row := range report["workload"].(map[string]any)["members"].([]map[string]any) {
		add("人员负荷", window, row["user_name"], "剩余估算负荷小时", row["planned_hours"])
		add("人员负荷", window, row["user_name"], "故事点", row["story_points"])
	}
	for _, row := range report["overdue_items"].([]map[string]any) {
		name := row["title"]
		if key, ok := row["key"].(*string); ok && key != nil {
			name = *key
		}
		add("超期事项", row["due_date"], name, "状态", row["status"])
	}
	for _, row := range report["blocked_items"].([]map[string]any) {
		blockers := strings.Join(row["blocker_titles"].([]string), "; ")
		if blockers == "" {
			blockers = fmt.Sprintf("%v 项不可见依赖", row["restricted_blocker_count"])
		}
		name := row["title"]
		if key, ok := row["key"].(*string); ok && key != nil {
			name = *key
		}
		add("阻塞事项", row["due_date"], name, "阻塞项", blockers)
	}
	for _, row := range report["milestones"].([]map[string]any) {
		add("里程碑", row["due_date"], row["name"], "事项完成/总数", fmt.Sprintf("%v/%v", row["completed_item_count"], row["item_count"]))
	}
	defects := report["defects"].(map[string]any)
	for _, group := range []struct{ key, label string }{{"by_type", "缺陷类型"}, {"by_severity", "缺陷严重度"}, {"by_resolution", "缺陷解决结果"}, {"by_status_category", "缺陷状态分类"}, {"by_priority", "缺陷优先级"}} {
		counts := defects[group.key].(map[string]int)
		keys := []string{}
		for key := range counts {
			keys = append(keys, key)
		}
		sort.Strings(keys)
		for _, key := range keys {
			add(group.label, window, key, "事项数", counts[key])
		}
	}
	for _, warning := range report["warnings"].([]string) {
		add("说明", "", "", "口径", warning)
	}
	writer.Flush()
	return buf.String()
}
func (s *Server) reportsExport(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	input := store.ReportExportInput{Title: "Report"}
	raw := readBody(r)
	var body map[string]any
	if json.Unmarshal(raw, &body) != nil {
		writeFieldErrors(w, fieldError{Type: "dict_type", Loc: []any{"body"}, Msg: "Input should be a valid dictionary", Input: nil})
		return
	}
	if _, ok := body["report_type"]; !ok {
		writeFieldErrors(w, missingField("body", "report_type"))
		return
	}
	if err := json.Unmarshal(raw, &input); err != nil {
		writeFieldErrors(w, fieldError{Type: "value_error", Loc: []any{"body"}, Msg: "Invalid report request", Input: body})
		return
	}
	for key, value := range map[string]*string{"project_id": input.ProjectID, "sprint_id": input.SprintID} {
		if value != nil && !uuidPattern.MatchString(*value) {
			writeFieldErrors(w, uuidField([]any{"body", key}, *value))
			return
		}
	}
	rows, err := s.store.ReportsExportRows(r.Context(), principal(user), input)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	filename := strings.ReplaceAll(input.Title, " ", "_") + "_report"
	if strings.HasSuffix(r.URL.Path, "/pdf") {
		var htmlBody strings.Builder
		htmlBody.WriteString("<!DOCTYPE html><html><head><meta charset=\"utf-8\"><title>" + html.EscapeString(input.Title) + "</title></head><body><h1>" + html.EscapeString(input.Title) + "</h1><table><thead><tr><th>Field</th><th>Value</th></tr></thead><tbody>")
		for _, row := range rows {
			htmlBody.WriteString("<tr><td>" + html.EscapeString(fmt.Sprint(row["field"])) + "</td><td>" + html.EscapeString(fmt.Sprint(row["value"])) + "</td></tr>")
		}
		htmlBody.WriteString("</tbody></table><footer>RDTools Report Export</footer></body></html>")
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		w.Header().Set("Content-Disposition", fmt.Sprintf("attachment; filename=%q", filename+".html"))
		_, _ = w.Write([]byte(htmlBody.String()))
		return
	}
	data, err := reportsWorkbook(input.Title, rows)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	w.Header().Set("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
	w.Header().Set("Content-Disposition", fmt.Sprintf("attachment; filename=%q", filename+".xlsx"))
	_, _ = w.Write(data)
}
