package store

import (
	"context"
	"github.com/jackc/pgx/v5"
	"time"
)

// NotificationPreference is one notification_preferences row: whether a user
// receives an event type on the given channels, optionally for one project.
type NotificationPreference struct {
	ID        string
	UserID    string
	EventType string
	Channels  *string
	ProjectID *string
	Enabled   bool
	CreatedAt time.Time
	UpdatedAt time.Time
}

const preferenceColumns = `id::text,user_id::text,event_type,channels,project_id::text,enabled,created_at,updated_at`

func scanPreference(row pgx.Row) (NotificationPreference, error) {
	var p NotificationPreference
	err := row.Scan(&p.ID, &p.UserID, &p.EventType, &p.Channels, &p.ProjectID, &p.Enabled, &p.CreatedAt, &p.UpdatedAt)
	return p, err
}

// NotificationPreferences lists a user's preferences, newest first. It is a
// read-only single query with no permission check; the caller scopes userID.
func (s *Store) NotificationPreferences(ctx context.Context, userID string) ([]NotificationPreference, error) {
	rows, err := s.pool.Query(ctx, `SELECT `+preferenceColumns+` FROM notification_preferences WHERE user_id=$1::uuid ORDER BY created_at DESC`, userID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := make([]NotificationPreference, 0)
	for rows.Next() {
		p, err := scanPreference(rows)
		if err != nil {
			return nil, err
		}
		result = append(result, p)
	}
	return result, rows.Err()
}

// NotificationPreference loads one preference by id. It is read-only and
// performs no ownership check; the caller must authorize access.
func (s *Store) NotificationPreference(ctx context.Context, id string) (NotificationPreference, error) {
	return scanPreference(s.pool.QueryRow(ctx, `SELECT `+preferenceColumns+` FROM notification_preferences WHERE id=$1::uuid`, id))
}

// CreateNotificationPreference inserts a preference in a single statement
// and returns the stored row. It performs no permission check.
func (s *Store) CreateNotificationPreference(ctx context.Context, p NotificationPreference) (NotificationPreference, error) {
	return scanPreference(s.pool.QueryRow(ctx, `INSERT INTO notification_preferences (id,user_id,event_type,channels,project_id,enabled) VALUES(gen_random_uuid(),$1::uuid,$2,$3,$4::uuid,$5) RETURNING `+preferenceColumns, p.UserID, p.EventType, p.Channels, p.ProjectID, p.Enabled))
}

// UpdateNotificationPreference sets channels and enabled for p.ID in a single
// statement and bumps updated_at. It performs no ownership check.
func (s *Store) UpdateNotificationPreference(ctx context.Context, p NotificationPreference, enabled any) (NotificationPreference, error) {
	return scanPreference(s.pool.QueryRow(ctx, `UPDATE notification_preferences SET channels=$2,enabled=$3,updated_at=now() WHERE id=$1::uuid RETURNING `+preferenceColumns, p.ID, p.Channels, enabled))
}

// DeleteNotificationPreference removes a preference by id in a single
// statement. Deleting a missing id is not an error. The caller checks ownership.
func (s *Store) DeleteNotificationPreference(ctx context.Context, id string) error {
	_, err := s.pool.Exec(ctx, `DELETE FROM notification_preferences WHERE id=$1::uuid`, id)
	return err
}
