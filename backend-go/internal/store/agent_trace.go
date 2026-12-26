package store

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// AgentRunFilter narrows the cross-run listing exposed by GET /api/v1/agent-runs.
type AgentRunFilter struct {
	ProjectID string
	Status    string
	ErrorCode string
	From      *time.Time
	To        *time.Time
	Limit     int
}

// resolveAgentRun reports which table owns id together with its owner and project.
func (s *Store) resolveAgentRun(ctx context.Context, id string) (coding bool, owner string, project *string, approval *string, err error) {
	err = s.pool.QueryRow(ctx, `SELECT user_id::text, project_id::text, approval_request_id::text FROM agent_runs WHERE id=$1::uuid`, id).Scan(&owner, &project, &approval)
	if err == nil {
		return false, owner, project, approval, nil
	}
	if !errors.Is(err, pgx.ErrNoRows) {
		return false, "", nil, nil, err
	}
	err = s.pool.QueryRow(ctx, `SELECT user_id::text, project_id::text FROM coding_agent_runs WHERE id=$1::uuid`, id).Scan(&owner, &project)
	if err == nil {
		return true, owner, project, nil, nil
	}
	if errors.Is(err, pgx.ErrNoRows) {
		return false, "", nil, nil, agentRule(404, "运行不存在")
	}
	return false, "", nil, nil, err
}

// authorizeAgentRun grants the run owner access and otherwise requires project
// permission plus the caller's strict organization scope.
func (s *Store) authorizeAgentRun(ctx context.Context, p authz.Principal, owner string, project *string, action string) error {
	if owner == p.UserID {
		if project != nil {
			if err := s.ensureOrgProject(ctx, p, *project); err != nil {
				return err
			}
		}
		return nil
	}
	if project == nil {
		return authz.ErrPermissionDenied
	}
	if err := authz.EnsureProjectPermission(ctx, s, p, project, authz.ResourceProjects, action); err != nil {
		return err
	}
	return s.ensureOrgProject(ctx, p, *project)
}

// redactedText masks secret-looking content and truncates oversized strings.
func redactedText(value *string) any {
	if value == nil {
		return nil
	}
	return RedactAgentValue(*value)
}

// AgentRunTrace returns the full run lineage: steps, attempts, approvals,
// artifacts and a summary. Secrets in step text, arguments and event payloads
// are masked before the payload leaves the store.
func (s *Store) AgentRunTrace(ctx context.Context, p authz.Principal, id string) (map[string]any, error) {
	coding, owner, project, approval, err := s.resolveAgentRun(ctx, id)
	if err != nil {
		return nil, err
	}
	if err := s.authorizeAgentRun(ctx, p, owner, project, authz.ActionView); err != nil {
		return nil, err
	}
	run, err := getAgentRun(ctx, s.pool, id, coding, true)
	if err != nil {
		return nil, err
	}
	NormalizeAgentRun(run.Data, coding)
	delete(run.Data, "steps")
	delete(run.Data, "events")
	for key, value := range run.Data {
		run.Data[key] = RedactAgentValue(value)
	}
	steps, err := s.agentRunSteps(ctx, id, coding)
	if err != nil {
		return nil, err
	}
	attempts, retries, err := s.agentRunAttempts(ctx, id, coding)
	if err != nil {
		return nil, err
	}
	approvals, err := s.agentRunApprovals(ctx, project, id, approval, coding)
	if err != nil {
		return nil, err
	}
	artifacts, err := s.agentRunArtifacts(ctx, id, coding)
	if err != nil {
		return nil, err
	}
	// Cost and token usage require the explicit ai_finops read grant; a run owner
	// or plain projects.view member must not see them.
	var tokens any
	var cost any
	if authz.CanViewFinOps(ctx, s, p, project) == nil {
		var totalTokens int64
		var totalCost float64
		if err := s.pool.QueryRow(ctx, `SELECT COALESCE(SUM(u.total_tokens),0), COALESCE(SUM(u.cost_usd),0)::float8 FROM ai_usage_records u WHERE u.run_id=$1::uuid OR u.job_id IN (SELECT id FROM execution_jobs WHERE agent_run_id=$1::uuid OR coding_run_id=$1::uuid)`, id).Scan(&totalTokens, &totalCost); err != nil {
			return nil, err
		}
		tokens = totalTokens
		cost = totalCost
	}
	failedSteps := 0
	for _, step := range steps {
		if step["error"] != nil && step["error"] != "" {
			failedSteps++
		}
	}
	return map[string]any{
		"run":       run.Data,
		"steps":     steps,
		"attempts":  attempts,
		"approvals": approvals,
		"artifacts": artifacts,
		"summary": map[string]any{
			"duration_ms":       agentRunDurationMS(run.Data),
			"step_count":        len(steps),
			"failed_step_count": failedSteps,
			"retry_count":       retries,
			"total_tokens":      tokens,
			"cost_usd":          cost,
		},
	}, nil
}

// agentRunDurationMS derives the wall-clock duration from the run timestamps.
func agentRunDurationMS(run map[string]any) int64 {
	parse := func(key string) (time.Time, bool) {
		raw, ok := run[key].(string)
		if !ok || raw == "" {
			return time.Time{}, false
		}
		for _, layout := range []string{time.RFC3339Nano, time.RFC3339, "2006-01-02T15:04:05.999999", "2006-01-02T15:04:05"} {
			if parsed, err := time.Parse(layout, raw); err == nil {
				return parsed, true
			}
		}
		return time.Time{}, false
	}
	start, ok := parse("started_at")
	if !ok {
		if start, ok = parse("created_at"); !ok {
			return 0
		}
	}
	end, ok := parse("finished_at")
	if !ok {
		end = time.Now().UTC()
	}
	if end.Before(start) {
		return 0
	}
	return end.Sub(start).Milliseconds()
}

// agentRunSteps returns the durable step list for an agent run; coding runs keep
// their lineage in events instead.
func (s *Store) agentRunSteps(ctx context.Context, id string, coding bool) ([]map[string]any, error) {
	out := []map[string]any{}
	if coding {
		return out, nil
	}
	rows, err := s.pool.Query(ctx, `SELECT index, thought, tool, arguments_json, observation, error, created_at, job_id::text, attempt_id::text, effect_attempt_id::text FROM agent_run_steps WHERE run_id=$1::uuid ORDER BY index, created_at, id`, id)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var index int
		var thought, tool, args, observation, stepErr *string
		var created time.Time
		var job, attempt, effect *string
		if err := rows.Scan(&index, &thought, &tool, &args, &observation, &stepErr, &created, &job, &attempt, &effect); err != nil {
			return nil, err
		}
		var parsedArgs any
		if args != nil {
			parsedArgs = agentJSON(*args)
		}
		out = append(out, map[string]any{
			"index":             index,
			"thought":           redactedText(thought),
			"tool":              redactedText(tool),
			"arguments":         RedactAgentValue(parsedArgs),
			"observation":       redactedText(observation),
			"error":             redactedText(stepErr),
			"created_at":        created.UTC().Format(time.RFC3339),
			"job_id":            job,
			"attempt_id":        attempt,
			"effect_attempt_id": effect,
		})
	}
	return out, rows.Err()
}

// agentRunAttempts lists the execution attempts linked to the run and counts retries.
func (s *Store) agentRunAttempts(ctx context.Context, id string, coding bool) ([]map[string]any, int, error) {
	column := "agent_run_id"
	if coding {
		column = "coding_run_id"
	}
	rows, err := s.pool.Query(ctx, `SELECT a.id::text, a.job_id::text, a.status, a.started_at, a.finished_at, COALESCE(a.error_code,''), GREATEST(a.attempt-1,0) FROM execution_attempts a JOIN execution_jobs j ON j.id=a.job_id WHERE j.`+column+`=$1::uuid ORDER BY a.started_at NULLS LAST, a.created_at, a.id`, id)
	if err != nil {
		return nil, 0, err
	}
	defer rows.Close()
	out := []map[string]any{}
	retries := 0
	for rows.Next() {
		var attemptID, jobID, status, code string
		var started, finished *time.Time
		var retry int
		if err := rows.Scan(&attemptID, &jobID, &status, &started, &finished, &code, &retry); err != nil {
			return nil, 0, err
		}
		retries += retry
		out = append(out, map[string]any{
			"id":          attemptID,
			"job_id":      jobID,
			"status":      status,
			"started_at":  nullableTimestamp(started),
			"finished_at": nullableTimestamp(finished),
			"error_code":  code,
			"retry_count": retry,
		})
	}
	return out, retries, rows.Err()
}

// agentRunApprovals lists approvals bound to the run, its jobs, or the run's
// recorded approval request.
func (s *Store) agentRunApprovals(ctx context.Context, project *string, id string, approval *string, coding bool) ([]map[string]any, error) {
	out := []map[string]any{}
	if project == nil {
		return out, nil
	}
	column := "agent_run_id"
	if coding {
		column = "coding_run_id"
	}
	rows, err := s.pool.Query(ctx, `SELECT ar.id::text, ar.entity_type, ar.entity_id::text, ar.title, ar.status, ar.requester_id::text, ar.approver_id::text, ar.decided_at, ar.created_at FROM approval_requests ar WHERE ar.project_id=$1::uuid AND (ar.entity_id=$2::uuid OR ar.id=$3::uuid OR ar.entity_id IN (SELECT id FROM execution_jobs WHERE `+column+`=$2::uuid)) ORDER BY ar.created_at DESC, ar.id DESC LIMIT 50`, *project, id, approval)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var approvalID, entityType, title, status, requester string
		var entityID, approver *string
		var decidedAt, createdAt *time.Time
		if err := rows.Scan(&approvalID, &entityType, &entityID, &title, &status, &requester, &approver, &decidedAt, &createdAt); err != nil {
			return nil, err
		}
		out = append(out, map[string]any{
			"id":           approvalID,
			"entity_type":  entityType,
			"entity_id":    entityID,
			"title":        RedactAgentValue(title),
			"status":       status,
			"requester_id": requester,
			"approver_id":  approver,
			"decided_at":   nullableTimestamp(decidedAt),
			"created_at":   nullableTimestamp(createdAt),
		})
	}
	return out, rows.Err()
}

// agentRunArtifacts lists delivery artifacts produced by the run's attempts or
// bound to the coding run, with any published pull-request URL.
func (s *Store) agentRunArtifacts(ctx context.Context, id string, coding bool) ([]map[string]any, error) {
	column := "agent_run_id"
	if coding {
		column = "coding_run_id"
	}
	runFilter := "false"
	args := []any{id}
	if coding {
		runFilter = "da.run_id=$1::uuid"
	}
	rows, err := s.pool.Query(ctx, `SELECT da.id::text, da.kind, da.sha256, da.size_bytes, da.attempt_id::text, COALESCE(p.provider_pr_url,'') FROM delivery_artifacts da LEFT JOIN LATERAL (SELECT provider_pr_url FROM delivery_publication_intents WHERE artifact_id=da.id ORDER BY created_at DESC, id DESC LIMIT 1)p ON true WHERE (`+runFilter+` OR da.attempt_id IN (SELECT a.id FROM execution_attempts a JOIN execution_jobs j ON j.id=a.job_id WHERE j.`+column+`=$1::uuid)) ORDER BY da.created_at DESC, da.id DESC LIMIT 100`, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []map[string]any{}
	for rows.Next() {
		var artifactID, kind, sha string
		var size int
		var attemptID, prURL *string
		if err := rows.Scan(&artifactID, &kind, &sha, &size, &attemptID, &prURL); err != nil {
			return nil, err
		}
		item := map[string]any{
			"id":         artifactID,
			"kind":       kind,
			"url":        "",
			"sha256":     sha,
			"size_bytes": size,
			"attempt_id": attemptID,
		}
		if prURL != nil && *prURL != "" {
			item["pr_url"] = *prURL
		}
		out = append(out, item)
	}
	return out, rows.Err()
}

// AgentRunEvents replays persisted events for a run after the supplied sequence.
// Durable runs read run_events (type -> kind); coding runs read coding_agent_run_events.
func (s *Store) AgentRunEvents(ctx context.Context, p authz.Principal, id string, afterSeq int) ([]map[string]any, error) {
	coding, owner, project, _, err := s.resolveAgentRun(ctx, id)
	if err != nil {
		return nil, err
	}
	if err := s.authorizeAgentRun(ctx, p, owner, project, authz.ActionView); err != nil {
		return nil, err
	}
	out := []map[string]any{}
	if coding {
		rows, err := s.pool.Query(ctx, `SELECT id::text, run_id::text, seq, kind, payload, created_at FROM coding_agent_run_events WHERE run_id=$1::uuid AND seq>$2 ORDER BY seq LIMIT 500`, id, afterSeq)
		if err != nil {
			return nil, err
		}
		defer rows.Close()
		for rows.Next() {
			var eventID, runID, kind string
			var seq int
			var payload []byte
			var created time.Time
			if err := rows.Scan(&eventID, &runID, &seq, &kind, &payload, &created); err != nil {
				return nil, err
			}
			out = append(out, agentEventRow(eventID, runID, seq, kind, payload, created))
		}
		return out, rows.Err()
	}
	rows, err := s.pool.Query(ctx, `SELECT id::text, run_id::text, seq, type, payload, created_at FROM run_events WHERE run_id=$1::uuid AND seq>$2 ORDER BY seq LIMIT 500`, id, afterSeq)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var eventID, runID, kind string
		var seq int
		var payload []byte
		var created time.Time
		if err := rows.Scan(&eventID, &runID, &seq, &kind, &payload, &created); err != nil {
			return nil, err
		}
		out = append(out, agentEventRow(eventID, runID, seq, kind, payload, created))
	}
	return out, rows.Err()
}

// agentEventRow shapes one persisted event with its payload masked.
func agentEventRow(id, runID string, seq int, kind string, payload []byte, created time.Time) map[string]any {
	var parsed any
	if len(payload) > 0 {
		parsed = agentJSON(string(payload))
		if parsed == nil {
			parsed = RedactAgentValue(string(payload))
		}
	}
	return map[string]any{
		"id":         id,
		"run_id":     runID,
		"seq":        seq,
		"kind":       kind,
		"payload":    RedactAgentValue(parsed),
		"created_at": created.UTC().Format(time.RFC3339),
	}
}

// ListAgentRunsFiltered lists runs visible to the caller with status, error-code
// and time filters. A project filter requires project view permission and widens
// the listing beyond the caller's own runs; without it only owned runs appear.
func (s *Store) ListAgentRunsFiltered(ctx context.Context, p authz.Principal, f AgentRunFilter) ([]map[string]any, error) {
	if f.Limit <= 0 || f.Limit > 200 {
		f.Limit = 50
	}
	owner := p.UserID
	if f.ProjectID != "" {
		if err := authz.EnsureProjectPermission(ctx, s, p, &f.ProjectID, authz.ResourceProjects, authz.ActionView); err != nil {
			return nil, err
		}
		if err := s.ensureOrgProject(ctx, p, f.ProjectID); err != nil {
			return nil, err
		}
		owner = ""
	}
	rows, err := s.pool.Query(ctx, agentRunQuery(false, true)+` WHERE ($1='' OR r.user_id=$1::uuid) AND ($2='' OR r.project_id=nullif($2,'')::uuid) AND ($3='' OR r.status=$3) AND ($4='' OR COALESCE(r.error_code,'')=$4) AND ($5::timestamp IS NULL OR r.created_at>=$5) AND ($6::timestamp IS NULL OR r.created_at<=$6) ORDER BY r.created_at DESC,r.id DESC LIMIT $7`, owner, f.ProjectID, f.Status, f.ErrorCode, f.From, f.To, f.Limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []map[string]any{}
	for rows.Next() {
		var run AgentRun
		if err := rows.Scan(&run.ID, &run.User, &run.Project, &run.Data); err != nil {
			return nil, err
		}
		NormalizeAgentRun(run.Data, false)
		for key, value := range run.Data {
			run.Data[key] = RedactAgentValue(value)
		}
		out = append(out, run.Data)
	}
	return out, rows.Err()
}
