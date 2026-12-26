package store

import (
	"context"
	"encoding/json"
	"errors"
	"slices"
	"strings"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// WorkItemBatchEdit is one bulk edit request. Expected maps item ids to the
// revision the client last saw; a mismatch fails that item with
// revision_conflict.
type WorkItemBatchEdit struct {
	IDs          []string       `json:"ids"`
	Expected     map[string]int `json:"expected_revisions"`
	Status       *string        `json:"status"`
	Owner        *string        `json:"owner_id"`
	Priority     *string        `json:"priority"`
	AddLabels    []string       `json:"labels_add"`
	RemoveLabels []string       `json:"labels_remove"`
	Sprint       *string        `json:"sprint_id"`
	Component    *string        `json:"component_id"`
}

// WorkItemBatchFailure describes one rejected row in a bulk response.
type WorkItemBatchFailure struct {
	ID     string `json:"id"`
	Code   string `json:"code"`
	Reason string `json:"reason"`
}

// WorkItemBatchError maps a write error to the per-row failure code and message
// the client sees. The bool is false for errors that must abort the batch
// instead of being reported per row.
func WorkItemBatchError(id string, err error) (WorkItemBatchFailure, bool) {
	result := WorkItemBatchFailure{ID: id, Reason: err.Error()}
	var rule RuleError
	switch {
	case errors.Is(err, ErrNotFound):
		result.Code, result.Reason = "not_found", "事项不存在"
	case errors.Is(err, ErrRevisionConflict):
		result.Code, result.Reason = "revision_conflict", "事项已被其他人更新，请刷新后重试"
	case errors.Is(err, ErrNoItemAccess), errors.Is(err, authz.ErrNotProjectMember), errors.Is(err, authz.ErrPermissionDenied):
		result.Code, result.Reason = "permission_denied", "无权执行该操作"
	case errors.Is(err, ErrInvalidTransition), errors.Is(err, ErrStatusUnknown):
		result.Code = "invalid_transition"
	case errors.As(err, &rule):
		result.Code, result.Reason = "invalid_transition", rule.Detail
	default:
		return result, false
	}
	return result, true
}

// ApplyWorkItemBatch serializes overlapping batches and applies governed edits
// in one transaction. A failed row rolls back the entire batch.
func (s *Store) ApplyWorkItemBatch(ctx context.Context, p authz.Principal, input WorkItemBatchEdit, statusOnly bool) ([]WorkItem, []WorkItemBatchFailure, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, nil, err
	}
	defer tx.Rollback(ctx)
	failures := []WorkItemBatchFailure{}
	ids := slices.Clone(input.IDs)
	slices.Sort(ids)
	seen := map[string]bool{}
	for _, id := range ids {
		if seen[id] {
			failures = append(failures, WorkItemBatchFailure{id, "invalid_transition", "批量请求包含重复事项"})
			continue
		}
		seen[id] = true
		var locked string
		err = tx.QueryRow(ctx, `SELECT id::text FROM work_items WHERE id=$1::uuid FOR UPDATE`, id).Scan(&locked)
		if err != nil && !errors.Is(err, pgx.ErrNoRows) {
			return nil, nil, err
		}
	}
	for id := range input.Expected {
		if !seen[id] {
			failures = append(failures, WorkItemBatchFailure{id, "invalid_transition", "版本条件引用了请求之外的事项"})
		}
	}
	before := make(map[string]WorkItem, len(ids))
	for _, id := range input.IDs {
		item, err := extraLinkEndpoint(ctx, tx, p, id, authz.ActionEdit)
		if err != nil && statusOnly && !errors.Is(err, ErrNotFound) {
			return nil, nil, err
		}
		if err != nil {
			if failure, ok := WorkItemBatchError(id, err); ok {
				failures = append(failures, failure)
				continue
			}
			return nil, nil, err
		}
		before[id] = item
		if expected, ok := input.Expected[id]; ok && expected != item.Revision {
			failure, _ := WorkItemBatchError(id, ErrRevisionConflict)
			failures = append(failures, failure)
		}
	}
	if len(failures) > 0 {
		return nil, failures, nil
	}
	result := make([]WorkItem, 0, len(ids))
	for _, id := range input.IDs {
		item := before[id]
		if statusOnly {
			item, err = s.transitionWorkItemMutationTx(ctx, tx, p.UserID, p.IsAdmin, id, *input.Status, &item.Revision, "http", false)
		} else {
			item, err = s.applyWorkItemBatchEdit(ctx, tx, p, item, input)
		}
		if err != nil {
			if failure, ok := WorkItemBatchError(id, s.finishRejection(ctx, tx, err)); ok {
				return nil, []WorkItemBatchFailure{failure}, nil
			}
			return nil, nil, err
		}
		result = append(result, item)
	}
	if statusOnly {
		err = s.insertAudit(ctx, tx, p.UserID, "work_item.bulk_status_change", input.IDs[0], auditPayload{Entrypoint: "http", ToStatus: input.Status, ChangedFields: []string{"status"}, Extra: map[string]any{"work_item_ids": input.IDs, "count": len(ids)}})
		if err != nil {
			return nil, nil, err
		}
	}
	return result, nil, tx.Commit(ctx)
}

func (s *Store) applyWorkItemBatchEdit(ctx context.Context, tx pgx.Tx, p authz.Principal, item WorkItem, input WorkItemBatchEdit) (WorkItem, error) {
	update := WorkItemUpdate{Entrypoint: "http", Fields: map[string]any{}, Status: input.Status, ExpectedRevision: &item.Revision}
	if input.Owner != nil {
		update.Fields["owner_id"] = *input.Owner
	}
	if input.Priority != nil {
		update.Fields["priority"] = *input.Priority
	}
	if len(input.AddLabels) > 0 || len(input.RemoveLabels) > 0 {
		labels := []string{}
		if len(item.Labels) > 0 {
			if err := json.Unmarshal(item.Labels, &labels); err != nil {
				return WorkItem{}, err
			}
		}
		labels = slices.DeleteFunc(labels, func(name string) bool {
			return slices.ContainsFunc(input.RemoveLabels, func(remove string) bool { return strings.EqualFold(name, remove) })
		})
		for _, label := range input.AddLabels {
			if !slices.ContainsFunc(labels, func(existing string) bool { return strings.EqualFold(existing, label) }) {
				labels = append(labels, label)
			}
		}
		update.Labels = &labels
	}
	after, err := s.UpdateWorkItemTx(ctx, tx, p.UserID, p.IsAdmin, item.ID, update)
	if err != nil {
		return WorkItem{}, err
	}
	changed, err := batchEditAssociations(ctx, tx, item, input)
	if err != nil {
		return WorkItem{}, err
	}
	if changed && item.Revision == after.Revision {
		if _, err = tx.Exec(ctx, `UPDATE work_items SET revision=revision+1, updated_at=now() WHERE id=$1::uuid`, item.ID); err != nil {
			return WorkItem{}, err
		}
		return scanWorkItemRow(tx.QueryRow(ctx, workItemSelect+` WHERE w.id=$1::uuid`, item.ID))
	}
	return after, nil
}

// batchEditAssociations applies the sprint and component part of a bulk edit
// inside the caller's transaction. Both targets must belong to the item's
// project; the sprint must also be planned or active and must not already hold
// the item elsewhere. It reports whether any association row was inserted and
// takes no explicit lock.
func batchEditAssociations(ctx context.Context, tx pgx.Tx, item WorkItem, input WorkItemBatchEdit) (bool, error) {
	changed := false
	if input.Sprint != nil {
		var project, status string
		err := tx.QueryRow(ctx, `SELECT project_id::text,status FROM sprints WHERE id=$1::uuid`, *input.Sprint).Scan(&project, &status)
		if errors.Is(err, pgx.ErrNoRows) {
			return false, RuleError{Status: 422, Detail: "迭代不存在"}
		}
		if err != nil {
			return false, err
		}
		if !sameOptionalUUID(item.ProjectID, &project) || (status != SprintPlanning && status != SprintActive) {
			return false, RuleError{Status: 422, Detail: "迭代须在事项项目内，且处于规划或进行中"}
		}
		var elsewhere bool
		if err = tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM sprint_items i JOIN sprints sp ON sp.id=i.sprint_id WHERE i.work_item_id=$1::uuid AND i.sprint_id<>$2::uuid AND sp.status IN ('planning','active'))`, item.ID, *input.Sprint).Scan(&elsewhere); err != nil {
			return false, err
		}
		if elsewhere {
			return false, RuleError{Status: 422, Detail: "该事项已在其他迭代中"}
		}
		tag, err := tx.Exec(ctx, `INSERT INTO sprint_items (id,sprint_id,work_item_id,created_at,updated_at) SELECT gen_random_uuid(),$2::uuid,$1::uuid,now(),now() WHERE NOT EXISTS (SELECT 1 FROM sprint_items WHERE work_item_id=$1::uuid AND sprint_id=$2::uuid)`, item.ID, *input.Sprint)
		if err != nil {
			return false, err
		}
		changed = tag.RowsAffected() > 0
	}
	if input.Component != nil {
		var project string
		err := tx.QueryRow(ctx, `SELECT project_id::text FROM components WHERE id=$1::uuid`, *input.Component).Scan(&project)
		if errors.Is(err, pgx.ErrNoRows) {
			return false, RuleError{Status: 422, Detail: "组件不存在"}
		}
		if err != nil {
			return false, err
		}
		if !sameOptionalUUID(item.ProjectID, &project) {
			return false, RuleError{Status: 422, Detail: "组件必须属于事项所在项目"}
		}
		tag, err := tx.Exec(ctx, `INSERT INTO work_item_components (id,work_item_id,component_id,created_at,updated_at) VALUES (gen_random_uuid(),$1::uuid,$2::uuid,now(),now()) ON CONFLICT DO NOTHING`, item.ID, *input.Component)
		if err != nil {
			return false, err
		}
		changed = changed || tag.RowsAffected() > 0
	}
	return changed, nil
}
