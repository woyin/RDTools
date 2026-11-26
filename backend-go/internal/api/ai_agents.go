package api

import (
	"encoding/json"
	"fmt"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterAIAgentsRoutes registers /api/v1/ai/agents endpoints for durable runs, streaming and retry.
func (s *Server) RegisterAIAgentsRoutes(mux *http.ServeMux) {
	const base = "/api/v1/ai/agents"
	mux.HandleFunc("POST "+base+"/run", func(w http.ResponseWriter, r *http.Request) { s.createAgentRun(w, r, false, nil) })
	s.registerAgentRunRoutes(mux, base, false)
	mux.HandleFunc("GET "+base+"/runs/{run_id}/stream", s.streamAgentRun)
	mux.HandleFunc("POST "+base+"/runs/{run_id}/retry", func(w http.ResponseWriter, r *http.Request) { s.changeAgentRun(w, r, false, true) })
}

func (s *Server) registerAgentRunRoutes(mux *http.ServeMux, base string, coding bool) {
	mux.HandleFunc("GET "+base+"/runs", func(w http.ResponseWriter, r *http.Request) { s.listAgentRuns(w, r, coding) })
	mux.HandleFunc("GET "+base+"/runs/{run_id}", func(w http.ResponseWriter, r *http.Request) { s.getAgentRun(w, r, coding) })
	mux.HandleFunc("POST "+base+"/runs/{run_id}/cancel", func(w http.ResponseWriter, r *http.Request) { s.changeAgentRun(w, r, coding, false) })
}

var agentOperationPattern = regexp.MustCompile("^[a-zA-Z0-9_.:-]{1,100}$")

func (s *Server) createAgentRun(w http.ResponseWriter, r *http.Request, coding bool, agents []CodingAgentInfo) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	var in store.AgentRunInput
	var body map[string]json.RawMessage
	raw := readBody(r)
	if json.Unmarshal(raw, &body) != nil || body == nil || json.Unmarshal(raw, &in) != nil {
		writeDetail(w, 422, "请求参数无效", nil)
		return
	}
	projectRoute := r.PathValue("project_id") != ""
	if projectRoute {
		project := r.PathValue("project_id")
		if !uuidPattern.MatchString(project) {
			writeFieldErrors(w, uuidField(pathLoc("project_id"), project))
			return
		}
		in.Project = &project
	}
	for _, entry := range []struct {
		key   string
		value *string
	}{{"project_id", in.Project}, {"repository_id", in.Repository}, {"work_item_id", in.WorkItem}} {
		if entry.value != nil {
			if !uuidPattern.MatchString(*entry.value) {
				writeFieldErrors(w, uuidField([]any{"body", entry.key}, *entry.value))
				return
			}
			*entry.value = strings.ToLower(*entry.value)
		}
	}
	if coding {
		if !s.aiAgentValidateCodingRun(w, &in, projectRoute, agents) {
			return
		}
	} else if !aiAgentValidateDurableRun(w, &in) {
		return
	}
	run, err := s.store.CreateAgentRun(r.Context(), principal(user), in, coding, projectRoute)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	store.NormalizeAgentRun(run.Data, coding)
	writeJSON(w, 201, run.Data)
}

func (s *Server) listAgentRuns(w http.ResponseWriter, r *http.Request, coding bool) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	limit, problem := readQueryInt(r, "limit", 50, 1, 200)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	var project, repo *string
	for _, entry := range []struct {
		key    string
		target **string
	}{{"project_id", &project}, {"repository_id", &repo}} {
		values, exists := r.URL.Query()[entry.key]
		if !exists {
			continue
		}
		value := values[0]
		if !uuidPattern.MatchString(value) {
			writeFieldErrors(w, uuidField([]any{"query", entry.key}, value))
			return
		}
		*entry.target = &value
	}
	if coding && project == nil {
		writeDetail(w, 422, "project_id 为必填项", nil)
		return
	}
	if !coding {
		repo = nil
	}
	runs, err := s.store.ListAgentRuns(r.Context(), principal(user), project, repo, limit, coding)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	for _, run := range runs {
		store.NormalizeAgentRun(run, coding)
	}
	writeJSON(w, 200, map[string]any{"items": runs, "total": len(runs)})
}

func agentRunID(w http.ResponseWriter, r *http.Request) string {
	id := r.PathValue("run_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("run_id"), id))
		return ""
	}
	return strings.ToLower(id)
}

func (s *Server) getAgentRun(w http.ResponseWriter, r *http.Request, coding bool) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	id := agentRunID(w, r)
	if id == "" {
		return
	}
	action := authz.ActionView
	if coding {
		action = authz.ActionAdminister
	}
	run, err := s.store.AgentRun(r.Context(), principal(user), id, coding, action)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	store.NormalizeAgentRun(run.Data, coding)
	writeJSON(w, 200, run.Data)
}

func (s *Server) changeAgentRun(w http.ResponseWriter, r *http.Request, coding, retry bool) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	id := agentRunID(w, r)
	if id == "" {
		return
	}
	run, err := s.store.ChangeAgentRun(r.Context(), principal(user), id, coding, retry)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if coding {
		store.NormalizeAgentRun(run, true)
	}
	writeJSON(w, 200, run)
}

// streamAgentRun replays authorized SSE events from the higher of after_seq and Last-Event-ID. It ends after draining the backlog for completed, failed, cancelled or approval-blocked runs.
func (s *Server) streamAgentRun(w http.ResponseWriter, r *http.Request) {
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
	cursor := int64(after)
	if last, err := strconv.ParseInt(r.Header.Get("Last-Event-ID"), 10, 64); err == nil {
		cursor = max(cursor, last)
	}
	ctx, p := r.Context(), principal(user)
	if _, err := s.store.AgentRun(ctx, p, id, false, authz.ActionView); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	hints, closeHints := s.store.SubscribeRunHints(ctx, id)
	defer closeHints()
	w.Header().Set("Content-Type", "text/event-stream")
	w.Header().Set("Cache-Control", "no-cache")
	w.Header().Set("X-Accel-Buffering", "no")
	flusher := http.NewResponseController(w)
	if flusher.Flush() != nil {
		return
	}
	poll := time.NewTicker(time.Second)
	defer poll.Stop()
	keepalive := time.NewTicker(15 * time.Second)
	defer keepalive.Stop()
	for {
		state, err := s.store.AgentRun(ctx, p, id, false, authz.ActionView)
		if err != nil {
			return
		}
		events, err := s.store.ReplayRunEvents(ctx, p, id, cursor, 200)
		if err != nil {
			return
		}
		for _, event := range events {
			data := map[string]any{}
			if json.Unmarshal(event.Payload, &data) != nil || data == nil {
				return
			}
			data["seq"], data["attempt"], data["type"], data["run_id"], data["payload"] = event.Seq, event.Attempt, event.Type, id, event.Payload
			message, err := json.Marshal(data)
			if err != nil {
				return
			}
			if _, err = fmt.Fprintf(w, "id: %d\ndata: %s\n\n", event.Seq, message); err != nil || flusher.Flush() != nil {
				return
			}
			cursor = event.Seq
		}
		if len(events) == 200 {
			continue
		}
		switch state.Data["status"] {
		case "completed", "failed", "cancelled", "awaiting_approval":
			return
		}
		select {
		case <-ctx.Done():
			return
		case _, open := <-hints:
			if !open {
				hints = nil
			}
		case <-poll.C:
		case <-keepalive.C:
			if _, err := fmt.Fprint(w, ": keepalive\n\n"); err != nil || flusher.Flush() != nil {
				return
			}
		}
	}
}

func (s *Server) aiAgentValidateCodingRun(w http.ResponseWriter, in *store.AgentRunInput, projectRoute bool, agents []CodingAgentInfo) bool {
	if (!projectRoute && in.Repository == nil) || len([]rune(in.Prompt)) > 20000 || strings.TrimSpace(in.Prompt) == "" {
		writeDetail(w, 422, "编码任务需要仓库和有效的 prompt", nil)
		return false
	}
	if in.Operation != nil {
		if !uuidPattern.MatchString(*in.Operation) {
			writeFieldErrors(w, uuidField([]any{"body", "operation_id"}, *in.Operation))
			return false
		}
		*in.Operation = strings.ToLower(*in.Operation)
	}
	if in.Timeout == nil {
		timeout := 1800
		in.Timeout = &timeout
	}
	if *in.Timeout < 60 || *in.Timeout > 14400 {
		writeDetail(w, 422, "timeout_seconds 必须在 60 到 14400 之间", nil)
		return false
	}
	if err := resolveCodingAgent(in, agents); err != nil {
		s.writeWorkItemError(w, err)
		return false
	}
	in.Goal, in.Context, in.Mode, in.MaxSteps = "", nil, "", nil
	return true
}

func aiAgentValidateDurableRun(w http.ResponseWriter, in *store.AgentRunInput) bool {
	in.Goal = strings.TrimSpace(in.Goal)
	if in.Goal == "" || (in.Mode != "" && in.Mode != "auto" && in.Mode != "durable") || (in.Operation != nil && !agentOperationPattern.MatchString(*in.Operation)) {
		writeDetail(w, 422, "Agent 运行参数无效", nil)
		return false
	}
	if in.Context != nil {
		text := strings.TrimSpace(*in.Context)
		in.Context = nil
		if text != "" {
			in.Context = &text
		}
	}
	if in.MaxSteps == nil {
		steps := 8
		in.MaxSteps = &steps
	}
	if *in.MaxSteps < 1 || *in.MaxSteps > 20 {
		writeDetail(w, 422, "max_steps 必须在 1 到 20 之间", nil)
		return false
	}
	in.Mode, in.Agent, in.Prompt, in.Timeout = "durable", nil, "", nil
	return true
}
