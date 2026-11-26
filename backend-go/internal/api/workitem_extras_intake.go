package api

import (
	"encoding/json"
	"net/http"
	"strings"
	"unicode/utf8"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// importWorkItemSources validates source records and passes the authenticated actor to the store for scoped import.
func (s *Server) importWorkItemSources(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	var input struct {
		Project    *string `json:"project_id"`
		Team       *string `json:"team_id"`
		Portfolio  *string `json:"portfolio_id"`
		SourceType string  `json:"source_type"`
		Items      []struct {
			Text      *string `json:"raw_text"`
			Reference *string `json:"source_reference"`
		} `json:"items"`
	}
	if json.Unmarshal(readBody(r), &input) != nil || input.Items == nil {
		writeDetail(w, 422, "导入请求格式无效", nil)
		return
	}
	for _, id := range []*string{input.Project, input.Team, input.Portfolio} {
		if id != nil && !uuidPattern.MatchString(*id) {
			writeDetail(w, 422, "导入范围 ID 无效", nil)
			return
		}
	}
	if input.SourceType == "" {
		input.SourceType = "pasted_text"
	}
	switch input.SourceType {
	case "manual", "pasted_text", "meeting_note", "chat_excerpt", "git_reference", "external_issue", "customer_feedback":
	default:
		writeDetail(w, 422, "source_type 无效", nil)
		return
	}
	drafts := []store.WorkItemSourceImport{}
	failures := []map[string]any{}
	for index, item := range input.Items {
		if item.Text == nil {
			writeDetail(w, 422, "raw_text 为必填字段", nil)
			return
		}
		raw := strings.TrimSpace(*item.Text)
		switch {
		case raw == "":
			failures = append(failures, map[string]any{"index": index, "raw_text": *item.Text, "reason": "内容为空"})
		case utf8.RuneCountInString(raw) > 5000:
			failures = append(failures, map[string]any{"index": index, "raw_text": string([]rune(*item.Text)[:120]), "reason": "内容超过 5000 字"})
		default:
			if item.Reference != nil && utf8.RuneCountInString(*item.Reference) > 500 {
				writeDetail(w, 422, "source_reference 最多 500 字符", nil)
				return
			}
			lines := strings.SplitN(strings.ReplaceAll(raw, "\r", "\n"), "\n", 2)
			title := []rune(lines[0])
			if len(title) > 120 {
				title = title[:120]
			}
			drafts = append(drafts, store.WorkItemSourceImport{Text: raw, Title: string(title), Reference: item.Reference})
		}
	}
	items, err := s.store.ImportWorkItemSources(r.Context(), store.Principal(user.ID, user.Role == "admin"), input.Project, input.Team, input.Portfolio, input.SourceType, drafts)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	created := make([]workItemResponse, 0, len(items))
	for _, item := range items {
		created = append(created, toWorkItemResponse(item))
	}
	writeJSON(w, 200, map[string]any{"created": created, "failed": failures})
}
