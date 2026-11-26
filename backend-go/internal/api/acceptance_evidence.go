package api

// F3 (§4.3): acceptance evidence endpoints.
//
// GET/POST /api/v1/work-items/{id}/acceptance-evidence and
// DELETE .../{evidence_id}. Every rule lives in internal/store so the HTTP
// layer only decodes, authorizes and maps errors. Executable specs are not
// ported.

import (
	"bytes"
	"encoding/json"
	"errors"
	"net/http"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

type acceptanceEvidenceBody struct {
	ExpectedRevision *int    `json:"expected_revision"`
	Kind             string  `json:"kind"`
	URL              *string `json:"url"`
	Title            *string `json:"title"`
	SHA              *string `json:"sha"`
	TestName         *string `json:"test_name"`
	TestStatus       *string `json:"test_status"`
	Verdict          *string `json:"verdict"`
	Note             *string `json:"note"`
}

// toInput drops empty strings the way the Python schema does (a client that
// sends "" means "not provided").
func (body acceptanceEvidenceBody) toInput() store.AcceptanceEvidenceInput {
	trim := func(value *string) *string {
		if value == nil || *value == "" {
			return nil
		}
		return value
	}
	expected := 0
	if body.ExpectedRevision != nil {
		expected = *body.ExpectedRevision
	}
	return store.AcceptanceEvidenceInput{
		ExpectedRevision: expected,
		Kind:             body.Kind,
		URL:              trim(body.URL),
		Title:            trim(body.Title),
		SHA:              trim(body.SHA),
		TestName:         trim(body.TestName),
		TestStatus:       trim(body.TestStatus),
		Verdict:          trim(body.Verdict),
		Note:             trim(body.Note),
	}
}

// decodeAcceptanceEvidenceBody rejects unknown fields: the §4.3 field table
// is closed, so a body carrying an invented column is a 422.
func decodeAcceptanceEvidenceBody(raw []byte) (acceptanceEvidenceBody, error) {
	var body acceptanceEvidenceBody
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&body); err != nil {
		return acceptanceEvidenceBody{}, err
	}
	return body, nil
}

func (s *Server) loadEvidenceWorkItem(w http.ResponseWriter, r *http.Request, action string) (store.WorkItem, store.User, bool) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return store.WorkItem{}, store.User{}, false
	}
	id := r.PathValue("id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("work_item_id"), id))
		return store.WorkItem{}, store.User{}, false
	}
	item, err := s.store.WorkItemByID(r.Context(), id)
	if err != nil {
		s.writeWorkItemError(w, err)
		return store.WorkItem{}, store.User{}, false
	}
	if err := store.EnsureWorkItemAccess(r.Context(), s.poolQuerier(), user.ID, user.Role == "admin", item, action); err != nil {
		s.writeWorkItemError(w, err)
		return store.WorkItem{}, store.User{}, false
	}
	return item, user, true
}

func (s *Server) listAcceptanceEvidence(w http.ResponseWriter, r *http.Request) {
	item, _, ok := s.loadEvidenceWorkItem(w, r, "view")
	if !ok {
		return
	}
	rows, err := s.store.ListAcceptanceEvidence(r.Context(), item.ID)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	entries := make([]store.AcceptanceEvidenceEntry, 0, len(rows))
	for _, row := range rows {
		entries = append(entries, store.ToAcceptanceEntry(row, item.Revision))
	}
	writeJSON(w, http.StatusOK, store.AcceptanceEvidencePayload{
		WorkItemRevision: item.Revision,
		Items:            entries,
		Summary:          store.SummarizeAcceptanceEvidence(rows, item.Revision),
	})
}

// createAcceptanceEvidence validates evidence input before handing the linked work item and actor to storage.
func (s *Server) createAcceptanceEvidence(w http.ResponseWriter, r *http.Request) {
	item, user, ok := s.loadEvidenceWorkItem(w, r, "edit")
	if !ok {
		return
	}
	if user.UserKind != "human" {
		writeDetail(w, http.StatusForbidden, store.EvidenceHumanOnly, nil)
		return
	}
	body, decodeErr := decodeAcceptanceEvidenceBody(readBody(r))
	if decodeErr != nil {
		writeDetail(w, http.StatusUnprocessableEntity, store.EvidenceFieldMismatch, nil)
		return
	}
	input := body.toInput()
	if err := store.ValidateAcceptanceEvidence(input); err != nil {
		var validation store.EvidenceValidationError
		if errors.As(err, &validation) {
			writeDetail(w, http.StatusUnprocessableEntity, validation.Detail, nil)
			return
		}
		s.writeWorkItemError(w, err)
		return
	}
	if item.ProjectID == nil {
		writeDetail(w, http.StatusUnprocessableEntity, store.EvidenceProjectMissing, nil)
		return
	}
	if input.ExpectedRevision != item.Revision {
		writeDetail(w, http.StatusConflict, store.EvidenceRevisionStale, nil)
		return
	}

	// The CAS below pins the revision, so the fingerprint uses the expected one.
	fingerprint := store.AcceptanceEvidenceFingerprint(input, input.ExpectedRevision)
	existing, err := s.store.AcceptanceEvidenceByFingerprint(r.Context(), item.ID, fingerprint)
	if err == nil {
		writeJSON(w, http.StatusOK, toAcceptanceEvidenceCreated(existing))
		return
	}
	if !errors.Is(err, store.ErrNotFound) {
		s.writeWorkItemError(w, err)
		return
	}

	stored, err := s.store.CountAcceptanceEvidenceKind(r.Context(), item.ID, input.Kind)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if stored >= store.AcceptanceKindLimit {
		writeDetail(w, http.StatusUnprocessableEntity, store.EvidenceKindLimit, nil)
		return
	}
	row, created, err := s.store.InsertAcceptanceEvidence(r.Context(), *item.ProjectID, item.ID, user.ID, input, fingerprint, input.ExpectedRevision)
	if err != nil {
		if errors.Is(err, store.ErrEvidenceRevisionStale) {
			// The statement guard fired: the revision moved after the earlier
			// read, or the item disappeared.
			if _, lookupErr := s.store.WorkItemByID(r.Context(), item.ID); errors.Is(lookupErr, store.ErrNotFound) {
				writeDetail(w, http.StatusNotFound, "事项不存在", nil)
				return
			}
			writeDetail(w, http.StatusConflict, store.EvidenceRevisionStale, nil)
			return
		}
		s.writeWorkItemError(w, err)
		return
	}
	if !created {
		writeJSON(w, http.StatusOK, toAcceptanceEvidenceCreated(row))
		return
	}
	writeJSON(w, http.StatusCreated, toAcceptanceEvidenceCreated(row))
}

// acceptanceEvidenceCreated is the POST answer. The reference handler builds it
// by hand and omits `stale` and `created_at` (acceptance_evidence_router.py:51-63),
// so the list entry type cannot be reused: its extra keys would be a parity diff.
type acceptanceEvidenceCreated struct {
	ID               string  `json:"id"`
	Kind             string  `json:"kind"`
	URL              *string `json:"url"`
	Title            *string `json:"title"`
	SHA              *string `json:"sha"`
	TestName         *string `json:"test_name"`
	TestStatus       *string `json:"test_status"`
	Verdict          *string `json:"verdict"`
	Note             *string `json:"note"`
	WorkItemRevision int     `json:"work_item_revision"`
	CreatedBy        string  `json:"created_by"`
}

func toAcceptanceEvidenceCreated(row store.AcceptanceEvidence) acceptanceEvidenceCreated {
	return acceptanceEvidenceCreated{
		ID:               row.ID,
		Kind:             row.Kind,
		URL:              row.URL,
		Title:            row.Title,
		SHA:              row.SHA,
		TestName:         row.TestName,
		TestStatus:       row.TestStatus,
		Verdict:          row.Verdict,
		Note:             row.Note,
		WorkItemRevision: row.WorkItemRevision,
		CreatedBy:        row.CreatedBy,
	}
}

func (s *Server) deleteAcceptanceEvidence(w http.ResponseWriter, r *http.Request) {
	item, user, ok := s.loadEvidenceWorkItem(w, r, "view")
	if !ok {
		return
	}
	evidenceID := r.PathValue("evidence_id")
	if !uuidPattern.MatchString(evidenceID) {
		writeFieldErrors(w, uuidField(pathLoc("evidence_id"), evidenceID))
		return
	}
	row, err := s.store.AcceptanceEvidenceByID(r.Context(), item.ID, evidenceID)
	if err != nil {
		if errors.Is(err, store.ErrNotFound) {
			writeDetail(w, http.StatusNotFound, store.EvidenceNotFound, nil)
			return
		}
		s.writeWorkItemError(w, err)
		return
	}
	principal := authz.Principal{UserID: user.ID, IsAdmin: user.Role == "admin"}
	canEdit, editErr := authz.Allowed(r.Context(), s.poolQuerier(), principal, item.ProjectID, authz.ResourceWorkItems, authz.ActionEdit)
	if editErr != nil {
		s.writeWorkItemError(w, editErr)
		return
	}
	canAdminister, adminErr := authz.Allowed(r.Context(), s.poolQuerier(), principal, item.ProjectID, authz.ResourceSettings, authz.ActionAdminister)
	if adminErr != nil {
		s.writeWorkItemError(w, adminErr)
		return
	}
	if guardErr := store.CheckEvidenceDelete(row.CreatedBy, user.ID, user.UserKind == "human", canEdit, canAdminister); guardErr != nil {
		var validation store.EvidenceValidationError
		if errors.As(guardErr, &validation) {
			writeDetail(w, http.StatusForbidden, validation.Detail, nil)
			return
		}
		s.writeWorkItemError(w, guardErr)
		return
	}
	extra := map[string]any{"kind": row.Kind, "evidence_id": row.ID, "fingerprint": row.Fingerprint}
	if err := s.store.DeleteAcceptanceEvidence(r.Context(), item.ID, evidenceID, user.ID, extra); err != nil {
		if errors.Is(err, store.ErrNotFound) {
			writeDetail(w, http.StatusNotFound, store.EvidenceNotFound, nil)
			return
		}
		s.writeWorkItemError(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}
