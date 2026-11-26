package store

import (
	"context"
	"errors"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// WorkItemHierarchy returns the direct children of the root item, or the whole
// subtree when tree is true (recursive CTE that stops on cycles). Children the
// principal cannot view are dropped instead of failing the request. It only
// reads.
func (s *Store) WorkItemHierarchy(ctx context.Context, p authz.Principal, root string, tree bool) ([]WorkItem, error) {
	query := workItemSelect + ` WHERE w.parent_id=$1::uuid ORDER BY w.created_at,w.id`
	if tree {
		query = `WITH RECURSIVE tree(id,depth,path) AS (
    SELECT $1::uuid,0,ARRAY[$1::uuid]
    UNION ALL SELECT child.id,tree.depth+1,tree.path||child.id FROM work_items child JOIN tree ON child.parent_id=tree.id WHERE NOT child.id=ANY(tree.path)
  ) ` + workItemSelect + ` JOIN tree ON tree.id=w.id ORDER BY tree.depth,w.created_at,w.id`
	}
	rows, err := s.Query(ctx, query, root)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	items := []WorkItem{}
	for rows.Next() {
		item, err := scanWorkItemRow(rows)
		if err != nil {
			return nil, err
		}
		items = append(items, item)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	visible := make([]WorkItem, 0, len(items))
	for _, item := range items {
		err := EnsureWorkItemAccess(ctx, s, p.UserID, p.IsAdmin, item, authz.ActionView)
		if errors.Is(err, ErrNoItemAccess) || errors.Is(err, authz.ErrNotProjectMember) || errors.Is(err, authz.ErrPermissionDenied) {
			continue
		}
		if err != nil {
			return nil, err
		}
		visible = append(visible, item)
	}
	return visible, nil
}

// WorkItemCodingRuns returns the newest coding agent runs of one item, newest
// first, at most limit rows. It only reads and applies no item visibility rule.
func (s *Store) WorkItemCodingRuns(ctx context.Context, id string, limit int) ([]WikiObject, error) {
	rows, err := s.Query(ctx, `SELECT jsonb_build_object('id',id,'agent_name',agent_name,'status',status,'work_item_id',work_item_id,'summary',summary,'created_at',created_at,'finished_at',finished_at) FROM coding_agent_runs WHERE work_item_id=$1::uuid ORDER BY created_at DESC LIMIT $2`, id, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []WikiObject{}
	for rows.Next() {
		var row WikiObject
		if err := rows.Scan(&row); err != nil {
			return nil, err
		}
		result = append(result, row)
	}
	return result, rows.Err()
}
