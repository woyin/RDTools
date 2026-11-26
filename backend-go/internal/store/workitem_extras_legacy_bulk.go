package store

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// LegacyWorkItemUpdate pairs the target item id with its partial update.
type LegacyWorkItemUpdate struct {
	ID     string
	Change WorkItemUpdate
}

// LegacyWorkItemBulk is the combined create, update and delete body of the
// legacy bulk endpoint.
type LegacyWorkItemBulk struct {
	Project, Team, Portfolio *string
	Create                   []WorkItemCreate
	Update                   []LegacyWorkItemUpdate
	Delete                   []string
}

// LegacyWorkItemBulkResult reports the accepted rows and the per-row errors of
// a legacy bulk request.
type LegacyWorkItemBulkResult struct {
	Created, Updated []WorkItem
	Deleted          []string
	Errors           []map[string]any
}

// ApplyLegacyWorkItemBulk applies creates, updates and deletes in one outer
// transaction. Each create and update runs in its own nested transaction, so a
// rejected row is reported in Errors and leaves the outer transaction usable.
// A delete clears the nullable references first. An unrecoverable error rolls
// back the whole batch.
func (s *Store) ApplyLegacyWorkItemBulk(ctx context.Context, p authz.Principal, input LegacyWorkItemBulk) (LegacyWorkItemBulkResult, error) {
	result := LegacyWorkItemBulkResult{Deleted: []string{}, Errors: []map[string]any{}}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return result, err
	}
	defer tx.Rollback(ctx)
	if len(input.Create) > 0 && input.Project != nil {
		if err = authz.EnsureProjectPermission(ctx, tx, p, input.Project, authz.ResourceWorkItems, authz.ActionCreate); err != nil {
			return result, err
		}
	}
	for _, input := range input.Create {
		item, rejection, err := applyLegacyBulkRow(ctx, tx, "", func(row pgx.Tx) (WorkItem, error) { return s.CreateWorkItemTx(ctx, row, p.UserID, p.IsAdmin, input) })
		if err != nil {
			return result, err
		}
		if rejection != nil {
			result.Errors = append(result.Errors, rejection)
			continue
		}
		result.Created = append(result.Created, item)
	}
	for _, input := range input.Update {
		item, rejection, err := applyLegacyBulkRow(ctx, tx, input.ID, func(row pgx.Tx) (WorkItem, error) {
			return s.UpdateWorkItemTx(ctx, row, p.UserID, p.IsAdmin, input.ID, input.Change)
		})
		if err != nil {
			return result, err
		}
		if rejection != nil {
			result.Errors = append(result.Errors, rejection)
			continue
		}
		result.Updated = append(result.Updated, item)
	}
	for _, id := range input.Delete {
		item, err := extraLinkEndpoint(ctx, tx, p, id, authz.ActionDelete)
		if errors.Is(err, ErrNotFound) {
			result.Errors = append(result.Errors, map[string]any{"id": id, "error": "事项不存在"})
			continue
		}
		if err != nil {
			return result, err
		}
		// These relationships use nullable references in the Python model.
		for _, query := range []string{`UPDATE intake_sources SET work_item_id=NULL WHERE work_item_id=$1::uuid`, `UPDATE work_items SET parent_id=NULL WHERE parent_id=$1::uuid`, `DELETE FROM work_items WHERE id=$1::uuid`} {
			if _, err = tx.Exec(ctx, query, item.ID); err != nil {
				return result, err
			}
		}
		result.Deleted = append(result.Deleted, item.ID)
	}
	return result, tx.Commit(ctx)
}

func applyLegacyBulkRow(ctx context.Context, tx pgx.Tx, id string, apply func(pgx.Tx) (WorkItem, error)) (WorkItem, map[string]any, error) {
	row, err := tx.Begin(ctx)
	if err != nil {
		return WorkItem{}, nil, err
	}
	defer row.Rollback(ctx)
	item, err := apply(row)
	if err == nil {
		return item, nil, row.Commit(ctx)
	}
	failure, ok := WorkItemBatchError(id, err)
	if !ok {
		return WorkItem{}, nil, err
	}
	var key any
	if id != "" {
		key = id
	}
	rejection := map[string]any{"id": key, "error": failure.Reason}
	if failure.Code != "not_found" {
		rejection["code"] = failure.Code
	}
	return WorkItem{}, rejection, nil
}
