package store

import (
	"context"
	"errors"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// WorkItemIntakeDrafts lists intake drafts, newest first. The result is limited
// to the project when project is set and to pending drafts when pending is
// true; non-admin users only see drafts of projects they belong to. It only
// reads.
func (s *Store) WorkItemIntakeDrafts(ctx context.Context, p authz.Principal, project *string, pending bool, limit int) ([]RefinementDraft, error) {
	rows, err := s.Query(ctx, aiDraftSelect+` WHERE kind='intake'
 AND ($1::uuid IS NULL OR project_id=$1::uuid) AND (NOT $2::boolean OR status='pending')
 AND ($3::boolean OR EXISTS(SELECT 1 FROM project_members m WHERE m.project_id=ai_drafts.project_id AND m.user_id=$4::uuid)
  OR EXISTS(SELECT 1 FROM projects p WHERE p.id=ai_drafts.project_id AND p.owner_id=$4::uuid))
 ORDER BY created_at DESC,id DESC LIMIT $5`, project, pending, p.IsAdmin, p.UserID, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	drafts := []RefinementDraft{}
	for rows.Next() {
		draft, err := scanAIDraftRow(rows)
		if err != nil {
			return nil, err
		}
		drafts = append(drafts, draft)
	}
	return drafts, rows.Err()
}

// WorkItemIntakeDraft loads one intake draft and requires view permission on
// its project. A missing draft yields a 404 refusal. It only reads.
func (s *Store) WorkItemIntakeDraft(ctx context.Context, p authz.Principal, id string) (RefinementDraft, error) {
	draft, err := scanAIDraftRow(s.QueryRow(ctx, aiDraftSelect+` WHERE id=$1::uuid AND kind='intake'`, id))
	if errors.Is(err, ErrNotFound) {
		return draft, aiRefusal(404, "草稿不存在")
	}
	if err != nil {
		return draft, err
	}
	err = authz.EnsureProjectPermission(ctx, s, p, &draft.ProjectID, authz.ResourceWorkItems, authz.ActionView)
	return draft, err
}
