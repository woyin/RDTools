package api

import (
	"net/http"
	"strings"
)

// RegisterDefectAnalysisRoutes registers project defect metrics and root-cause draft creation and adoption under /api/v1/defect-analysis.
func (s *Server) RegisterDefectAnalysisRoutes(mux *http.ServeMux) {
	mux.HandleFunc("POST /api/v1/defect-analysis/root-cause-drafts", s.defectRootCause)
	mux.HandleFunc("POST /api/v1/defect-analysis/root-cause-drafts/{draft_id}/adopt", s.defectRootCause)
	for _, kind := range []string{"defect-metrics", "defect-trend", "defect-distribution"} {
		mux.HandleFunc("GET /api/v1/defect-analysis/projects/{project_id}/"+kind, s.defectAnalysis)
	}
}
func (s *Server) defectAnalysis(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	id := r.PathValue("project_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("project_id"), id))
		return
	}
	days, problem := readQueryInt(r, "days", 30, -int(^uint(0)>>1), int(^uint(0)>>1))
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	kind := r.URL.Path[strings.LastIndex(r.URL.Path, "/")+1:]
	result, err := s.store.DefectAnalysis(r.Context(), principal(user), id, kind, days)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, result)
}
