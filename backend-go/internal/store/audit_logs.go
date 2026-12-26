package store

import (
	"context"
	"encoding/json"
	"fmt"
	"time"
)

// AuditLog represents one persisted audit entry.
type AuditLog struct {
	ID         string
	UserID     *string
	Action     string
	EntityType string
	EntityID   *string
	Changes    *string
	IPAddress  *string
	UserAgent  *string
	ActorType  string
	CreatedAt  time.Time
}

// AuditLogQuery carries filters and pagination for audit log reads.
type AuditLogQuery struct {
	ID         string
	Action     string
	EntityType string
	EntityID   string
	UserID     string
	DateFrom   *time.Time
	DateTo     *time.Time
	Limit      int
	Offset     int
}

// ListAuditLogs returns audit entries matching the query filters.
func (s *Store) ListAuditLogs(ctx context.Context, q AuditLogQuery) ([]AuditLog, error) {
	statement := `SELECT id::text,user_id::text,action,entity_type,entity_id,changes,ip_address,user_agent,actor_type,created_at FROM audit_logs WHERE true`
	args := []any{}
	for _, filter := range []struct{ column, value string }{{"id", q.ID}, {"action", q.Action}, {"entity_type", q.EntityType}, {"entity_id", q.EntityID}, {"user_id", q.UserID}} {
		if filter.value != "" {
			args = append(args, filter.value)
			statement += fmt.Sprintf(" AND %s=$%d", filter.column, len(args))
		}
	}
	if q.DateFrom != nil {
		args = append(args, *q.DateFrom)
		statement += fmt.Sprintf(" AND created_at >= $%d", len(args))
	}
	if q.DateTo != nil {
		args = append(args, *q.DateTo)
		statement += fmt.Sprintf(" AND created_at <= $%d", len(args))
	}
	args = append(args, q.Limit, q.Offset)
	statement += fmt.Sprintf(" ORDER BY created_at DESC,id DESC LIMIT $%d OFFSET $%d", len(args)-1, len(args))
	rows, err := s.pool.Query(ctx, statement, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := make([]AuditLog, 0)
	for rows.Next() {
		var row AuditLog
		if err := rows.Scan(&row.ID, &row.UserID, &row.Action, &row.EntityType, &row.EntityID, &row.Changes, &row.IPAddress, &row.UserAgent, &row.ActorType, &row.CreatedAt); err != nil {
			return nil, err
		}
		result = append(result, row)
	}
	return result, rows.Err()
}

// AuditEntry is one audit row a handler or store method wants persisted.
type AuditEntry struct {
	UserID     *string
	Action     string
	EntityType string
	EntityID   *string
	Changes    any
	ActorType  string
	IPAddress  *string
	UserAgent  *string
}

// RecordAudit inserts one audit row. Changes is marshalled to JSON unless it is
// already a string; a nil Changes writes NULL. ActorType defaults to "human".
func (s *Store) RecordAudit(ctx context.Context, entry AuditEntry) error {
	var changes *string
	switch value := entry.Changes.(type) {
	case nil:
	case string:
		changes = &value
	default:
		raw, err := json.Marshal(value)
		if err != nil {
			return err
		}
		text := string(raw)
		changes = &text
	}
	actor := entry.ActorType
	if actor == "" {
		actor = "human"
	}
	_, err := s.pool.Exec(ctx, `INSERT INTO audit_logs
		(id, user_id, action, entity_type, entity_id, changes, ip_address, user_agent, actor_type, created_at)
		VALUES (gen_random_uuid(), $1::uuid, $2, $3, $4, $5, $6, $7, $8, now())`,
		entry.UserID, entry.Action, entry.EntityType, entry.EntityID, changes, entry.IPAddress, entry.UserAgent, actor)
	return err
}
