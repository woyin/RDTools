package api

import (
	"net/http"
	"strconv"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterWorkItemExtraRoutes mounts the additional work-item endpoints.
func (s *Server) RegisterWorkItemExtraRoutes(mux *http.ServeMux) {
	mux.HandleFunc("POST /api/v1/work-items/{work_item_id}/ai/decomposition-drafts", s.generateWorkItemExtraDraft("work_item_decomposition"))
	mux.HandleFunc("POST /api/v1/work-items/{work_item_id}/ai/triage-drafts", s.generateWorkItemExtraDraft("work_item_triage"))
	mux.HandleFunc("POST /api/v1/work-items/ai-drafts/{draft_id}/decomposition/decision", s.decideWorkItemExtraDraft("work_item_decomposition"))
	mux.HandleFunc("POST /api/v1/work-items/ai-drafts/{draft_id}/triage/decision", s.decideWorkItemExtraDraft("work_item_triage"))
	mux.HandleFunc("POST /api/v1/work-items/intake/drafts", s.generateWorkItemExtraDraft("intake"))
	mux.HandleFunc("POST /api/v1/work-items/intake/drafts/batch", s.generateWorkItemExtraDraft("intake_batch"))
	mux.HandleFunc("POST /api/v1/work-items/intake/drafts/batch/adopt", s.adoptWorkItemIntake(true))
	mux.HandleFunc("POST /api/v1/work-items/intake/drafts/{draft_id}/adopt", s.adoptWorkItemIntake(false))
	mux.HandleFunc("PUT /api/v1/work-items/ai-drafts/{draft_id}/triage", s.reviewWorkItemTriageDraft)
	mux.HandleFunc("PUT /api/v1/work-items/ai-drafts/{draft_id}/decomposition", s.reviewWorkItemDecompositionDraft)
	mux.HandleFunc("PUT /api/v1/work-items/ai-drafts/{draft_id}/acceptance", s.reviewWorkItemAcceptanceDraft)
	mux.HandleFunc("POST /api/v1/work-items/bulk", s.legacyWorkItemBulk)
	mux.HandleFunc("GET /api/v1/work-items/intake/drafts", s.listWorkItemIntakeDrafts)
	mux.HandleFunc("GET /api/v1/work-items/intake/drafts/{draft_id}", s.getWorkItemIntakeDraft)
	mux.HandleFunc("PUT /api/v1/work-items/intake/drafts/{draft_id}", s.reviewWorkItemIntakeDraft)
	mux.HandleFunc("POST /api/v1/work-items/intake", s.clarifyWorkItemIntake(false))
	mux.HandleFunc("POST /api/v1/work-items/intake/preview", s.clarifyWorkItemIntake(true))
	mux.HandleFunc("POST /api/v1/work-items/import", s.importWorkItemSources)
	mux.HandleFunc("PUT /api/v1/work-items/bulk/status", s.workItemBatch(true))
	mux.HandleFunc("POST /api/v1/work-items/bulk/edit", s.workItemBatch(false))
	mux.HandleFunc("GET /api/v1/work-items/{id}/specs", s.workItemSpecs)
	mux.HandleFunc("PUT /api/v1/work-items/{id}/specs", s.workItemSpecs)
	mux.HandleFunc("POST /api/v1/work-items/{id}/specs/{rule_id}/verification", s.workItemSpecs)
	mux.HandleFunc("GET /api/v1/work-items/{id}/children", s.workItemHierarchy(false))
	mux.HandleFunc("GET /api/v1/work-items/{id}/tree", s.workItemHierarchy(true))
	mux.HandleFunc("GET /api/v1/work-items/{id}/coding-agent-runs", s.workItemCodingRuns)
	mux.HandleFunc("GET /api/v1/work-items/{id}/links", s.workItemLinks)
	mux.HandleFunc("POST /api/v1/work-items/{id}/links", s.workItemLinks)
	mux.HandleFunc("DELETE /api/v1/work-items/{id}/links/{link_id}", s.workItemLinks)
}

func (s *Server) workItemHierarchy(tree bool) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		item, user, ok := s.loadWorkItem(w, r, r.PathValue("id"), "view")
		if !ok {
			return
		}
		items, err := s.store.WorkItemHierarchy(r.Context(), store.Principal(user.ID, user.Role == "admin"), item.ID, tree)
		if err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		responses := make([]workItemResponse, 0, len(items))
		for _, child := range items {
			responses = append(responses, toWorkItemResponse(child))
		}
		if err = s.attachSprints(r.Context(), responses); err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		writeJSON(w, http.StatusOK, responses)
	}
}

func (s *Server) workItemCodingRuns(w http.ResponseWriter, r *http.Request) {
	item, _, ok := s.loadWorkItem(w, r, r.PathValue("id"), "view")
	if !ok {
		return
	}
	limit := 50
	if raw := r.URL.Query().Get("limit"); raw != "" {
		value, err := strconv.Atoi(raw)
		if err != nil || value < 1 || value > 200 {
			writeDetail(w, 422, "limit 必须为 1 到 200 的整数", nil)
			return
		}
		limit = value
	}
	runs, err := s.store.WorkItemCodingRuns(r.Context(), item.ID, limit)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, runs)
}
