package store

import (
	"context"
	"fmt"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// ActivityLog is one row of GET /activities/.
type ActivityLog struct {
	ID          string
	ProjectID   *string
	UserID      *string
	Action      string
	EntityType  string
	EntityID    string
	EntityTitle string
	Details     *string
	CreatedAt   time.Time
	UserName    *string
}

// ActivityQuery is one list request; Limit and Offset are already validated.
type ActivityQuery struct {
	ProjectID  string
	Limit      int
	Offset     int
	EntityType *string
	EntityID   *string
}

// ListActivities ports activity/router.py::list_activities: newest first with
// id as the tie-breaker, and the actor name falling back to the username.
func (s *Store) ListActivities(
	ctx context.Context, p authz.Principal, query ActivityQuery,
) ([]ActivityLog, error) {
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, &query.ProjectID,
		authz.ResourceAnalytics, authz.ActionView); err != nil {
		return nil, err
	}
	statement := `SELECT a.id::text, a.project_id::text, a.user_id::text, a.action,
		a.entity_type, a.entity_id::text, a.entity_title, a.details, a.created_at,
		COALESCE(NULLIF(u.full_name, ''), u.username)
		FROM activity_logs a LEFT JOIN users u ON u.id = a.user_id
		WHERE a.project_id = $1::uuid`
	args := []any{query.ProjectID}
	if query.EntityType != nil {
		args = append(args, *query.EntityType)
		statement += fmt.Sprintf(` AND a.entity_type = $%d`, len(args))
	}
	if query.EntityID != nil {
		args = append(args, *query.EntityID)
		statement += fmt.Sprintf(` AND a.entity_id = $%d::uuid`, len(args))
	}
	args = append(args, query.Limit, query.Offset)
	statement += fmt.Sprintf(` ORDER BY a.created_at DESC, a.id DESC LIMIT $%d OFFSET $%d`,
		len(args)-1, len(args))
	rows, err := s.pool.Query(ctx, statement, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	logs := make([]ActivityLog, 0, query.Limit)
	for rows.Next() {
		var entry ActivityLog
		if err := rows.Scan(&entry.ID, &entry.ProjectID, &entry.UserID, &entry.Action,
			&entry.EntityType, &entry.EntityID, &entry.EntityTitle, &entry.Details,
			&entry.CreatedAt, &entry.UserName); err != nil {
			return nil, err
		}
		logs = append(logs, entry)
	}
	return logs, rows.Err()
}
