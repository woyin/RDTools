package store

import (
	"context"
	"encoding/json"
	"errors"
	"reflect"
	"strings"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

type WorkItemDecompositionReviewItem struct {
	ID            string   `json:"id"`
	Title         string   `json:"title"`
	Type          string   `json:"type"`
	Description   *string  `json:"description"`
	StoryPoints   *float64 `json:"story_points"`
	EstimateBasis *string  `json:"estimate_basis"`
	Criteria      []string `json:"acceptance_criteria"`
	DependsOn     []string `json:"depends_on"`
	Reason        *string  `json:"reason"`
}

func (s *Store) ReviewWorkItemDecompositionDraft(ctx context.Context, p authz.Principal, id string, revision int, items []WorkItemDecompositionReviewItem) (RefinementDraft, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return RefinementDraft{}, err
	}
	defer tx.Rollback(ctx)
	draft, err := scanAIDraftRow(tx.QueryRow(ctx, aiDraftSelect+` WHERE id=$1::uuid AND kind='work_item_decomposition' FOR UPDATE`, id))
	if errors.Is(err, ErrNotFound) {
		return draft, aiRefusal(404, "草稿不存在")
	}
	if err != nil {
		return draft, err
	}
	if err = authz.EnsureProjectPermission(ctx, tx, p, &draft.ProjectID, authz.ResourceWorkItems, authz.ActionEdit); err != nil {
		return draft, err
	}
	payload, err := draftPayloadMap(draft)
	if err != nil {
		return draft, err
	}
	if draft.Status != "pending" || payload["mode"] != "children" {
		return draft, aiRefusal(409, "此草稿不能按子项清单编辑")
	}
	if !validReviewedChildGraph(items) {
		return draft, aiRefusal(422, "子项依赖必须有效且无环")
	}
	if draft.SourceRef == nil {
		return draft, aiRefusal(409, "草稿来源事项无效")
	}
	parentID, ok := strings.CutPrefix(*draft.SourceRef, "work_item:")
	if !ok || !automationUUID(parentID) {
		return draft, aiRefusal(409, "草稿来源事项无效")
	}
	parent, err := scanWorkItemRow(tx.QueryRow(ctx, workItemSelect+` WHERE w.id=$1::uuid`, parentID))
	if errors.Is(err, pgx.ErrNoRows) {
		return draft, aiRefusal(409, "草稿来源事项无效")
	}
	if err != nil {
		return draft, err
	}
	if parent.ProjectID == nil || *parent.ProjectID != draft.ProjectID {
		return draft, aiRefusal(409, "草稿来源事项无效")
	}
	for _, item := range items {
		if err = s.validateTypeHierarchy(ctx, tx, item.Type, &parentID, parent.ProjectID, nil); err != nil {
			var rule RuleError
			if errors.As(err, &rule) {
				return draft, aiRefusal(422, "子项类型与父事项层级不兼容")
			}
			return draft, err
		}
	}
	if draft.Revision != revision {
		return draft, aiRefusal(409, "草稿版本已更新，请刷新后重试")
	}
	raw, err := json.Marshal(items)
	if err != nil {
		return draft, err
	}
	var reviewedItems []map[string]any
	if err = json.Unmarshal(raw, &reviewedItems); err != nil {
		return draft, err
	}
	previous := map[string]map[string]any{}
	if rows, ok := payload["items"].([]any); ok {
		for _, raw := range rows {
			if row, ok := raw.(map[string]any); ok {
				if id, ok := row["id"].(string); ok {
					previous[id] = row
				}
			}
		}
	}
	for _, row := range reviewedItems {
		prior := previous[row["id"].(string)]
		if provenance, ok := prior["provenance"].(map[string]any); ok && len(provenance) > 0 {
			row["provenance"] = provenance
			for _, field := range []string{"title", "description", "acceptance_criteria"} {
				if !reflect.DeepEqual(row[field], prior[field]) {
					provenance["review_status"] = "human_edited"
					if criteria, ok := provenance["criteria"].([]any); ok {
						for _, raw := range criteria {
							if criterion, ok := raw.(map[string]any); ok {
								criterion["review_status"] = "human_edited"
							}
						}
					}
					break
				}
			}
		}
	}
	payload["items"] = reviewedItems
	if _, err = tx.Exec(ctx, `UPDATE ai_drafts SET payload=$2::json,revision=revision+1,updated_at=now() WHERE id=$1::uuid`, id, payload); err != nil {
		return draft, err
	}
	reviewed, err := scanAIDraftRow(tx.QueryRow(ctx, aiDraftSelect+` WHERE id=$1::uuid`, id))
	if err != nil {
		return draft, err
	}
	return reviewed, tx.Commit(ctx)
}

func validReviewedChildGraph(items []WorkItemDecompositionReviewItem) bool {
	edges := make(map[string][]string, len(items))
	for _, item := range items {
		if _, seen := edges[item.ID]; seen {
			return false
		}
		edges[item.ID] = item.DependsOn
	}
	active, done := map[string]bool{}, map[string]bool{}
	var visit func(string) bool
	visit = func(id string) bool {
		if done[id] {
			return true
		}
		deps, exists := edges[id]
		if active[id] || !exists {
			return false
		}
		active[id] = true
		for _, dep := range deps {
			if !visit(dep) {
				return false
			}
		}
		delete(active, id)
		done[id] = true
		return true
	}
	for _, item := range items {
		if !visit(item.ID) {
			return false
		}
	}
	return true
}
