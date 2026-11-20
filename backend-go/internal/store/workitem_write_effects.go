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
	_, err := EnqueueWorkItemAutomationTx(ctx, tx, item.ProjectID, item.ID, item.Revision, "work_item_created", entrypoint)
	return err
}

func appendWorkItemActivity(ctx context.Context, tx pgx.Tx, userID string, item WorkItem, action string) error {
	_, err := tx.Exec(ctx, `WITH sequence AS (
  UPDATE projects SET event_sequence=event_sequence+1 WHERE id=$1::uuid RETURNING event_sequence
 ) INSERT INTO activity_logs(id,project_id,project_sequence,user_id,action,entity_type,entity_id,entity_title)
 VALUES (gen_random_uuid(),$1::uuid,(SELECT event_sequence FROM sequence),$2::uuid,$3,'work_item',$4::uuid,$5)`, item.ProjectID, userID, action, item.ID, item.Title)
	return err
}

func pointerText(value *string) string {
	if value == nil {
		return ""
	}
	return *value
}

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
	project := *item.ProjectID
	var actor string
	if err := tx.QueryRow(ctx, `SELECT COALESCE(NULLIF(full_name,''),username) FROM users WHERE id=$1`, userID).Scan(&actor); err != nil {
		return err
	}
	label := item.ID
	if item.ProjectKey != nil && item.Number != nil {
		label = fmt.Sprintf("%s-%d", *item.ProjectKey, *item.Number)
	}
	mentioned, err := newWorkItemMentions(ctx, tx, project, before.Description, item.Description)
	if err != nil {
		return err
	}
	for _, user := range mentioned {
		if err := watchWorkItem(ctx, tx, user, item.ID); err != nil {
			return err
		}
		if user == userID {
			continue
		}
		if err := InsertWorkItemNotificationTx(ctx, tx, project, user, "mention.added", actor+" 提及了你", actor+" 在「事项 "+label+"」中提及了你", "提及", item.ID, email); err != nil {
			return err
		}
	}
	notify := func(user, event, title, message, prefix string) error {
		if user == userID {
			return nil
		}
		enabled, err := NotificationChannelEnabledTx(ctx, tx, user, event, project, "in_app")
		if err != nil || !enabled {
			return err
		}
		return InsertWorkItemNotificationTx(ctx, tx, project, user, event, title, message, prefix, item.ID, email)
	}
	if assigned != "" {
		if err := notify(assigned, "work_item.assigned", actor+" 指派了你", actor+" 将「"+item.Title+"」指派给你", "任务指派"); err != nil {
			return err
		}
	}
	if !statusChanged {
		return nil
	}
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
		if err := notify(user, "work_item.status_changed", actor+" 更新了 "+label, actor+" 更新了「"+item.Title+"」："+strings.Join(changes, "；"), "事项更新"); err != nil {
			return err
		}
	}
	return nil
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
