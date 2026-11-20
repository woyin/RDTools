package store

import (
	"context"
	"fmt"
	"strings"
	"time"
)

func (s *Store) searchWikiPages(ctx context.Context, query, projectID string, limit int, titleScore, bodyScore float64) ([]SearchHit, error) {
	rows, err := s.pool.Query(ctx, `SELECT w.id::text,w.title,w.content,w.updated_at,(SELECT max(v.version_number) FROM wiki_page_versions v WHERE v.page_id=w.id) FROM wiki_pages w JOIN wiki_spaces s ON s.id=w.space_id WHERE s.project_id=$1::uuid AND (w.title ILIKE $2 OR w.content ILIKE $2) ORDER BY w.updated_at DESC LIMIT $3`, projectID, "%"+query+"%", limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	hits := []SearchHit{}
	for rows.Next() {
		var id, title string
		var content *string
		var updated time.Time
		var version *int
		if err := rows.Scan(&id, &title, &content, &updated, &version); err != nil {
			return nil, err
		}
		source := contentVersion("wiki_page", title, content)
		if version != nil {
			source = fmt.Sprintf("wiki_version:%d", *version)
		}
		score := bodyScore
		if strings.Contains(strings.ToLower(title), strings.ToLower(query)) {
			score = titleScore
		}
		hits = append(hits, SearchHit{EntityType: "wiki_page", EntityID: id, Title: title, SourceVersion: &source, Snippet: snippet(content, query), UpdatedAt: &updated, Score: score})
	}
	return hits, rows.Err()
}
func (s *Store) searchComments(ctx context.Context, query, projectID string, limit int) ([]SearchHit, error) {
	rows, err := s.pool.Query(ctx, `SELECT c.id::text,c.entity_type,c.content,c.created_at FROM comments c JOIN (
 SELECT 'project' entity_type,id entity_id FROM projects WHERE id=$1::uuid
 UNION ALL SELECT 'work_item',id FROM work_items WHERE project_id=$1::uuid
 UNION ALL SELECT 'release',id FROM releases WHERE project_id=$1::uuid
 UNION ALL SELECT 'sprint',id FROM sprints WHERE project_id=$1::uuid
 UNION ALL SELECT 'test_case',id FROM test_cases WHERE project_id=$1::uuid
 UNION ALL SELECT 'test_run',id FROM test_runs WHERE project_id=$1::uuid
 UNION ALL SELECT 'wiki_page',w.id FROM wiki_pages w JOIN wiki_spaces s ON s.id=w.space_id WHERE s.project_id=$1::uuid
 ) e ON c.entity_type=e.entity_type AND c.entity_id=e.entity_id WHERE c.content ILIKE $2 ORDER BY c.created_at DESC LIMIT $3`, projectID, "%"+query+"%", limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	hits := []SearchHit{}
	for rows.Next() {
		var id, entity, content string
		var created time.Time
		if err := rows.Scan(&id, &entity, &content, &created); err != nil {
			return nil, err
		}
		title := "Comment on " + entity
		source := contentVersion("comment", title, &content)
		hits = append(hits, SearchHit{EntityType: "comment", EntityID: id, Title: title, SourceVersion: &source, Snippet: snippet(&content, query), ProjectID: &projectID, UpdatedAt: &created, Score: 1})
	}
	return hits, rows.Err()
}
