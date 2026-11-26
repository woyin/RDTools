package api

import (
	"bytes"
	"encoding/csv"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"slices"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterImportExportRoutes registers work-item CSV preview, import, export and template routes under /api/v1/import-export/csv/.
func (s *Server) RegisterImportExportRoutes(mux *http.ServeMux) {
	const base = "/api/v1/import-export/csv/"
	mux.HandleFunc("POST "+base+"preview", s.csvImportPreview)
	mux.HandleFunc("POST "+base+"import", s.csvImport)
	mux.HandleFunc("GET "+base+"export", s.csvDownload)
	mux.HandleFunc("GET "+base+"template", s.csvDownload)
}

const csvMaxSize = 10 << 20

// readWorkItemCSV parses a multipart CSV upload and maps header columns to row values for preview or import.
func readWorkItemCSV(w http.ResponseWriter, r *http.Request, preview bool) (string, []string, []map[string]any, bool) {
	file, header, err := r.FormFile("file")
	if err != nil {
		writeFieldErrors(w, missingField("body", "file"))
		return "", nil, nil, false
	}
	defer file.Close()
	filename := header.Filename
	if preview && !strings.HasSuffix(filename, ".csv") && !strings.HasSuffix(filename, ".tsv") {
		writeDetail(w, 400, "仅支持 CSV/TSV 文件", nil)
		return "", nil, nil, false
	}
	raw, err := io.ReadAll(io.LimitReader(file, csvMaxSize+1))
	if err != nil || len(raw) > csvMaxSize {
		writeDetail(w, 400, "文件过大 (最大 10MB)", nil)
		return "", nil, nil, false
	}
	reader := csv.NewReader(bytes.NewReader(raw))
	reader.FieldsPerRecord = -1
	reader.LazyQuotes = true
	headers, err := reader.Read()
	if err == io.EOF && !preview {
		return filename, nil, []map[string]any{}, true
	}
	if err != nil || !utf8.Valid(raw) {
		writeDetail(w, 400, "CSV 文件为空或格式错误", nil)
		return "", nil, nil, false
	}
	rows := make([]map[string]any, 0)
	for {
		cols, err := reader.Read()
		if err == io.EOF {
			break
		}
		if err != nil {
			writeDetail(w, 400, "CSV 文件为空或格式错误", nil)
			return "", nil, nil, false
		}
		row := make(map[string]any, len(headers))
		for i, key := range headers {
			if i < len(cols) {
				row[key] = cols[i]
			} else {
				row[key] = nil
			}
		}
		if len(cols) > len(headers) {
			row["null"] = cols[len(headers):]
		}
		rows = append(rows, row)
	}
	return filename, headers, rows, true
}

func parseCSVForm(w http.ResponseWriter, r *http.Request) bool {
	r.Body = http.MaxBytesReader(w, r.Body, csvMaxSize+(1<<20))
	if err := r.ParseMultipartForm(1 << 20); err != nil {
		if _, ok := err.(*http.MaxBytesError); ok {
			writeDetail(w, 400, "文件过大 (最大 10MB)", nil)
		} else {
			writeFieldErrors(w, missingField("body", "file"))
		}
		return false
	}
	return true
}

func (s *Server) csvImportPreview(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.projectCRUDUser(w, r); !ok {
		return
	}
	if !parseCSVForm(w, r) {
		return
	}
	defer r.MultipartForm.RemoveAll()
	name, headers, rows, ok := readWorkItemCSV(w, r, true)
	if !ok {
		return
	}
	errors := make([]string, 0)
	title := false
	for _, header := range headers {
		title = title || slices.Contains([]string{"title", "标题", "name", "名称", "summary"}, strings.ToLower(strings.TrimSpace(header)))
	}
	if !title {
		errors = append(errors, "未找到标题列，请确保有一列映射到 'title'")
	}
	writeJSON(w, 200, map[string]any{"filename": name, "total_rows": len(rows), "columns": headers, "preview_rows": rows[:min(5, len(rows))], "errors": errors})
}

type csvImportRequest struct {
	Project    string            `json:"project_id"`
	Mapping    map[string]string `json:"column_mapping"`
	Type       string            `json:"default_type"`
	Status     string            `json:"default_status"`
	Priority   string            `json:"default_priority"`
	SkipHeader bool              `json:"skip_header"`
}

// csvImport authorizes CSV import for the target project and maps rows to work-item inputs before writing records.
func (s *Server) csvImport(w http.ResponseWriter, r *http.Request) {
	user, ok := s.projectCRUDUser(w, r)
	if !ok {
		return
	}
	if !parseCSVForm(w, r) {
		return
	}
	defer r.MultipartForm.RemoveAll()
	req := csvImportRequest{Type: "task", Status: "needs_triage", Priority: "medium", SkipHeader: true}
	raw := r.FormValue("request")
	if raw == "" {
		writeFieldErrors(w, missingField("body", "request"))
		return
	}
	if err := json.Unmarshal([]byte(raw), &req); err != nil {
		writeFieldErrors(w, fieldError{Type: "json_invalid", Loc: []any{}, Msg: "Invalid JSON", Input: raw})
		return
	}
	if req.Mapping == nil {
		writeFieldErrors(w, missingField("column_mapping"))
		return
	}
	project, ok := projectCRUDUUID(req.Project)
	if !ok {
		writeFieldErrors(w, uuidField([]any{"project_id"}, req.Project))
		return
	}
	ctx := r.Context()
	if err := s.store.RequireProjectPermission(ctx, principal(user), project, authz.ActionEdit); err != nil {
		s.projectCRUDError(w, err)
		return
	}
	_, _, rows, ok := readWorkItemCSV(w, r, false)
	if !ok {
		return
	}
	if len(req.Mapping) == 0 {
		writeDetail(w, 400, "请提供列映射", nil)
		return
	}
	// JSON object order determines which column wins when several target title.
	var columns []string
	var top map[string]json.RawMessage
	_ = json.Unmarshal([]byte(raw), &top)
	decoder := json.NewDecoder(bytes.NewReader(top["column_mapping"]))
	_, _ = decoder.Token()
	for decoder.More() {
		token, _ := decoder.Token()
		columns = append(columns, token.(string))
		var ignored string
		_ = decoder.Decode(&ignored)
	}
	var titleColumn string
	foundTitle := false
	for _, column := range columns {
		if req.Mapping[column] == "title" {
			titleColumn = column
			foundTitle = true
			break
		}
	}
	if !foundTitle {
		writeDetail(w, 400, "必须有 'title' 列的映射", nil)
		return
	}
	items := make([]store.CSVWorkItem, 0, len(rows))
	issues := make([]string, 0)
	for i, row := range rows {
		title, _ := row[titleColumn].(string)
		title = strings.TrimSpace(title)
		if title == "" {
			issues = append(issues, fmt.Sprintf("第 %d 行: 标题为空，已跳过", i+2))
			continue
		}
		item := store.CSVWorkItem{Title: title, Kind: "requirement", Status: "needs_triage", Priority: "medium"}
		for _, column := range columns {
			value, _ := row[column].(string)
			value = strings.TrimSpace(value)
			if value == "" {
				continue
			}
			if issue := applyCSVWorkItemField(&item, req, req.Mapping[column], value); issue != "" {
				issues = append(issues, fmt.Sprintf("第 %d 行: %s", i+2, issue))
			}
		}
		items = append(items, item)
	}
	if err := s.store.ImportCSVWorkItems(ctx, project, user.ID, items); err != nil {
		s.projectCRUDError(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"total_rows": len(rows), "created": len(items), "skipped": len(rows) - len(items), "errors": issues[:min(50, len(issues))]})
}

// applyCSVWorkItemField maps a supported CSV column to a work-item field and reports conversion errors for typed values.
func applyCSVWorkItemField(item *store.CSVWorkItem, req csvImportRequest, field, value string) string {
	switch field {
	case "type":
		item.Kind = req.Type
		if workItemTypes[value] {
			item.Kind = value
		}
	case "status":
		item.Status = req.Status
		if slices.Contains([]string{"needs_triage", "needs_review", "ready_for_planning", "in_progress", "needs_validation", "done", "closed"}, value) {
			item.Status = value
		}
	case "priority":
		item.Priority = req.Priority
		if workItemPriorities[value] {
			item.Priority = value
		}
	case "description":
		item.Description = &value
	case "acceptance_criteria":
		item.AcceptanceCriteria = &value
	case "tags":
		item.Tags = &value
	case "original_estimate", "remaining_estimate":
		number, err := strconv.ParseFloat(value, 64)
		if err != nil {
			return fmt.Sprintf("%s 值 '%s' 不是有效数字", field, value)
		}
		if field == "original_estimate" {
			item.OriginalEstimate = &number
		} else {
			item.RemainingEstimate = &number
		}
	case "due_date", "start_date":
		date, err := time.Parse("2006-01-02", value)
		if len(value) == 8 {
			date, err = time.Parse("20060102", value)
		}
		if err != nil {
			return fmt.Sprintf("%s 日期格式无效 '%s'", field, value)
		}
		formatted := date.Format("2006-01-02")
		if field == "due_date" {
			item.DueDate = &formatted
		} else {
			item.StartDate = &formatted
		}
	}
	return ""
}

// csvDownload serves a CSV template or exports work items visible in the requested project.
func (s *Server) csvDownload(w http.ResponseWriter, r *http.Request) {
	user, ok := s.projectCRUDUser(w, r)
	if !ok {
		return
	}
	query := r.URL.Query()
	raw := query.Get("project_id")
	if !query.Has("project_id") {
		writeFieldErrors(w, missingField("query", "project_id"))
		return
	}
	project, ok := projectCRUDUUID(raw)
	if !ok {
		writeFieldErrors(w, uuidField(queryLoc("project_id"), raw))
		return
	}
	template := strings.HasSuffix(r.URL.Path, "/template")
	include := true
	if !template {
		var problem *fieldError
		include, problem = readQueryBool(r, "include_custom_fields", true)
		if problem != nil {
			writeFieldErrors(w, *problem)
			return
		}
	}
	ctx := r.Context()
	if err := s.store.RequireProjectPermission(ctx, principal(user), project, authz.ActionView); err != nil {
		s.projectCRUDError(w, err)
		return
	}
	if !template && query.Has("entity_type") && query.Get("entity_type") != "work_item" {
		writeDetail(w, 400, "不支持的导出类型: "+query.Get("entity_type"), nil)
		return
	}
	var custom []store.CSVCustomField
	var err error
	if include {
		custom, err = s.store.CSVCustomFields(ctx, project)
		if err != nil {
			s.projectCRUDError(w, err)
			return
		}
	}
	var header []string
	var data [][]string
	filename := "import_template.csv"
	if template {
		header = []string{"title", "type", "status", "priority", "description", "acceptance_criteria", "start_date", "due_date", "original_estimate", "remaining_estimate", "tags"}
		row := []string{"示例工作项", "task", "needs_triage", "medium", "这是一个示例描述", "验收标准示例", "2026-07-01", "2026-07-15", "8.0", "8.0", "example,template"}
		for _, field := range custom {
			header = append(header, "custom:"+field.Key)
			row = append(row, "")
		}
		data = [][]string{row}
	} else {
		filename = "work_items_" + project + "_" + time.Now().Format("20060102") + ".csv"
		header = []string{"ID", "Title", "Type", "Status", "Priority", "Description", "Acceptance Criteria", "Start Date", "Due Date", "Original Estimate", "Remaining Estimate", "Completion %", "Tags", "Created At", "Updated At"}
		for _, field := range custom {
			header = append(header, field.Name)
		}
		data, err = s.store.ExportCSVWorkItems(ctx, project, custom)
		if err != nil {
			s.projectCRUDError(w, err)
			return
		}
	}
	w.Header().Set("Content-Type", "text/csv; charset=utf-8")
	w.Header().Set("Content-Disposition", `attachment; filename="`+filename+`"`)
	writer := csv.NewWriter(w)
	writer.UseCRLF = true
	_ = writer.Write(header)
	_ = writer.WriteAll(data)
}
