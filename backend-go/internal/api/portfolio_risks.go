package api

import (
	"net/http"
)

// portfolioRisks serves GET /api/v1/ai-governance/portfolio-risks: a batched,
// read-only aggregation of WIP bottlenecks, active risks, gate blocks and pilot
// benefit metrics across the caller's visible projects and teams.
func (s *Server) portfolioRisks(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	days, problem := readQueryInt(r, "days", 30, 1, 365)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	limit, problem := readQueryInt(r, "limit", 100, 1, 200)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	report, err := s.store.BuildPortfolioRisksReport(r.Context(), principal(user), days, limit)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, report)
}
