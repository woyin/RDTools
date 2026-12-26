package api

import (
	"encoding/json"
	"net/http"

	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterAIPlatformRoutes registers hybrid vector search, embedding ingestion, and model routing inspection endpoints.
func (s *Server) RegisterAIPlatformRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/ai-platform/model-routes", s.listAIModelRoutes)
	mux.HandleFunc("POST /api/v1/ai-platform/projects/{project_id}/embeddings", s.upsertEntityEmbedding)
	mux.HandleFunc("POST /api/v1/ai-platform/projects/{project_id}/hybrid-search", s.hybridSearchProject)
}

func (s *Server) listAIModelRoutes(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.requireUser(w, r); !ok {
		return
	}
	routes := ai.DefaultModelRoutes(s.cfg.AI.DefaultProvider, "")
	writeJSON(w, http.StatusOK, routes)
}

func (s *Server) upsertEntityEmbedding(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	projectID := r.PathValue("project_id")
	if !uuidPattern.MatchString(projectID) {
		writeFieldErrors(w, uuidField(pathLoc("project_id"), projectID))
		return
	}
	if err := authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user), &projectID, authz.ResourceProjects, authz.ActionEdit); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if err := s.store.EnsureProjectOrgAccess(r.Context(), principal(user), projectID); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	var body store.EntityEmbedding
	if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	body.ProjectID = projectID
	saved, err := s.store.UpsertEntityEmbedding(r.Context(), body)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, saved)
}

func (s *Server) hybridSearchProject(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	projectID := r.PathValue("project_id")
	if !uuidPattern.MatchString(projectID) {
		writeFieldErrors(w, uuidField(pathLoc("project_id"), projectID))
		return
	}
	if err := authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user), &projectID, authz.ResourceProjects, authz.ActionView); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if err := s.store.EnsureProjectOrgAccess(r.Context(), principal(user), projectID); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	var body struct {
		Query       string    `json:"query"`
		QueryVector []float64 `json:"query_vector"`
		Limit       int       `json:"limit"`
	}
	if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	hits, err := s.store.HybridSearchEmbeddings(r.Context(), projectID, body.Query, body.QueryVector, body.Limit)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	mode := "hybrid"
	if len(body.QueryVector) == 0 {
		mode = "keyword_fallback"
	}
	writeJSON(w, http.StatusOK, map[string]any{"mode": mode, "hits": hits})
}
