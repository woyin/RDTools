package store

import (
	"context"
	"errors"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// WorkItemAcceptanceDraftItem is one reviewed acceptance criterion. ID is nil
// for a criterion the reviewer added.
type WorkItemAcceptanceDraftItem struct {
	ID   *string `json:"id"`
	Text string  `json:"text"`
}

// ReviewWorkItemAcceptanceDraft replaces the item list of a pending
// work_item_decomposition draft whose payload mode is "acceptance". It locks
// the draft row with SELECT ... FOR UPDATE, requires edit permission on the
// draft project, and rejects a stale revision with 409. The replace bumps
// revision once and writes no audit row.
func (s *Store) ReviewWorkItemAcceptanceDraft(ctx context.Context, p authz.Principal, id string, revision int, items []WorkItemAcceptanceDraftItem) (RefinementDraft, error) {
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
	if draft.Status != "pending" || payload["mode"] != "acceptance" {
		return draft, aiRefusal(409, "此草稿不是验收清单")
	}
	if draft.Revision != revision {
		return draft, aiRefusal(409, "草稿版本已更新，请刷新后重试")
	}
	payload["items"] = items
	if _, err = tx.Exec(ctx, `UPDATE ai_drafts SET payload=$2::json,revision=revision+1,updated_at=now() WHERE id=$1::uuid`, id, payload); err != nil {
		return draft, err
	}
	reviewed, err := scanAIDraftRow(tx.QueryRow(ctx, aiDraftSelect+` WHERE id=$1::uuid`, id))
	if err != nil {
		return draft, err
	}
	return reviewed, tx.Commit(ctx)
}
