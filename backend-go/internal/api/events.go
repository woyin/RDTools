package api

import (
	"context"
	"encoding/json"
	"fmt"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"net/http"
	"strconv"
	"time"
)

// RegisterEventRoutes registers /api/v1/events routes for recent project events, live streaming and run replay.
func (s *Server) RegisterEventRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/events/projects/{project_id}/recent", s.recentProjectEvents)
	mux.HandleFunc("GET /api/v1/events/projects/{project_id}/stream", s.streamProjectEvents)
	mux.HandleFunc("GET /api/v1/events/runs/{run_id}/replay", s.replayRunEvents)
}
func (s *Server) eventProject(w http.ResponseWriter, r *http.Request) (string, bool) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return "", false
	}
	id := r.PathValue("project_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("project_id"), id))
		return "", false
	}
	if err := authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user), &id, authz.ResourceProjects, authz.ActionView); err != nil {
		s.writeWorkItemError(w, err)
		return "", false
	}
	return id, true
}
func (s *Server) recentProjectEvents(w http.ResponseWriter, r *http.Request) {
	id, ok := s.eventProject(w, r)
	if !ok {
		return
	}
	limit, problem := readQueryInt(r, "limit", 50, 1, 200)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	rows, err := s.store.ProjectEvents(r.Context(), id, nil, limit, true)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	out := make([]map[string]any, 0, len(rows))
	for _, e := range rows {
		out = append(out, map[string]any{"id": e.ID, "type": "activity", "action": e.Action, "entity_type": e.EntityType, "entity_id": e.EntityID, "user_id": e.UserID, "details": e.Details, "created_at": pythonDateTime(e.CreatedAt)})
	}
	writeJSON(w, 200, out)
}
func projectEventJSON(e store.ProjectEvent) map[string]any {
	seq := int64(0)
	if e.Sequence != nil {
		seq = *e.Sequence
	}
	return map[string]any{"id": strconv.FormatInt(seq, 10), "type": e.EntityType, "action": e.Action, "entity_type": e.EntityType, "entity_id": e.EntityID, "entity_title": e.EntityTitle, "project_id": e.ProjectID, "user_id": e.UserID, "details": e.Details, "created_at": pythonDateTime(e.CreatedAt)}
}

// eventSource is the part of the store a project event stream reads. *store.Store satisfies it.
type eventSource interface {
	ProjectEvents(ctx context.Context, projectID string, after *string, limit int, recent bool) ([]store.ProjectEvent, error)
	SubscribeProjectHints(ctx context.Context, id string) (<-chan struct{}, func())
	SubscribeProjectNotifications(id string) (<-chan struct{}, func())
}

// A stream without a wake-up source polls the database every eventPollInterval.
// A wake-up source delivers committed events at once, so polling only backs it
// up; eventWakeDelay lets a burst of commits reach the stream with one query.
var (
	eventPollInterval     = time.Second
	eventFallbackInterval = 15 * time.Second
	eventWakeDelay        = 200 * time.Millisecond
)

// streamProjectEvents streams authorized project events using the requested event cursor where supplied.
func (s *Server) streamProjectEvents(w http.ResponseWriter, r *http.Request) {
	id, ok := s.eventProject(w, r)
	if !ok {
		return
	}
	streamProjectEventsFrom(w, r, id, s.store)
}

// streamProjectEventsFrom writes the event stream of one project from source.
func streamProjectEventsFrom(w http.ResponseWriter, r *http.Request, id string, source eventSource) {
	notifications, closeNotifications := source.SubscribeProjectNotifications(id)
	defer closeNotifications()
	hints, closeHints := source.SubscribeProjectHints(r.Context(), id)
	defer closeHints()
	cursor := r.URL.Query().Get("after")
	if cursor == "" {
		cursor = r.Header.Get("Last-Event-ID")
	}
	var after *string
	if cursor != "" {
		after = &cursor
	}
	w.Header().Set("Content-Type", "text/event-stream; charset=utf-8")
	w.Header().Set("Cache-Control", "no-cache")
	w.Header().Set("Connection", "keep-alive")
	w.Header().Set("X-Accel-Buffering", "no")
	flusher := http.NewResponseController(w)
	if err := flusher.Flush(); err != nil {
		return
	}
	poll := time.NewTicker(eventPollInterval)
	defer poll.Stop()
	if notifications != nil || hints != nil {
		poll.Reset(eventFallbackInterval)
	}
	keepalive := time.NewTimer(15 * time.Second)
	defer keepalive.Stop()
	for {
		events, err := source.ProjectEvents(r.Context(), id, after, 200, false)
		if err != nil {
			return
		}
		for _, event := range events {
			message := projectEventJSON(event)
			data, err := json.Marshal(message)
			if err != nil {
				return
			}
			if _, err := fmt.Fprintf(w, "id: %s\nevent: %s\ndata: %s\n\n", message["id"], event.EntityType, data); err != nil {
				return
			}
			if err := flusher.Flush(); err != nil {
				return
			}
			cursor = message["id"].(string)
			after = &cursor
		}
		if len(events) > 0 {
			if !keepalive.Stop() {
				select {
				case <-keepalive.C:
				default:
				}
			}
			keepalive.Reset(15 * time.Second)
			continue
		}
		woke, lost := false, false
		select {
		case <-r.Context().Done():
			return
		case _, open := <-notifications:
			woke = open
			lost = !open
			if !open {
				notifications = nil
			}
		case _, open := <-hints:
			woke = open
			lost = !open
			if !open {
				hints = nil
			}
		case <-poll.C:
		case <-keepalive.C:
			if _, err := fmt.Fprint(w, ": keepalive\n\n"); err != nil {
				return
			}
			if err := flusher.Flush(); err != nil {
				return
			}
			keepalive.Reset(15 * time.Second)
		}
		if lost && notifications == nil && hints == nil {
			// The last wake-up source is gone; read the events by polling again.
			poll.Reset(eventPollInterval)
		}
		if !woke {
			continue
		}
		select {
		case <-r.Context().Done():
			return
		case <-time.After(eventWakeDelay):
		}
	}
}

func (s *Server) replayRunEvents(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	id := r.PathValue("run_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("run_id"), id))
		return
	}
	after, problem := readQueryInt(r, "after_seq", 0, 0, int(^uint(0)>>1))
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	limit, problem := readQueryInt(r, "limit", 100, 1, 500)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	rows, err := s.store.ReplayRunEvents(r.Context(), principal(user), id, int64(after), limit)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	events := make([]map[string]any, 0, len(rows))
	last := int64(after)
	var earliest *int64
	for _, row := range rows {
		payload := map[string]json.RawMessage{}
		if err := json.Unmarshal(row.Payload, &payload); err != nil {
			writeDetail(w, 500, "数据库错误", nil)
			return
		}
		event := make(map[string]any, len(payload)+6)
		for k, v := range payload {
			event[k] = v
		}
		event["id"] = row.Seq
		event["seq"] = row.Seq
		event["run_id"] = id
		event["attempt"] = row.Attempt
		event["type"] = row.Type
		event["payload"] = payload
		events = append(events, event)
		last = row.Seq
	}
	if len(rows) > 0 {
		earliest = &rows[0].Seq
	}
	writeJSON(w, 200, map[string]any{"events": events, "last_seq": last, "has_more": len(rows) == limit, "earliest_seq": earliest})
}
