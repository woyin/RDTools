package api

import (
	"net/http"
	"strings"
	"unicode/utf8"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

type managementAssistantRequestBody struct {
	Question string `json:"question"`
	Query    string `json:"query"`
	Message  string `json:"message"`
	UseAI    bool   `json:"use_ai"`
	Days     int    `json:"days"`
}

func (body managementAssistantRequestBody) normalizedQuestion() string {
	for _, candidate := range []string{body.Question, body.Query, body.Message} {
		if trimmed := strings.TrimSpace(candidate); trimmed != "" {
			return trimmed
		}
	}
	return ""
}

// managementAssistant serves POST
// /api/v1/ai-governance/projects/{project_id}/management-assistant. It reuses
// the AI governance project view guard, validates the natural-language
// question, and delegates read-only evidence assembly and optional explicit
// AI calls to the store layer.
func (s *Server) managementAssistant(w http.ResponseWriter, r *http.Request) {
	user, projectID, ok := s.aiGovernanceProject(w, r, authz.ActionView)
	if !ok {
		return
	}
	var body managementAssistantRequestBody
	if !decodeAIGovernanceBody(w, r, &body) {
		return
	}
	question := body.normalizedQuestion()
	if question == "" {
		writeFieldErrors(w, missingField("body", "question"))
		return
	}
	if utf8.RuneCountInString(question) > 2000 {
		writeFieldErrors(w, invalidValue(bodyLoc("question"), question, "问题长度不能超过 2000 个字符"))
		return
	}
	if body.Days != 0 && (body.Days < 1 || body.Days > 365) {
		writeFieldErrors(w, invalidValue(bodyLoc("days"), body.Days, "days 必须在 1 到 365 之间"))
		return
	}
	result, err := s.store.ManagementAssistant(r.Context(),
		store.Principal(user.ID, user.Role == "admin"), projectID,
		store.ManagementAssistantOptions{
			Question: question,
			Days:     body.Days,
			UseAI:    body.UseAI,
			AI:       s.cfg.AI,
		})
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, result)
}
