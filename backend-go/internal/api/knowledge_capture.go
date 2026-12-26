package api

import (
	"net/http"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

type knowledgeWorkItemBody struct {
	WorkItemID string `json:"work_item_id"`
}

type knowledgePublishBody struct {
	WorkItemID       string                      `json:"work_item_id"`
	Confirm          bool                        `json:"confirm"`
	Confirmed        bool                        `json:"confirmed"`
	SourceRevision   *int                        `json:"source_revision"`
	ExpectedRevision *int                        `json:"expected_revision"`
	Drafts           []store.KnowledgeDraftInput `json:"drafts"`
	Knowledge        *store.KnowledgeDraftInput  `json:"knowledge"`
	Draft            *store.KnowledgeDraftInput  `json:"draft"`
	Title            *string                     `json:"title"`
	Category         *string                     `json:"category"`
	Content          *string                     `json:"content"`
	SourceURL        *string                     `json:"source_url"`
	Sources          []store.KnowledgeSource     `json:"sources"`
}

func decodeKnowledgeWorkItem(w http.ResponseWriter, r *http.Request) (string, bool) {
	var body knowledgeWorkItemBody
	if !decodeAIGovernanceBody(w, r, &body) {
		return "", false
	}
	if body.WorkItemID == "" {
		writeFieldErrors(w, missingField("body", "work_item_id"))
		return "", false
	}
	if !uuidPattern.MatchString(body.WorkItemID) {
		writeFieldErrors(w, uuidField(bodyLoc("work_item_id"), body.WorkItemID))
		return "", false
	}
	return body.WorkItemID, true
}

// previewKnowledge serves POST /api/v1/ai-governance/projects/{project_id}/knowledge/preview.
// It authorizes project and work-item view access and returns a non-persistent rule draft.
func (s *Server) previewKnowledge(w http.ResponseWriter, r *http.Request) {
	user, projectID, ok := s.aiGovernanceProject(w, r, authz.ActionView)
	if !ok {
		return
	}
	workItemID, ok := decodeKnowledgeWorkItem(w, r)
	if !ok {
		return
	}
	preview, err := s.store.PreviewKnowledge(r.Context(), principal(user), projectID, workItemID)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, preview)
}

func knowledgeBodyDrafts(body knowledgePublishBody) []store.KnowledgeDraftInput {
	if len(body.Drafts) > 0 {
		return body.Drafts
	}
	if body.Knowledge != nil {
		return []store.KnowledgeDraftInput{*body.Knowledge}
	}
	if body.Draft != nil {
		return []store.KnowledgeDraftInput{*body.Draft}
	}
	if body.Title == nil && body.Content == nil {
		return nil
	}
	draft := store.KnowledgeDraftInput{Sources: body.Sources}
	if body.Title != nil {
		draft.Title = *body.Title
	}
	if body.Category != nil {
		draft.Category = *body.Category
	}
	if body.Content != nil {
		draft.Content = *body.Content
	}
	if body.SourceURL != nil {
		draft.SourceURL = *body.SourceURL
	}
	if body.SourceRevision != nil {
		draft.SourceRevision = body.SourceRevision
	}
	return []store.KnowledgeDraftInput{draft}
}

func knowledgeExpectedRevision(body knowledgePublishBody, drafts []store.KnowledgeDraftInput) int {
	if body.ExpectedRevision != nil && *body.ExpectedRevision > 0 {
		return *body.ExpectedRevision
	}
	if body.SourceRevision != nil && *body.SourceRevision > 0 {
		return *body.SourceRevision
	}
	for _, draft := range drafts {
		if draft.SourceRevision != nil && *draft.SourceRevision > 0 {
			return *draft.SourceRevision
		}
	}
	return 0
}

// publishKnowledge serves POST /api/v1/ai-governance/projects/{project_id}/knowledge/publish.
// It requires explicit confirmation, matching source revision and project edit permission.
func (s *Server) publishKnowledge(w http.ResponseWriter, r *http.Request) {
	user, projectID, ok := s.aiGovernanceProject(w, r, authz.ActionEdit)
	if !ok {
		return
	}
	var body knowledgePublishBody
	if !decodeAIGovernanceBody(w, r, &body) {
		return
	}
	if body.WorkItemID == "" {
		writeFieldErrors(w, missingField("body", "work_item_id"))
		return
	}
	if !uuidPattern.MatchString(body.WorkItemID) {
		writeFieldErrors(w, uuidField(bodyLoc("work_item_id"), body.WorkItemID))
		return
	}
	drafts := knowledgeBodyDrafts(body)
	input := store.KnowledgePublishInput{
		Confirm:          body.Confirm || body.Confirmed,
		ExpectedRevision: knowledgeExpectedRevision(body, drafts),
		Drafts:           drafts,
	}
	result, err := s.store.PublishKnowledge(r.Context(), principal(user), projectID, body.WorkItemID, input)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, result)
}
