package store

import (
	"context"
	"encoding/json"
	"errors"

	"github.com/jackc/pgx/v5"
)

// RequirementTraceability returns the per-requirement coverage JSON of one
// project: test case count, defect count, result count and coverage status.
func (s *Store) RequirementTraceability(ctx context.Context, project string) (json.RawMessage, error) {
	var result json.RawMessage
	err := s.pool.QueryRow(ctx, `WITH req AS (
 SELECT id, title, requirement_kind AS type, status, priority, rank, created_at FROM work_items WHERE project_id=$1::uuid AND requirement_kind IS NOT NULL
 ), cases AS (
 SELECT c.id,c.work_item_id FROM test_cases c JOIN req ON req.id=c.work_item_id
 ), case_counts AS (
 SELECT work_item_id,count(*) AS n FROM cases GROUP BY work_item_id
 ), results AS (
 SELECT c.work_item_id,count(*) AS n,count(*) FILTER(WHERE r.status IN ('failed','blocked')) AS failed
 FROM cases c JOIN test_run_results r ON r.test_case_id=c.id GROUP BY c.work_item_id
 ), defects AS (
 SELECT l.target_id,count(*) AS n FROM work_item_links l JOIN work_items bug ON bug.id=l.source_id AND bug.type='bug'
 JOIN req ON req.id=l.target_id WHERE l.link_type='relates_to' GROUP BY l.target_id
 ) SELECT coalesce((SELECT json_agg(json_build_object(
 'requirement_id', req.id,'work_item_id',req.id,'title',req.title,'type',req.type,'status',req.status,'priority',req.priority,
 'test_case_count',coalesce(c.n,0),'issue_count',coalesce(d.n,0),'test_result_count',coalesce(r.n,0),
 'failed_or_blocked_results',coalesce(r.failed,0),'coverage_status',CASE WHEN r.failed>0 OR d.n>0 THEN 'at_risk' WHEN c.n>0 THEN 'covered' ELSE 'uncovered' END
 ) ORDER BY req.rank,req.created_at) FROM req LEFT JOIN case_counts c ON c.work_item_id=req.id
 LEFT JOIN results r ON r.work_item_id=req.id LEFT JOIN defects d ON d.target_id=req.id),'[]')
 FROM projects WHERE id=$1::uuid`, project).Scan(&result)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, RuleError{Status: 404, Detail: "项目不存在"}
	}
	return result, err
}
