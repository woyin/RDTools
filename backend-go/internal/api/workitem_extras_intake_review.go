package api

import (
	"net/http"
	"unicode/utf8"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

type intakeQuestion struct {
	ID       string  `json:"id"`
	Question string  `json:"question"`
	Answer   *string `json:"answer"`
	Required *bool   `json:"required"`
}

// reviewWorkItemIntakeDraft validates the draft revision and review fields before passing the authenticated actor to the store.
func (s *Server) reviewWorkItemIntakeDraft(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	id := r.PathValue("draft_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("draft_id"), id))
		return
	}
	var body workItemIntakeReviewInput
	invalid := func() { writeDetail(w, 422, "Intake 草稿审阅数据无效", nil) }
	if decodeStrict(readBody(r), &body) != nil || body.Revision < 1 || body.Title == "" || body.Summary == "" || utf8.RuneCountInString(body.Title) > 500 || utf8.RuneCountInString(body.Summary) > 5000 || body.Questions == nil || body.Scope == nil || body.NonGoals == nil || body.EdgeCases == nil || body.Specs == nil || len(body.Specs) > 200 || len(body.Questions) > 100 {
		invalid()
		return
	}
	if !workItemIntakeReviewLists(&body) {
		invalid()
		return
	}
	if body.Labels == nil {
		body.Labels = []string{}
	}
	if body.Components == nil {
		body.Components = []string{}
	}
	fields := map[string]any{"title": body.Title, "description": body.Description, "type": body.Type, "priority": body.Priority, "intent_summary": body.Summary, "acceptance_criteria": body.Acceptance, "clarification_questions": body.Questions, "scope": body.Scope, "non_goals": body.NonGoals, "edge_cases": body.EdgeCases, "labels": body.Labels, "parent_id": body.Parent, "owner_id": body.Owner, "component_ids": body.Components}
	draft, err := s.store.ReviewWorkItemIntakeDraft(r.Context(), store.Principal(user.ID, user.Role == "admin"), id, body.Revision, fields, body.Specs)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, 200, toRefinementDraftResponse(draft))
}

// workItemIntakeReviewLists validates review lists and related IDs and defaults missing question required flags to true.
func workItemIntakeReviewLists(body *workItemIntakeReviewInput) bool {
	if body.Type != nil && !workItemTypes[*body.Type] || body.Priority != nil && !workItemPriorities[*body.Priority] {
		return false
	}
	for _, values := range [][]string{body.Scope, body.NonGoals, body.EdgeCases, body.Labels, body.Components} {
		if len(values) > 100 {
			return false
		}
	}
	for _, id := range body.Components {
		if !uuidPattern.MatchString(id) {
			return false
		}
	}
	for _, id := range []*string{body.Parent, body.Owner} {
		if id != nil && !uuidPattern.MatchString(*id) {
			return false
		}
	}
	for i := range body.Questions {
		q := &body.Questions[i]
		if q.ID == "" || q.Question == "" || utf8.RuneCountInString(q.ID) > 100 || utf8.RuneCountInString(q.Question) > 2000 || q.Answer != nil && utf8.RuneCountInString(*q.Answer) > 4000 {
			return false
		}
		if q.Required == nil {
			value := true
			q.Required = &value
		}
	}
	return true
}

type workItemIntakeReviewInput struct {
	Revision    int                    `json:"expected_revision"`
	Title       string                 `json:"title"`
	Description *string                `json:"description"`
	Type        *string                `json:"type"`
	Priority    *string                `json:"priority"`
	Summary     string                 `json:"intent_summary"`
	Acceptance  *string                `json:"acceptance_criteria"`
	Questions   []intakeQuestion       `json:"clarification_questions"`
	Scope       []string               `json:"scope"`
	NonGoals    []string               `json:"non_goals"`
	EdgeCases   []string               `json:"edge_cases"`
	Specs       []store.ExtraSpecInput `json:"executable_specs"`
	Labels      []string               `json:"labels"`
	Parent      *string                `json:"parent_id"`
	Owner       *string                `json:"owner_id"`
	Components  []string               `json:"component_ids"`
}
