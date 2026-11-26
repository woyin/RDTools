package api

import (
	"encoding/json"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"net/http"
	"strings"
)

type interactionResponse struct {
	ID         string  `json:"id"`
	UserID     string  `json:"user_id"`
	EntityType string  `json:"entity_type"`
	EntityID   string  `json:"entity_id"`
	CreatedAt  string  `json:"created_at"`
	UserName   *string `json:"user_name"`
}

func interactionJSON(m store.Interaction) interactionResponse {
	return interactionResponse{m.ID, m.UserID, m.EntityType, m.EntityID, pythonDateTime(m.CreatedAt), m.UserName}
}

// RegisterInteractionRoutes registers /api/v1/watches and /api/v1/votes endpoints for entity interactions and summaries.
func (s *Server) RegisterInteractionRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/watches/my", s.myWatches)
	mux.HandleFunc("GET /api/v1/watches/check", s.interactionSummary)
	mux.HandleFunc("GET /api/v1/watches/count", s.interactionSummary)
	mux.HandleFunc("GET /api/v1/votes/summary", s.interactionSummary)
	mux.HandleFunc("GET /api/v1/watches/{entity_type}/{entity_id}", s.listInteractions)
	mux.HandleFunc("GET /api/v1/votes/{entity_type}/{entity_id}", s.listInteractions)
	mux.HandleFunc("POST /api/v1/watches/{$}", s.addInteraction)
	mux.HandleFunc("POST /api/v1/votes/{$}", s.addInteraction)
	mux.HandleFunc("DELETE /api/v1/watches/{entity_type}/{entity_id}", s.removeInteraction)
	mux.HandleFunc("DELETE /api/v1/votes/{entity_type}/{entity_id}", s.removeInteraction)
}
func (s *Server) myWatches(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	var kind *string
	if r.URL.Query().Has("entity_type") {
		value := r.URL.Query().Get("entity_type")
		kind = &value
	}
	rows, err := s.store.MyWatches(r.Context(), user.ID, kind)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	out := make([]interactionResponse, 0, len(rows))
	for _, m := range rows {
		out = append(out, interactionJSON(m))
	}
	writeJSON(w, 200, out)
}
func interactionPath(w http.ResponseWriter, r *http.Request) (string, string, bool) {
	kind, id := r.PathValue("entity_type"), r.PathValue("entity_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("entity_id"), id))
		return "", "", false
	}
	return kind, id, true
}
func isVoteRequest(r *http.Request) bool { return strings.HasPrefix(r.URL.Path, "/api/v1/votes/") }
func (s *Server) interactionSummary(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	kind, id, ok := commentEntity(w, r)
	if !ok {
		return
	}
	votes := isVoteRequest(r)
	count, mine, err := s.store.InteractionSummary(r.Context(), principal(user), votes, kind, id)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if votes {
		writeJSON(w, 200, map[string]any{"entity_type": kind, "entity_id": id, "vote_count": count, "voted_by_me": mine != nil})
		return
	}
	if strings.HasSuffix(r.URL.Path, "/count") {
		writeJSON(w, 200, map[string]any{"count": count})
		return
	}
	writeJSON(w, 200, map[string]any{"watching": mine != nil, "watch_id": mine})
}
func (s *Server) listInteractions(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	kind, id, ok := interactionPath(w, r)
	if !ok {
		return
	}
	rows, err := s.store.EntityInteractions(r.Context(), principal(user), isVoteRequest(r), kind, id)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	out := make([]interactionResponse, 0, len(rows))
	for _, m := range rows {
		out = append(out, interactionJSON(m))
	}
	writeJSON(w, 200, out)
}
func (s *Server) addInteraction(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	body := readBody(r)
	var raw map[string]json.RawMessage
	if err := json.Unmarshal(body, &raw); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	problems := []fieldError{}
	kind, id := "", ""
	for _, field := range []string{"entity_type", "entity_id"} {
		value, present := raw[field]
		if !present {
			problems = append(problems, missingField("body", field))
			continue
		}
		var text string
		if isNull(value) || json.Unmarshal(value, &text) != nil {
			problems = append(problems, fieldError{Type: "string_type", Loc: bodyLoc(field), Msg: "Input should be a valid string"})
			continue
		}
		if field == "entity_type" {
			kind = text
		} else {
			id = text
			if !uuidPattern.MatchString(id) {
				problems = append(problems, uuidField(bodyLoc(field), id))
			}
		}
	}
	if len(problems) > 0 {
		writeFieldErrors(w, problems...)
		return
	}
	row, err := s.store.AddInteraction(r.Context(), principal(user), isVoteRequest(r), kind, id)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 201, interactionJSON(row))
}
func (s *Server) removeInteraction(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	kind, id, ok := interactionPath(w, r)
	if !ok {
		return
	}
	if err := s.store.RemoveInteraction(r.Context(), principal(user), isVoteRequest(r), kind, id); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(204)
}
