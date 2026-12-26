package api

import "net/http"

// RegisterWorkspaceRoutes registers the workspace summary endpoint.
func (s *Server) RegisterWorkspaceRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/workspace/summary", s.workspaceSummary)
	mux.HandleFunc("GET /api/v1/workspace/onboarding", s.onboarding)
	mux.HandleFunc("PUT /api/v1/workspace/onboarding", s.onboarding)
}
func (s *Server) workspaceSummary(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	limit, problem := readQueryInt(r, "limit_per_category", 10, 1, 50)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	result, err := s.store.WorkspaceSummary(r.Context(), principal(user), limit)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, result)
}

// RegisterInsightsRoutes registers the delivery insights endpoint.
func (s *Server) RegisterInsightsRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/insights/delivery", s.deliveryInsights)
}
func (s *Server) deliveryInsights(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	values := make([]*string, 3)
	for i, key := range []string{"portfolio_id", "team_id", "project_id"} {
		if r.URL.Query().Has(key) {
			value := r.URL.Query().Get(key)
			if !uuidPattern.MatchString(value) {
				writeFieldErrors(w, uuidField(queryLoc(key), value))
				return
			}
			values[i] = &value
		}
	}
	result, err := s.store.DeliveryInsights(r.Context(), principal(user), values[0], values[1], values[2])
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, result)
}
