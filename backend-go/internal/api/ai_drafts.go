package api

// F1/F4 (§4.1/§4.4): the AI refinement draft surface.
//
// POST /api/v1/work-items/{id}/ai/refinement-drafts            generate (real or stub)
// PUT  /api/v1/work-items/ai-drafts/{draftID}/refinement         review (CAS)
// POST /api/v1/work-items/ai-drafts/{draftID}/refinement/decision        decide
// POST /api/v1/work-items/ai-drafts/{draftID}/adoption-feedback          feedback
// GET  /api/v1/work-items/ai-drafts/{draftID}/adoption-feedback          feedback read
//
// Every rule lives in internal/store; this layer decodes, authorizes and maps
// errors. The stub path is non-production only and never reserves budget.

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"net/http"

	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterAIDraftRoutes mounts the draft endpoints. server.go makes one call.
func (s *Server) RegisterAIDraftRoutes(mux *http.ServeMux) {
	mux.HandleFunc("POST /api/v1/work-items/{id}/ai/refinement-drafts", s.createRefinementDraft)
	mux.HandleFunc("PUT /api/v1/work-items/ai-drafts/{draftID}/refinement", s.reviewRefinementDraft)
	mux.HandleFunc("POST /api/v1/work-items/ai-drafts/{draftID}/refinement/decision", s.decideRefinementDraft)
	mux.HandleFunc("POST /api/v1/work-items/ai-drafts/{draftID}/adoption-feedback", s.submitDraftAdoptionFeedback)
	mux.HandleFunc("GET /api/v1/work-items/ai-drafts/{draftID}/adoption-feedback", s.readDraftAdoptionFeedback)
}

type refinementDraftResponse struct {
	ID                   string          `json:"id"`
	ProjectID            string          `json:"project_id"`
	Kind                 string          `json:"kind"`
	CreatedBy            string          `json:"created_by"`
	PayloadSchemaVersion int             `json:"payload_schema_version"`
	Payload              json.RawMessage `json:"payload"`
	Revision             int             `json:"revision"`
	SourceRef            *string         `json:"source_ref"`
	SourceRevision       *int            `json:"source_revision"`
	SourceHash           *string         `json:"source_hash"`
	GenerationMode       *string         `json:"generation_mode"`
	GenerationModel      *string         `json:"generation_model"`
	PromptVersion        string          `json:"prompt_version"`
	Status               string          `json:"status"`
	DecisionNote         *string         `json:"decision_note"`
	CreatedAt            string          `json:"created_at"`
	UpdatedAt            string          `json:"updated_at"`
}

func toRefinementDraftResponse(draft store.RefinementDraft) refinementDraftResponse {
	return refinementDraftResponse{
		ID:                   draft.ID,
		ProjectID:            draft.ProjectID,
		Kind:                 draft.Kind,
		CreatedBy:            draft.CreatedBy,
		PayloadSchemaVersion: draft.PayloadSchemaVersion,
		Payload:              draft.Payload,
		Revision:             draft.Revision,
		SourceRef:            draft.SourceRef,
		SourceRevision:       draft.SourceRevision,
		SourceHash:           draft.SourceHash,
		GenerationMode:       draft.GenerationMode,
		GenerationModel:      draft.GenerationModel,
		PromptVersion:        draft.PromptVersion,
		Status:               draft.Status,
		DecisionNote:         draft.DecisionNote,
		CreatedAt:            pythonDateTime(draft.CreatedAt),
		UpdatedAt:            pythonDateTime(draft.UpdatedAt),
	}
}

// writeAIError maps the AI failures onto the reference status codes and bodies.
func (s *Server) writeAIError(w http.ResponseWriter, err error) {
	var statusErr *store.AIStatusError
	if errors.As(err, &statusErr) {
		writeDetail(w, statusErr.Status, statusErr.Detail, nil)
		return
	}
	var aiErr *ai.Error
	if errors.As(err, &aiErr) {
		body := map[string]any{"code": aiErr.Code}
		if aiErr.Message != "" {
			body["message"] = aiErr.Message
		}
		for key, value := range aiErr.Fields {
			body[key] = value
		}
		if aiErr.Code == ai.CodeNotConfigured {
			// The reference service answers this one at the top level.
			writeJSON(w, aiErr.StatusCode(), body)
			return
		}
		writeJSON(w, aiErr.StatusCode(), map[string]any{"detail": body})
		return
	}
	s.writeWorkItemError(w, err)
}

// decodeStrict rejects unknown fields, like the reference request models.
func decodeStrict(raw []byte, target any) error {
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	return decoder.Decode(target)
}

func (s *Server) requireDraftUser(w http.ResponseWriter, r *http.Request) (store.User, bool) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return store.User{}, false
	}
	return user, true
}

func (s *Server) createRefinementDraft(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	itemID := r.PathValue("id")
	if !uuidPattern.MatchString(itemID) {
		writeFieldErrors(w, uuidField(pathLoc("id"), itemID))
		return
	}

	if s.cfg.AI.StubResponses {
		draft, err := s.store.CreateStubRefinementDraft(r.Context(), principal(user), itemID)
		if err != nil {
			s.writeAIError(w, err)
			return
		}
		writeJSON(w, http.StatusOK, toRefinementDraftResponse(draft))
		return
	}

	client, err := ai.NewClient(s.cfg.AI)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	provider := s.cfg.AI.DefaultProvider
	if provider == "" {
		provider = "openai"
	}
	draft, err := s.store.GenerateRefinementDraft(
		r.Context(), principal(user), store.GenerateRequest{WorkItemID: itemID},
		func(ctx context.Context, messages []ai.Message, maxTokens int) (ai.Completion, error) {
			return client.ChatCompletion(ctx, messages, maxTokens)
		}, provider, client.Model())
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, toRefinementDraftResponse(draft))
}

type refinementReviewBody struct {
	ExpectedRevision       int            `json:"expected_revision"`
	Suggestions            map[string]any `json:"suggestions"`
	ClarificationQuestions []any          `json:"clarification_questions"`
}

func (s *Server) reviewRefinementDraft(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	draftID := r.PathValue("draftID")
	if !uuidPattern.MatchString(draftID) {
		writeFieldErrors(w, uuidField(pathLoc("draft_id"), draftID))
		return
	}
	raw := readBody(r)
	var body refinementReviewBody
	if err := decodeStrict(raw, &body); err != nil {
		writeJSON(w, http.StatusUnprocessableEntity, errorBody{Detail: []any{}})
		return
	}
	if body.ExpectedRevision < 1 {
		writeJSON(w, http.StatusUnprocessableEntity, errorBody{Detail: []any{}})
		return
	}
	draft, err := s.store.ReviewRefinementDraft(r.Context(), principal(user), draftID,
		store.ReviewRefinementInput{
			ExpectedRevision:       body.ExpectedRevision,
			Suggestions:            body.Suggestions,
			ClarificationQuestions: body.ClarificationQuestions,
		})
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, toRefinementDraftResponse(draft))
}

type refinementDecisionBody struct {
	Decision         string   `json:"decision"`
	ExpectedRevision int      `json:"expected_revision"`
	OperationID      *string  `json:"operation_id"`
	Note             *string  `json:"note"`
	SelectedFields   []string `json:"selected_fields"`
}

func (s *Server) decideRefinementDraft(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	draftID := r.PathValue("draftID")
	if !uuidPattern.MatchString(draftID) {
		writeFieldErrors(w, uuidField(pathLoc("draft_id"), draftID))
		return
	}
	raw := readBody(r)
	var body refinementDecisionBody
	if err := decodeStrict(raw, &body); err != nil {
		writeJSON(w, http.StatusUnprocessableEntity, errorBody{Detail: []any{}})
		return
	}
	if body.Decision != "accept" && body.Decision != "reject" {
		writeJSON(w, http.StatusUnprocessableEntity, errorBody{Detail: []any{}})
		return
	}
	if body.ExpectedRevision < 1 {
		writeJSON(w, http.StatusUnprocessableEntity, errorBody{Detail: []any{}})
		return
	}
	operationID := ""
	if body.OperationID != nil {
		if len([]rune(*body.OperationID)) > 100 {
			writeJSON(w, http.StatusUnprocessableEntity, errorBody{Detail: []any{}})
			return
		}
		operationID = *body.OperationID
	}
	outcome, err := s.store.DecideRefinementDraft(r.Context(), principal(user), draftID,
		store.DecisionInput{
			Decision:         body.Decision,
			ExpectedRevision: body.ExpectedRevision,
			OperationID:      operationID,
			Note:             body.Note,
			SelectedFields:   body.SelectedFields,
		})
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	// The reference endpoint answers one envelope: the decision result plus the
	// work item it wrote to (work_items/router.py:538).
	reply := map[string]any{
		"result": map[string]any{
			"replayed":     outcome.Replayed,
			"receipt_id":   outcome.ReceiptID,
			"created":      outcome.Created,
			"work_item_id": outcome.WorkItemID,
		},
		"work_item": nil,
	}
	if outcome.WorkItemID != "" {
		item, err := s.store.WorkItemByID(r.Context(), outcome.WorkItemID)
		if err != nil {
			s.writeAIError(w, err)
			return
		}
		// No sprint brief here: the reference decision endpoint serializes the
		// item with WorkItemResponse.model_validate and never calls the sprint
		// attach helper (work_items/router.py:538), so `sprint` is always null
		// on this response even when the item sits in a planning/active sprint.
		// GET /work-items/{id} still attaches it.
		reply["work_item"] = toWorkItemResponse(item)
	}
	writeJSON(w, http.StatusOK, reply)
}

type feedbackBody struct {
	Usefulness string  `json:"usefulness"`
	Reason     *string `json:"reason"`
}

func decodeFeedbackBody(w http.ResponseWriter, r *http.Request) (store.FeedbackInput, bool) {
	raw := readBody(r)
	var body feedbackBody
	if err := decodeStrict(raw, &body); err != nil {
		writeJSON(w, http.StatusUnprocessableEntity, errorBody{Detail: []any{}})
		return store.FeedbackInput{}, false
	}
	input, err := store.ValidateFeedbackInput(body.Usefulness, body.Reason)
	if err != nil {
		var statusErr *store.AIStatusError
		if errors.As(err, &statusErr) {
			writeJSON(w, statusErr.Status, errorBody{Detail: []any{}})
			return store.FeedbackInput{}, false
		}
		writeJSON(w, http.StatusUnprocessableEntity, errorBody{Detail: []any{}})
		return store.FeedbackInput{}, false
	}
	return input, true
}

func (s *Server) submitDraftAdoptionFeedback(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	draftID := r.PathValue("draftID")
	if !uuidPattern.MatchString(draftID) {
		writeFieldErrors(w, uuidField(pathLoc("draft_id"), draftID))
		return
	}
	input, ok := decodeFeedbackBody(w, r)
	if !ok {
		return
	}
	feedback, err := s.store.SubmitDraftFeedback(r.Context(), principal(user), draftID, input)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, feedback)
}

func (s *Server) readDraftAdoptionFeedback(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	draftID := r.PathValue("draftID")
	if !uuidPattern.MatchString(draftID) {
		writeFieldErrors(w, uuidField(pathLoc("draft_id"), draftID))
		return
	}
	feedback, err := s.store.ReadDraftFeedback(r.Context(), principal(user), draftID)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, feedback)
}
