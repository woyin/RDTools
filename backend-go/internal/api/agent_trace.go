package api

import (
	"net/http"
	"strings"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterAgentTraceRoutes registers the cross-run listing, the full run trace
// and the persisted event replay under /api/v1/agent-runs. Existing
// /api/v1/ai/agents/runs routes stay untouched.
func (s *Server) RegisterAgentTraceRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/agent-runs", s.listAgentRunsCrossProject)
	mux.HandleFunc("GET /api/v1/agent-runs/{run_id}/trace", s.agentRunTrace)
	mux.HandleFunc("GET /api/v1/agent-runs/{run_id}/events", s.agentRunEvents)
}

// parseRunTimestamp reads one optional RFC3339 query timestamp.
func parseRunTimestamp(r *http.Request, name string) (*time.Time, *fieldError) {
	values, present := r.URL.Query()[name]
	if !present {
		return nil, nil
	}
	raw := strings.TrimSpace(values[0])
	if raw == "" {
		return nil, nil
	}
	parsed, err := time.Parse(time.RFC3339, raw)
	if err != nil {
		problem := fieldError{Type: "datetime_parsing", Loc: queryLoc(name), Msg: "Input should be a valid datetime", Input: raw}
		return nil, &problem
	}
	utc := parsed.UTC()
	return &utc, nil
}

// listAgentRunsCrossProject lists durable agent runs with status, error code and
// time filters. A project filter requires project view permission; without it
// the caller only sees runs they own.
func (s *Server) listAgentRunsCrossProject(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	limit, problem := readQueryInt(r, "limit", 50, 1, 200)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	project := strings.TrimSpace(r.URL.Query().Get("project_id"))
	if project != "" && !uuidPattern.MatchString(project) {
		writeFieldErrors(w, uuidField(queryLoc("project_id"), project))
		return
	}
	from, problem := parseRunTimestamp(r, "from")
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	to, problem := parseRunTimestamp(r, "to")
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	if from != nil && to != nil && to.Before(*from) {
		writeDetail(w, 422, "to 必须晚于 from", nil)
		return
	}
	filter := store.AgentRunFilter{
		ProjectID: project,
		Status:    strings.TrimSpace(r.URL.Query().Get("status")),
		ErrorCode: strings.TrimSpace(r.URL.Query().Get("error_code")),
		From:      from,
		To:        to,
		Limit:     limit,
	}
	runs, err := s.store.ListAgentRunsFiltered(r.Context(), principal(user), filter)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"items": runs, "total": len(runs)})
}

// agentRunTrace returns the full lineage of one run for an authorized caller.
func (s *Server) agentRunTrace(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	id := agentRunID(w, r)
	if id == "" {
		return
	}
	trace, err := s.store.AgentRunTrace(r.Context(), principal(user), id)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, trace)
}

// agentRunEvents replays persisted run events after the requested sequence.
func (s *Server) agentRunEvents(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	id := agentRunID(w, r)
	if id == "" {
		return
	}
	after, problem := readQueryInt(r, "after_seq", 0, 0, int(^uint(0)>>1))
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	events, err := s.store.AgentRunEvents(r.Context(), principal(user), id, after)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, events)
}
