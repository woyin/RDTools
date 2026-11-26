package store

import (
	"context"
	"encoding/json"
	"errors"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"strconv"
	"strings"
)

// ProjectEvent represents a persisted project stream event.
type ProjectEvent struct {
	ActivityLog
	Sequence *int64
}

// ProjectEvents reads a project already authorized by the HTTP boundary.
func (s *Store) ProjectEvents(ctx context.Context, projectID string, after *string, limit int, recent bool) ([]ProjectEvent, error) {
	sql := `SELECT id::text,project_id::text,user_id::text,action,entity_type,entity_id::text,entity_title,details,created_at,project_sequence FROM activity_logs WHERE project_id=$1::uuid`
	args := []any{projectID}
	if !recent && after != nil {
		if sequence, err := strconv.ParseInt(*after, 10, 64); err == nil && sequence >= 0 {
			args = append(args, sequence)
			sql += ` AND project_sequence>$2`
		} else if raw := (*after)[strings.LastIndex(*after, "|")+1:]; strings.Contains(*after, "|") {
			// Legacy cursors are timestamp|UUID; malformed cursors replay from the start.
			var sequence *int64
			// Casting only values with the canonical UUID shape avoids a malformed-cursor SQL error.
			if len(raw) == 36 && raw[8] == '-' && raw[13] == '-' && raw[18] == '-' && raw[23] == '-' {
				err := s.pool.QueryRow(ctx, `SELECT project_sequence FROM activity_logs WHERE project_id=$1::uuid AND id::text=$2`, projectID, raw).Scan(&sequence)
				if err != nil && !errors.Is(err, pgx.ErrNoRows) {
					return nil, err
				}
				if sequence != nil {
					args = append(args, *sequence)
					sql += ` AND project_sequence>$2`
				}
			}
		}
	}
	if recent {
		sql += ` ORDER BY created_at DESC`
	} else {
		sql += ` ORDER BY project_sequence ASC,created_at ASC`
	}
	args = append(args, limit)
	sql += " LIMIT $" + strconv.Itoa(len(args))
	rows, err := s.pool.Query(ctx, sql, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := make([]ProjectEvent, 0)
	for rows.Next() {
		var e ProjectEvent
		if err := rows.Scan(&e.ID, &e.ProjectID, &e.UserID, &e.Action, &e.EntityType, &e.EntityID, &e.EntityTitle, &e.Details, &e.CreatedAt, &e.Sequence); err != nil {
			return nil, err
		}
		out = append(out, e)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	if recent {
		for i, j := 0, len(out)-1; i < j; i, j = i+1, j-1 {
			out[i], out[j] = out[j], out[i]
		}
	}
	return out, nil
}

// RunEvent represents a persisted event with a sequence within its run.
type RunEvent struct {
	Seq     int64
	Attempt int
	Type    string
	Payload json.RawMessage
}

// ReplayRunEvents reads persisted run events after the supplied sequence.
func (s *Store) ReplayRunEvents(ctx context.Context, p authz.Principal, runID string, after int64, limit int) ([]RunEvent, error) {
	var owner string
	var project *string
	err := s.pool.QueryRow(ctx, `SELECT user_id::text,project_id::text FROM agent_runs WHERE id=$1::uuid`, runID).Scan(&owner, &project)
	action := authz.ActionView
	if errors.Is(err, pgx.ErrNoRows) {
		action = authz.ActionAdminister
		err = s.pool.QueryRow(ctx, `SELECT user_id::text,project_id::text FROM coding_agent_runs WHERE id=$1::uuid`, runID).Scan(&owner, &project)
	}
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, RuleError{Status: 404, Detail: "Run not found"}
	}
	if err != nil {
		return nil, err
	}
	if owner != p.UserID {
		if project == nil {
			return nil, RuleError{Status: 403, Detail: "无权访问该运行"}
		}
		if err := authz.EnsureProjectPermission(ctx, s, p, project, authz.ResourceCodeAgent, action); err != nil {
			return nil, err
		}
	}
	rows, err := s.pool.Query(ctx, `SELECT seq,attempt,type,payload FROM run_events WHERE run_id=$1::uuid AND seq>$2 ORDER BY seq LIMIT $3`, runID, after, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := make([]RunEvent, 0)
	for rows.Next() {
		var e RunEvent
		if err := rows.Scan(&e.Seq, &e.Attempt, &e.Type, &e.Payload); err != nil {
			return nil, err
		}
		out = append(out, e)
	}
	return out, rows.Err()
}
