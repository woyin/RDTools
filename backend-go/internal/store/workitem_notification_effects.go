package store

import (
	"context"
	"github.com/jackc/pgx/v5"
)

// NotificationChannelEnabledTx reports whether the user enabled the channel for
// the event in that project. It runs in the caller's transaction and only
// reads.
func NotificationChannelEnabledTx(ctx context.Context, tx pgx.Tx, user, event, project, channel string) (bool, error) {
	return commentChannelEnabled(ctx, tx, user, event, project, channel)
}

// InsertWorkItemNotificationTx records one work_item notification inside the
// caller's transaction. The caller decides when to send mail through email.
func InsertWorkItemNotificationTx(ctx context.Context, tx pgx.Tx, project, user, event, title, message, prefix, itemID string, email CommentEmailConfig) error {
	return commentNotify(ctx, tx, project, user, event, title, message, prefix, Comment{EntityType: "work_item", EntityID: itemID}, email)
}
