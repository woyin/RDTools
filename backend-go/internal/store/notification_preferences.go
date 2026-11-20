package store

import (
	"context"
	"github.com/jackc/pgx/v5"
	"time"
)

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
func (s *Store) NotificationPreference(ctx context.Context, id string) (NotificationPreference, error) {
	return scanPreference(s.pool.QueryRow(ctx, `SELECT `+preferenceColumns+` FROM notification_preferences WHERE id=$1::uuid`, id))
}
func (s *Store) CreateNotificationPreference(ctx context.Context, p NotificationPreference) (NotificationPreference, error) {
	return scanPreference(s.pool.QueryRow(ctx, `INSERT INTO notification_preferences (id,user_id,event_type,channels,project_id,enabled) VALUES(gen_random_uuid(),$1::uuid,$2,$3,$4::uuid,$5) RETURNING `+preferenceColumns, p.UserID, p.EventType, p.Channels, p.ProjectID, p.Enabled))
}
func (s *Store) UpdateNotificationPreference(ctx context.Context, p NotificationPreference, enabled any) (NotificationPreference, error) {
	return scanPreference(s.pool.QueryRow(ctx, `UPDATE notification_preferences SET channels=$2,enabled=$3,updated_at=now() WHERE id=$1::uuid RETURNING `+preferenceColumns, p.ID, p.Channels, enabled))
}
func (s *Store) DeleteNotificationPreference(ctx context.Context, id string) error {
	_, err := s.pool.Exec(ctx, `DELETE FROM notification_preferences WHERE id=$1::uuid`, id)
	return err
}
