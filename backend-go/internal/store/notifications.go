package store

import (
	"context"
	"errors"
	"fmt"
	"github.com/woyin/RDTools/backend-go/internal/outboundhttp"
	"net/http"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
)

// In-app notifications and their channels. The reference is
// app/notifications/router.py plus service.py.
var (
	// ErrNotificationNotFound reports a notification the caller cannot see.
	ErrNotificationNotFound = errors.New("notification not found")
	// ErrChannelNotFound reports a missing notification channel.
	ErrChannelNotFound = errors.New("notification channel not found")
)

// Notification mirrors the columns NotificationResponse exposes.
type Notification struct {
	ID                string
	ProjectID         string
	ChannelID         *string
	RecipientID       *string
	Title             string
	Message           string
	Status            string
	ProviderResponse  *string
	SentAt            *time.Time
	ReadAt            *time.Time
	RelatedEntityType *string
	RelatedEntityID   *string
	CreatedAt         time.Time
	UpdatedAt         time.Time
}

const notificationColumns = `id::text, project_id::text, channel_id::text, recipient_id::text,
	title, message, status, provider_response, sent_at, read_at,
	related_entity_type, related_entity_id::text, created_at, updated_at`

func scanNotification(row pgx.Row) (Notification, error) {
	var item Notification
	err := row.Scan(&item.ID, &item.ProjectID, &item.ChannelID, &item.RecipientID,
		&item.Title, &item.Message, &item.Status, &item.ProviderResponse, &item.SentAt, &item.ReadAt,
		&item.RelatedEntityType, &item.RelatedEntityID, &item.CreatedAt, &item.UpdatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return Notification{}, ErrNotificationNotFound
	}
	return item, err
}

// Notifications ports notifications.router.list_notifications: the caller sees
// their own rows plus project broadcasts (recipient_id IS NULL).
func (s *Store) Notifications(
	ctx context.Context, q Querier, projectID, userID string, limit, offset int,
) ([]Notification, error) {
	rows, err := q.Query(ctx,
		`SELECT `+notificationColumns+` FROM notifications
		 WHERE project_id = $1::uuid AND (recipient_id IS NULL OR recipient_id = $2::uuid)
		 ORDER BY created_at DESC, id DESC LIMIT $3 OFFSET $4`, projectID, userID, limit, offset)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	items := []Notification{}
	for rows.Next() {
		item, err := scanNotification(rows)
		if err != nil {
			return nil, err
		}
		items = append(items, item)
	}
	return items, rows.Err()
}

// UnreadCount ports notifications.router.unread_count: only rows addressed to
// the caller count; broadcasts keep their NULL recipient.
func (s *Store) UnreadCount(ctx context.Context, q Querier, projectID, userID string) (int, error) {
	var count int
	err := q.QueryRow(ctx,
		`SELECT count(*) FROM notifications
		 WHERE project_id = $1::uuid AND recipient_id = $2::uuid AND read_at IS NULL`,
		projectID, userID).Scan(&count)
	return count, err
}

// MarkNotificationRead ports notifications.router.mark_notification_read.
func (s *Store) MarkNotificationRead(ctx context.Context, q Querier, id, userID string) error {
	item, err := scanNotification(q.QueryRow(ctx,
		`SELECT `+notificationColumns+` FROM notifications WHERE id = $1::uuid`, id))
	if err != nil {
		return err
	}
	if item.RecipientID == nil || *item.RecipientID != userID {
		return ErrNotificationNotFound
	}
	if item.ReadAt != nil {
		return nil
	}
	_, err = q.Exec(ctx, `UPDATE notifications SET read_at = now(), updated_at = now() WHERE id = $1::uuid`, id)
	return err
}

// MarkAllNotificationsRead ports notifications.router.mark_all_read.
func (s *Store) MarkAllNotificationsRead(ctx context.Context, q Querier, projectID, userID string) (int64, error) {
	tag, err := q.Exec(ctx,
		`UPDATE notifications SET read_at = now(), updated_at = now()
		 WHERE project_id = $1::uuid AND recipient_id = $2::uuid AND read_at IS NULL`, projectID, userID)
	if err != nil {
		return 0, err
	}
	return tag.RowsAffected(), nil
}

// NotificationChannel mirrors one notification_channels row.
type NotificationChannel struct {
	ID          string
	ProjectID   string
	Name        string
	ChannelType string
	Target      *string
	IsActive    bool
	CreatedAt   time.Time
	UpdatedAt   time.Time
}

const notificationChannelColumns = `id::text, project_id::text, name, channel_type, target,
	is_active, created_at, updated_at`

func scanNotificationChannel(row pgx.Row) (NotificationChannel, error) {
	var channel NotificationChannel
	err := row.Scan(&channel.ID, &channel.ProjectID, &channel.Name, &channel.ChannelType,
		&channel.Target, &channel.IsActive, &channel.CreatedAt, &channel.UpdatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return NotificationChannel{}, ErrChannelNotFound
	}
	return channel, err
}

// NotificationChannels ports notifications.router.list_channels.
func (s *Store) NotificationChannels(
	ctx context.Context, q Querier, projectID string, limit, offset int,
) ([]NotificationChannel, error) {
	rows, err := q.Query(ctx,
		`SELECT `+notificationChannelColumns+` FROM notification_channels
		 WHERE project_id = $1::uuid ORDER BY created_at DESC, id DESC LIMIT $2 OFFSET $3`,
		projectID, limit, offset)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	channels := []NotificationChannel{}
	for rows.Next() {
		channel, err := scanNotificationChannel(rows)
		if err != nil {
			return nil, err
		}
		channels = append(channels, channel)
	}
	return channels, rows.Err()
}

// NotificationChannelByID loads one channel.
func (s *Store) NotificationChannelByID(ctx context.Context, q Querier, id string) (NotificationChannel, error) {
	return scanNotificationChannel(q.QueryRow(ctx,
		`SELECT `+notificationChannelColumns+` FROM notification_channels WHERE id = $1::uuid`, id))
}

// CreateNotificationChannel ports notifications.router.create_channel.
func (s *Store) CreateNotificationChannel(
	ctx context.Context, q Querier, projectID, name, channelType string, target *string, isActive bool,
) (NotificationChannel, error) {
	return scanNotificationChannel(q.QueryRow(ctx,
		`INSERT INTO notification_channels (id, project_id, name, channel_type, target, is_active)
		 VALUES (gen_random_uuid(), $1::uuid, $2, $3, $4, $5) RETURNING `+notificationChannelColumns,
		projectID, name, channelType, target, isActive))
}

// ChannelUpdate carries the fields PUT /notifications/channels/{id} may change.
type ChannelUpdate struct {
	Name        *string
	ChannelType *string
	SetTarget   bool
	Target      *string
	IsActive    *bool
}

// UpdateNotificationChannel ports notifications.router.update_channel.
func (s *Store) UpdateNotificationChannel(
	ctx context.Context, q Querier, id string, update ChannelUpdate,
) (NotificationChannel, error) {
	sets := []string{}
	args := []any{id}
	if update.Name != nil {
		args = append(args, *update.Name)
		sets = append(sets, fmt.Sprintf("name = $%d", len(args)))
	}
	if update.ChannelType != nil {
		args = append(args, *update.ChannelType)
		sets = append(sets, fmt.Sprintf("channel_type = $%d", len(args)))
	}
	if update.SetTarget {
		args = append(args, update.Target)
		sets = append(sets, fmt.Sprintf("target = $%d", len(args)))
	}
	if update.IsActive != nil {
		args = append(args, *update.IsActive)
		sets = append(sets, fmt.Sprintf("is_active = $%d", len(args)))
	}
	if len(sets) == 0 {
		return s.NotificationChannelByID(ctx, q, id)
	}
	sets = append(sets, "updated_at = now()")
	return scanNotificationChannel(q.QueryRow(ctx,
		`UPDATE notification_channels SET `+strings.Join(sets, ", ")+` WHERE id = $1::uuid RETURNING `+notificationChannelColumns,
		args...))
}

// CreateNotificationParams is the payload POST /notifications/ accepts.
type CreateNotificationParams struct {
	ProjectID   string
	ChannelID   *string
	RecipientID *string
	Title       string
	Message     string
}

// CreateNotification ports notifications.router.send_notification plus
// service.create_notification: resolve the channel, decide the delivery result,
// then insert the row in one transaction.
func (s *Store) CreateNotification(ctx context.Context, in CreateNotificationParams) (Notification, error) {
	return s.createNotification(ctx, in, outboundhttp.Client)
}

func (s *Store) createNotification(ctx context.Context, in CreateNotificationParams, factory func(context.Context, string) (*http.Client, error)) (Notification, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return Notification{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()

	var channel *NotificationChannel
	if in.ChannelID != nil {
		loaded, err := s.NotificationChannelByID(ctx, tx, *in.ChannelID)
		if err != nil {
			return Notification{}, err
		}
		channel = &loaded
	} else {
		loaded, err := scanNotificationChannel(tx.QueryRow(ctx,
			`SELECT `+notificationChannelColumns+` FROM notification_channels
			 WHERE project_id = $1::uuid AND channel_type = 'in_app' AND is_active = true LIMIT 1`,
			in.ProjectID))
		switch {
		case err == nil:
			channel = &loaded
		case errors.Is(err, ErrChannelNotFound):
			channel = nil
		default:
			return Notification{}, err
		}
	}

	status := "sent"
	var provider *string
	sentAt := "now()"
	var channelID *string
	message := ""
	switch {
	case channel == nil:
		message = "delivered in-app without explicit channel"
	case !channel.IsActive:
		status = "failed"
		sentAt = "NULL"
		channelID = &channel.ID
		message = fmt.Sprintf("channel inactive: %s", channel.Name)
	case channel.ChannelType == "in_app":
		channelID = &channel.ID
		message = fmt.Sprintf("delivered via in_app:%s", channel.Name)
	case channel.ChannelType == "email":
		status = "failed"
		sentAt = "NULL"
		channelID = &channel.ID
		message = "email delivery requires an external mail provider"
	case channel.ChannelType == "webhook" || channel.ChannelType == "slack":
		channelID = &channel.ID
		status = "pending"
		sentAt = "NULL"
	default:
		status = "failed"
		sentAt = "NULL"
		channelID = &channel.ID
		message = fmt.Sprintf("unsupported channel type: %s", channel.ChannelType)
	}
	provider = &message

	sql := `INSERT INTO notifications (id, project_id, channel_id, recipient_id, title, message,
		status, provider_response, sent_at)
		 VALUES (gen_random_uuid(), $1::uuid, $2::uuid, $3::uuid, $4, $5, $6, $7, ` + sentAt + `)
		 RETURNING ` + notificationColumns
	item, err := scanNotification(tx.QueryRow(ctx, sql,
		in.ProjectID, channelID, in.RecipientID, in.Title, in.Message, status, provider))
	if err != nil {
		return Notification{}, err
	}
	if status == "pending" {
		status, message := deliverNotificationHTTP(ctx, item, *channel, factory)
		item, err = scanNotification(tx.QueryRow(ctx, `UPDATE notifications SET status=$2::text,provider_response=$3,sent_at=CASE WHEN $2::text='sent' THEN now() ELSE NULL END,updated_at=now() WHERE id=$1::uuid RETURNING `+notificationColumns, item.ID, status, message))
		if err != nil {
			return Notification{}, err
		}
	}
	return item, tx.Commit(ctx)
}
