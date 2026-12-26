package store

import (
	"context"
	"time"
)

// GitWorkItemLink represents the association between a repository reference and a work item.
type GitWorkItemLink struct {
	ID, LinkType, ExternalID, Title          string
	URL, Branch, Author                      *string
	IntegrationID, IntegrationName, Provider string
	CreatedAt                                time.Time
}

// GitWorkItemLinks is called after the work item has been authorized.
func (s *Store) GitWorkItemLinks(ctx context.Context, item, project string) ([]GitWorkItemLink, error) {
	rows, err := s.pool.Query(ctx, `SELECT l.id::text,l.link_type,l.external_id,l.title,l.url,l.branch,l.author,i.id::text,i.name,i.integration_type,l.created_at FROM git_work_item_links l JOIN integrations i ON i.id=l.integration_id AND i.project_id=l.project_id WHERE l.project_id=$1::uuid AND l.work_item_id=$2::uuid ORDER BY l.created_at DESC,l.link_type`, project, item)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	links := make([]GitWorkItemLink, 0)
	for rows.Next() {
		var l GitWorkItemLink
		if err := rows.Scan(&l.ID, &l.LinkType, &l.ExternalID, &l.Title, &l.URL, &l.Branch, &l.Author, &l.IntegrationID, &l.IntegrationName, &l.Provider, &l.CreatedAt); err != nil {
			return nil, err
		}
		links = append(links, l)
	}
	return links, rows.Err()
}
