package store

import (
	"context"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// WorkItemSourceImport is one raw source row imported as a work item.
type WorkItemSourceImport struct {
	Text      string
	Title     string
	Reference *string
}

// ImportWorkItemSources creates one item per draft and stores its raw source in
// one transaction, so a failure leaves neither items nor sources behind. It
// checks create permission on the project before the first insert.
func (s *Store) ImportWorkItemSources(ctx context.Context, p authz.Principal, project, team, portfolio *string, source string, drafts []WorkItemSourceImport) ([]WorkItem, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	if project != nil {
		if err = authz.EnsureProjectPermission(ctx, tx, p, project, authz.ResourceWorkItems, authz.ActionCreate); err != nil {
			return nil, err
		}
	}
	items := make([]WorkItem, 0, len(drafts))
	for _, draft := range drafts {
		item, err := s.CreateWorkItemTx(ctx, tx, p.UserID, p.IsAdmin, WorkItemCreate{Title: draft.Title, Description: &draft.Text, Type: "task", Priority: "medium", Status: "needs_triage", ProjectID: project, TeamID: team, PortfolioID: portfolio, SourceSummary: draft.Reference, Clarifications: []byte(`[]`)})
		if err != nil {
			return nil, err
		}
		_, err = tx.Exec(ctx, `INSERT INTO intake_sources(id,work_item_id,source_type,raw_text,source_reference,created_by_id) VALUES(gen_random_uuid(),$1::uuid,$2,$3,$4,$5::uuid)`, item.ID, source, draft.Text, draft.Reference, p.UserID)
		if err != nil {
			return nil, err
		}
		items = append(items, item)
	}
	return items, tx.Commit(ctx)
}
