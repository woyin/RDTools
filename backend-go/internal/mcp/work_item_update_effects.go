package mcp

import (
	"context"
	"errors"
	"slices"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

func readWorkItemUpdateState(ctx context.Context, tx pgx.Tx, id string) (store.WorkItem, error) {
	var item store.WorkItem
	err := tx.QueryRow(ctx, `SELECT title,description,owner_id::text,project_id::text,priority,status,revision FROM work_items WHERE id=$1 FOR UPDATE`, id).Scan(&item.Title, &item.Description, &item.OwnerID, &item.ProjectID, &item.Priority, &item.Status, &item.Revision)
	if errors.Is(err, pgx.ErrNoRows) {
		return item, store.ErrNotFound
	}
	return item, err
}

func recordBulkWorkItemAudit(ctx context.Context, tx pgx.Tx, i Identity, ids []string, next string, before map[string]store.WorkItem) error {
	revisions := make(map[string]int, len(ids))
	statuses := make([]string, 0, len(ids))
	for _, id := range ids {
		item := before[id]
		revisions[id] = item.Revision
		if !slices.Contains(statuses, item.Status) {
			statuses = append(statuses, item.Status)
		}
	}
	slices.Sort(statuses)
	payload, err := jsonText(map[string]any{
		"entrypoint": "mcp", "from_status": nil, "to_status": next, "before_revision": nil, "after_revision": nil,
		"changed_fields": []string{}, "correlation_id": i.CorrelationID, "item_count": len(ids), "item_ids": ids,
		"before_revisions": revisions, "from_statuses": statuses,
	})
	if err != nil {
		return err
	}
	_, err = tx.Exec(ctx, `INSERT INTO audit_logs(id,user_id,action,entity_type,entity_id,changes,actor_type)
  SELECT gen_random_uuid(),id,'work_item.bulk_status_change','work_item',gen_random_uuid()::text,$2,
  CASE WHEN user_kind='agent' THEN 'agent' ELSE 'human' END FROM users WHERE id=$1`, i.Principal.UserID, payload)
	return err
}
