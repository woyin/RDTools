package api

import (
	"encoding/json"
	"net/http"
	"strings"
	"unicode/utf8"

	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

const clarifyIntakePrompt = `你是一个需求分析专家。请分析以下需求，找出模糊、不完整或歧义之处，并给出澄清建议。输出 JSON 格式：
{"clarifications": [{"issue": "问题描述", "suggestion": "建议"}], "completeness_score": 0.8}

需求：`

type workItemIntakeInput struct {
	Text       *string `json:"raw_text"`
	Project    *string `json:"project_id"`
	Team       *string `json:"team_id"`
	Portfolio  *string `json:"portfolio_id"`
	SourceType string  `json:"source_type"`
	URL        *string `json:"source_url"`
	Reference  *string `json:"source_reference"`
}

// clarifyWorkItemIntake checks the requested project for persisted imports before calling AI and returns only the suggestion for previews.
func (s *Server) clarifyWorkItemIntake(preview bool) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user, ok := s.requireDraftUser(w, r)
		if !ok {
			return
		}
		input, ok := workItemIntakeClarificationInput(w, r)
		if !ok {
			return
		}
		ctx := r.Context()
		p := store.Principal(user.ID, user.Role == "admin")
		if !preview && input.Project != nil {
			if err := s.store.EnsureWorkItemIntakeAllowed(ctx, p, *input.Project); err != nil {
				s.writeAIError(w, err)
				return
			}
		}
		client, err := ai.NewClient(s.cfg.AI)
		if err != nil {
			s.writeAIError(w, err)
			return
		}
		answer, err := client.ChatCompletion(ctx, []ai.Message{{Role: "user", Content: clarifyIntakePrompt + *input.Text}}, 1024)
		if err != nil {
			s.writeAIError(w, err)
			return
		}
		suggestion, err := ai.ParseJSONObject(answer.Content)
		if err != nil {
			s.writeAIError(w, err)
			return
		}
		if preview {
			writeJSON(w, 200, map[string]any{"ai_suggestion": suggestion})
			return
		}
		title, description, kind, priority := "未整理事项", *input.Text, "task", "medium"
		if first, _, _ := strings.Cut(strings.TrimSpace(*input.Text), "\n"); first != "" {
			chars := []rune(first)
			if len(chars) > 120 {
				chars = chars[:120]
			}
			title = string(chars)
		}
		if value, _ := suggestion["title"].(string); value != "" {
			title = value
		}
		if value, _ := suggestion["description"].(string); value != "" {
			description = value
		}
		if value, _ := suggestion["type"].(string); workItemTypes[value] {
			kind = value
		}
		if value, _ := suggestion["priority"].(string); workItemPriorities[value] {
			priority = value
		}
		itemInput := store.WorkItemCreate{Title: title, Description: &description, Type: kind, Priority: priority, Status: "needs_triage", ProjectID: input.Project, TeamID: input.Team, PortfolioID: input.Portfolio, Clarifications: []byte(`[]`)}
		if value, ok := suggestion["acceptance_criteria"].(string); ok {
			itemInput.AcceptanceCriteria = &value
		}
		if value, ok := suggestion["risk"].(string); ok {
			itemInput.Risk = &value
		}
		item, id, err := s.store.SaveWorkItemIntake(ctx, p, itemInput, input.SourceType, *input.Text, input.URL, input.Reference, suggestion)
		if err != nil {
			s.writeAIError(w, err)
			return
		}
		writeJSON(w, 201, map[string]any{"work_item": toWorkItemResponse(item), "intake_id": id, "ai_suggestion": suggestion})
	}
}

func workItemIntakeClarificationInput(w http.ResponseWriter, r *http.Request) (workItemIntakeInput, bool) {
	var input workItemIntakeInput
	if json.Unmarshal(readBody(r), &input) != nil || input.Text == nil {
		writeDetail(w, 422, "raw_text 为必填字段", nil)
		return input, false
	}
	for _, id := range []*string{input.Project, input.Team, input.Portfolio} {
		if id != nil && !uuidPattern.MatchString(*id) {
			writeDetail(w, 422, "导入范围 ID 无效", nil)
			return input, false
		}
	}
	if input.SourceType == "" {
		input.SourceType = "pasted_text"
	}
	switch input.SourceType {
	case "manual", "pasted_text", "meeting_note", "chat_excerpt", "git_reference", "external_issue", "customer_feedback":
	default:
		writeDetail(w, 422, "source_type 无效", nil)
		return input, false
	}
	if input.URL != nil && utf8.RuneCountInString(*input.URL) > 1000 || input.Reference != nil && utf8.RuneCountInString(*input.Reference) > 500 {
		writeDetail(w, 422, "来源信息超过长度限制", nil)
		return input, false
	}
	return input, true
}
