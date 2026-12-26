package api

import (
	"net/http"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

func parseTeamBaselineQuery(r *http.Request) (time.Time, int, *fieldError) {
	query := r.URL.Query()
	for key := range query {
		if key != "pilot_date" && key != "days" && key != "token" {
			problem := fieldError{Type: "extra_forbidden", Loc: queryLoc(key), Msg: "Extra inputs are not permitted"}
			return time.Time{}, 0, &problem
		}
	}
	values, present := query["pilot_date"]
	if !present || len(values) == 0 || values[0] == "" {
		problem := fieldError{Type: "missing", Loc: queryLoc("pilot_date"), Msg: "Field required"}
		return time.Time{}, 0, &problem
	}
	if len(values) > 1 {
		problem := fieldError{Type: "too_long", Loc: queryLoc("pilot_date"), Msg: "Only one pilot_date is allowed"}
		return time.Time{}, 0, &problem
	}
	raw := values[0]
	parsed, err := time.Parse(time.DateOnly, raw)
	if err != nil || parsed.Format(time.DateOnly) != raw {
		problem := dateField(queryLoc("pilot_date"), raw)
		return time.Time{}, 0, &problem
	}
	days, problem := readQueryInt(r, "days", 30, 1, 365)
	if problem != nil {
		return time.Time{}, 0, problem
	}
	return parsed.UTC(), days, nil
}

// teamBaseline serves GET /api/v1/ai-governance/projects/{project_id}/team-baseline.
// It reuses the AI governance project view guard and delegates visibility,
// windowing and null/sample disclosure to the store layer.
func (s *Server) teamBaseline(w http.ResponseWriter, r *http.Request) {
	user, projectID, ok := s.aiGovernanceProject(w, r, authz.ActionView)
	if !ok {
		return
	}
	pilotDate, days, problem := parseTeamBaselineQuery(r)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	report, err := s.store.TeamBaseline(r.Context(),
		store.Principal(user.ID, user.Role == "admin"), projectID, pilotDate, days)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, report)
}
