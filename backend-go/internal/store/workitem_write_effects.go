package store

import (
	"context"
	"fmt"
	"github.com/jackc/pgx/v5"
	"slices"
	"strings"
)

func recordWorkItemCreation(ctx context.Context, tx pgx.Tx, userID string, entrypoint string, item WorkItem) error {
	if _, err := tx.Exec(ctx, `INSERT INTO watches(id,user_id,entity_type,entity_id)
 SELECT gen_random_uuid(),watcher,'work_item',$1::uuid FROM unnest(ARRAY[$2::uuid,$3::uuid]) AS watcher
 WHERE watcher IS NOT NULL ON CONFLICT(user_id,entity_type,entity_id) DO NOTHING`, item.ID, item.ReporterID, item.OwnerID); err != nil {
		return err
	}
	if err := appendWorkItemActivity(ctx, tx, userID, item, "work_item.create"); err != nil {
		return err
	}
	if item.ProjectID == nil {
		return nil
	}
	if err := runGenericRules(ctx, tx, item, "work_item.created"); err != nil {
		return err
	}
	_, err := EnqueueWorkItemAutomationTx(ctx, tx, item.ProjectID, item.ID, item.Revision, "work_item_created", entrypoint)
	return err
}

// appendWorkItemActivity writes one project event and wakes the event streams
// when the transaction commits.
func appendWorkItemActivity(ctx context.Context, tx pgx.Tx, userID string, item WorkItem, action string) error {
	_, err := tx.Exec(ctx, `WITH sequence AS (
  UPDATE projects SET event_sequence=event_sequence+1 WHERE id=$1::uuid RETURNING event_sequence
 ) INSERT INTO activity_logs(id,project_id,project_sequence,user_id,action,entity_type,entity_id,entity_title)
 VALUES (gen_random_uuid(),$1::uuid,(SELECT event_sequence FROM sequence),$2::uuid,$3,'work_item',$4::uuid,$5)`, item.ProjectID, userID, action, item.ID, item.Title)
	if err != nil {
		return err
	}
	return notifyProjectEvent(ctx, tx, item.ProjectID)
}

func pointerText(value *string) string {
	if value == nil {
		return ""
	}
	return *value
}

// recordWorkItemUpdate writes the activity row and the notification side
// effects of one update inside the caller's transaction. It never commits: the
// caller owns Commit and Rollback, and the callers already hold the item row, so
// this function takes no new lock. Mention, assignment and status messages are
// skipped for the actor, deduplicated against the mention list, and filtered by
// each recipient's in-app channel preference. Watch rows are insert-only and
// idempotent through ON CONFLICT.
func recordWorkItemUpdate(ctx context.Context, tx pgx.Tx, userID string, email CommentEmailConfig, before, item WorkItem) error {
	action := "work_item.update"
	statusChanged := before.Status != item.Status
	if statusChanged {
		action = "work_item.status_change"
	}
	if err := appendWorkItemActivity(ctx, tx, userID, item, action); err != nil {
		return err
	}
	assigned := pointerText(item.OwnerID)
	if assigned == pointerText(before.OwnerID) {
		assigned = ""
	}
	if assigned != "" {
		if err := watchWorkItem(ctx, tx, assigned, item.ID); err != nil {
			return err
		}
	}
	if item.ProjectID == nil {
		return nil
	}
	events := []string{"work_item.updated"}
	if statusChanged {
		events = append(events, "work_item.status_changed")
	}
	if err := runGenericRules(ctx, tx, item, events...); err != nil {
		return err
	}
	project := *item.ProjectID
	actor, err := workItemActorName(ctx, tx, userID)
	if err != nil {
		return err
	}
	label := workItemDisplayLabel(item)
	mentioned, err := newWorkItemMentions(ctx, tx, project, before.Description, item.Description)
	if err != nil {
		return err
	}
	if err := wiEffectNotifyMentions(ctx, tx, userID, email, project, item, actor, label, mentioned); err != nil {
		return err
	}
	if assigned != "" {
		if err := wiEffectNotifyUser(ctx, tx, userID, email, project, item.ID, assigned, "work_item.assigned",
			actor+" 指派了你", actor+" 将「"+item.Title+"」指派给你", "任务指派"); err != nil {
			return err
		}
	}
	if !statusChanged {
		return nil
	}
	return wiEffectNotifyStatusWatchers(ctx, tx, userID, email, project, item, actor, label, assigned, mentioned, before)
}

// wiEffectNotifyMentions watches every newly mentioned user and notifies each
// one except the actor. The watch insert is idempotent through ON CONFLICT.
func wiEffectNotifyMentions(ctx context.Context, tx pgx.Tx, userID string, email CommentEmailConfig, project string, item WorkItem, actor, label string, mentioned []string) error {
	for _, user := range mentioned {
		if err := watchWorkItem(ctx, tx, user, item.ID); err != nil {
			return err
		}
		if user == userID {
			continue
		}
		if err := InsertWorkItemNotificationTx(ctx, tx, project, user, "mention.added",
			actor+" 提及了你", actor+" 在「事项 "+label+"」中提及了你", "提及", item.ID, email); err != nil {
			return err
		}
	}
	return nil
}

// wiEffectNotifyUser inserts one in-app notification. It writes nothing when the
// recipient is the actor or disabled the channel for the event.
func wiEffectNotifyUser(ctx context.Context, tx pgx.Tx, userID string, email CommentEmailConfig, project, itemID, user, event, title, message, prefix string) error {
	if user == userID {
		return nil
	}
	enabled, err := NotificationChannelEnabledTx(ctx, tx, user, event, project, "in_app")
	if err != nil || !enabled {
		return err
	}
	return InsertWorkItemNotificationTx(ctx, tx, project, user, event, title, message, prefix, itemID, email)
}

// wiEffectNotifyStatusWatchers notifies every watcher of a status change except
// the new owner and the newly mentioned users, which already got their own
// message. It only reads the watch list before inserting notifications.
func wiEffectNotifyStatusWatchers(ctx context.Context, tx pgx.Tx, userID string, email CommentEmailConfig, project string, item WorkItem, actor, label, assigned string, mentioned []string, before WorkItem) error {
	changes := workItemChangeSummary(before, item, assigned)
	rows, err := tx.Query(ctx, `SELECT user_id::text FROM watches WHERE entity_type='work_item' AND entity_id=$1 ORDER BY user_id`, item.ID)
	if err != nil {
		return err
	}
	watchers, err := pgx.CollectRows(rows, pgx.RowTo[string])
	if err != nil {
		return err
	}
	for _, user := range watchers {
		if user == assigned || slices.Contains(mentioned, user) {
			continue
		}
		if err := wiEffectNotifyUser(ctx, tx, userID, email, project, item.ID, user, "work_item.status_changed",
			actor+" 更新了 "+label, actor+" 更新了「"+item.Title+"」："+strings.Join(changes, "；"), "事项更新"); err != nil {
			return err
		}
	}
	return nil
}

// workItemChangeSummary renders the change list of one status-change message.
func workItemChangeSummary(before, item WorkItem, assigned string) []string {
	changes := []string{fmt.Sprintf("状态 %s → %s", before.Status, item.Status)}
	if assigned != "" {
		changes = append(changes, "负责人变更")
	}
	if before.Priority != item.Priority {
		changes = append(changes, "更新 priority")
	}
	if before.Title != item.Title {
		changes = append(changes, "更新 title")
	}
	return changes
}

// workItemActorName returns the display name of the acting user, falling back to
// the username. It only reads.
func workItemActorName(ctx context.Context, tx pgx.Tx, userID string) (string, error) {
	var actor string
	err := tx.QueryRow(ctx, `SELECT COALESCE(NULLIF(full_name,''),username) FROM users WHERE id=$1`, userID).Scan(&actor)
	return actor, err
}

// workItemDisplayLabel renders the "KEY-123" label, or the item id when the item
// has no project key or number.
func workItemDisplayLabel(item WorkItem) string {
	if item.ProjectKey != nil && item.Number != nil {
		return fmt.Sprintf("%s-%d", *item.ProjectKey, *item.Number)
	}
	return item.ID
}

func watchWorkItem(ctx context.Context, tx pgx.Tx, user, id string) error {
	_, err := tx.Exec(ctx, `INSERT INTO watches(id,user_id,entity_type,entity_id) VALUES(gen_random_uuid(),$1,'work_item',$2) ON CONFLICT (user_id,entity_type,entity_id) DO NOTHING`, user, id)
	return err
}

func newWorkItemMentions(ctx context.Context, tx pgx.Tx, project string, before, after *string) ([]string, error) {
	oldIDs := ExtractCommentMentionIDs(pointerText(before))
	newIDs := ExtractCommentMentionIDs(pointerText(after))
	var added []string
	for _, id := range newIDs {
		if !slices.Contains(oldIDs, id) {
			added = append(added, id)
		}
	}
	if len(added) == 0 {
		return nil, nil
	}
	rows, err := tx.Query(ctx, `SELECT user_id FROM (
  SELECT user_id::text FROM project_members WHERE project_id=$1::uuid
  UNION SELECT owner_id::text FROM projects WHERE id=$1::uuid
 ) members WHERE user_id=ANY($2::text[]) ORDER BY user_id`, project, added)
	if err != nil {
		return nil, err
	}
	return pgx.CollectRows(rows, pgx.RowTo[string])
}
