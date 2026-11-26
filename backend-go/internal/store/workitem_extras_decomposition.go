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

// WorkItemDecompositionReviewItem is one reviewed child of a decomposition
// draft. DependsOn lists sibling ids of the same review request.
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

// ReviewWorkItemDecompositionDraft replaces the child list of a pending
// work_item_decomposition draft whose payload mode is "children". It locks the
// draft row with SELECT ... FOR UPDATE and requires edit permission on the draft
// project. The reviewed dependencies must form an acyclic graph of unique ids,
// the source item must exist in the draft project, and every child type must be
// a valid direct child type of that item. A stale revision returns 409 before
// any write. The update bumps revision once and carries the provenance of the
// prior rows over, marking it human_edited when the reviewer changed a title,
// description or criterion. It writes no audit row.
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
	parent, err := s.wiExtraDecompositionParent(ctx, tx, draft)
	if err != nil {
		return draft, err
	}
	if err = s.wiExtraValidateDecompositionChildren(ctx, tx, parent, items); err != nil {
		return draft, err
	}
	if draft.Revision != revision {
		return draft, aiRefusal(409, "草稿版本已更新，请刷新后重试")
	}
	reviewedItems, err := wiExtraReviewRows(items)
	if err != nil {
		return draft, err
	}
	payload["items"] = wiExtraCarryProvenance(reviewedItems, payload)
	if _, err = tx.Exec(ctx, `UPDATE ai_drafts SET payload=$2::json,revision=revision+1,updated_at=now() WHERE id=$1::uuid`, id, payload); err != nil {
		return draft, err
	}
	reviewed, err := scanAIDraftRow(tx.QueryRow(ctx, aiDraftSelect+` WHERE id=$1::uuid`, id))
	if err != nil {
		return draft, err
	}
	return reviewed, tx.Commit(ctx)
}

// wiExtraDecompositionParent resolves the source item of a decomposition draft.
// It reports the 409 refusal when the source reference is missing, malformed or
// points to an item of another project. It only reads.
func (s *Store) wiExtraDecompositionParent(ctx context.Context, tx pgx.Tx, draft RefinementDraft) (WorkItem, error) {
	invalid := aiRefusal(409, "草稿来源事项无效")
	if draft.SourceRef == nil {
		return WorkItem{}, invalid
	}
	parentID, ok := strings.CutPrefix(*draft.SourceRef, "work_item:")
	if !ok || !automationUUID(parentID) {
		return WorkItem{}, invalid
	}
	parent, err := scanWorkItemRow(tx.QueryRow(ctx, workItemSelect+` WHERE w.id=$1::uuid`, parentID))
	if errors.Is(err, pgx.ErrNoRows) {
		return WorkItem{}, invalid
	}
	if err != nil {
		return WorkItem{}, err
	}
	if parent.ProjectID == nil || *parent.ProjectID != draft.ProjectID {
		return WorkItem{}, invalid
	}
	return parent, nil
}

// wiExtraValidateDecompositionChildren checks that every reviewed child type may
// hang below the parent item. A hierarchy rule rejection becomes the 422
// refusal. It only reads.
func (s *Store) wiExtraValidateDecompositionChildren(ctx context.Context, tx pgx.Tx, parent WorkItem, items []WorkItemDecompositionReviewItem) error {
	for _, item := range items {
		if err := s.validateTypeHierarchy(ctx, tx, item.Type, &parent.ID, parent.ProjectID, nil); err != nil {
			var rule RuleError
			if errors.As(err, &rule) {
				return aiRefusal(422, "子项类型与父事项层级不兼容")
			}
			return err
		}
	}
	return nil
}

// wiExtraReviewRows converts the reviewed items to generic payload rows through
// one JSON round trip, so the stored payload keeps payload field naming.
func wiExtraReviewRows(items []WorkItemDecompositionReviewItem) ([]map[string]any, error) {
	raw, err := json.Marshal(items)
	if err != nil {
		return nil, err
	}
	var reviewedItems []map[string]any
	if err = json.Unmarshal(raw, &reviewedItems); err != nil {
		return nil, err
	}
	return reviewedItems, nil
}

// wiExtraCarryProvenance copies the provenance of the previous payload rows onto
// the reviewed rows and flags it as human_edited when the reviewer changed the
// title, description or criteria of that row. Rows without provenance stay
// untouched. It returns the reviewed rows for the payload.
func wiExtraCarryProvenance(reviewedItems []map[string]any, payload map[string]any) []map[string]any {
	previous := wiExtraPayloadRowsByID(payload["items"])
	for _, row := range reviewedItems {
		prior := previous[extraDraftText(row["id"])]
		if provenance, ok := prior["provenance"].(map[string]any); ok && len(provenance) > 0 {
			row["provenance"] = provenance
			if wiExtraRowEdited(row, prior) {
				wiExtraMarkProvenanceEdited(provenance)
			}
		}
	}
	return reviewedItems
}

// wiExtraPayloadRowsByID indexes the previous payload rows by their id. Rows
// without a string id are skipped.
func wiExtraPayloadRowsByID(value any) map[string]map[string]any {
	rows, _ := value.([]any)
	previous := make(map[string]map[string]any, len(rows))
	for _, raw := range rows {
		if row, ok := raw.(map[string]any); ok {
			if id, ok := row["id"].(string); ok {
				previous[id] = row
			}
		}
	}
	return previous
}

// wiExtraRowEdited reports whether the reviewer changed one of the three
// provenance-tracked fields of a row.
func wiExtraRowEdited(row, prior map[string]any) bool {
	for _, field := range []string{"title", "description", "acceptance_criteria"} {
		if !reflect.DeepEqual(row[field], prior[field]) {
			return true
		}
	}
	return false
}

// wiExtraMarkProvenanceEdited records a human edit on the row and on each of its
// criteria entries.
func wiExtraMarkProvenanceEdited(provenance map[string]any) {
	provenance["review_status"] = "human_edited"
	criteria, ok := provenance["criteria"].([]any)
	if !ok {
		return
	}
	for _, raw := range criteria {
		if criterion, ok := raw.(map[string]any); ok {
			criterion["review_status"] = "human_edited"
		}
	}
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
