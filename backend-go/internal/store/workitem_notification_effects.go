package store

import (
	"context"
	"github.com/jackc/pgx/v5"
)

func NotificationChannelEnabledTx(ctx context.Context, tx pgx.Tx, user, event, project, channel string) (bool, error) {
	return commentChannelEnabled(ctx, tx, user, event, project, channel)
}
func InsertWorkItemNotificationTx(ctx context.Context, tx pgx.Tx, project, user, event, title, message, prefix, itemID string, email CommentEmailConfig) error {
	return commentNotify(ctx, tx, project, user, event, title, message, prefix, Comment{EntityType: "work_item", EntityID: itemID}, email)
}
