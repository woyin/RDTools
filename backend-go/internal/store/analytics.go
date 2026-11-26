package store

import (
	"context"
	"errors"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// AnalyticsOverview reads summary analytics for projects available to the caller.
func (s *Store) AnalyticsOverview(ctx context.Context, p authz.Principal, id string) (map[string]any, error) {
	if err := authz.CanViewProject(ctx, s.pool, p, &id); err != nil {
		return nil, err
	}
	var name, key, status string
	if err := s.pool.QueryRow(ctx, `SELECT name,key,status FROM projects WHERE id=$1::uuid`, id).Scan(&name, &key, &status); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, RuleError{Status: 404, Detail: "项目不存在"}
		}
		return nil, err
	}
	count := func(sql string) (int, error) { var n int; err := s.pool.QueryRow(ctx, sql, id).Scan(&n); return n, err }
	grouped := func(table, field, extra string) (map[string]int, error) {
		rows, err := s.pool.Query(ctx, `SELECT `+field+`,count(*) FROM `+table+` WHERE project_id=$1::uuid `+extra+` GROUP BY `+field, id)
		if err != nil {
			return nil, err
		}
		defer rows.Close()
		out := map[string]int{}
		for rows.Next() {
			var k *string
			var n int
			if err := rows.Scan(&k, &n); err != nil {
				return nil, err
			}
			if k == nil {
				out["None"] = n
			} else {
				out[*k] = n
			}
		}
		return out, rows.Err()
	}
	total, err := count(`SELECT count(*) FROM work_items WHERE project_id=$1::uuid AND requirement_kind IS NOT NULL`)
	if err != nil {
		return nil, err
	}
	covered, err := count(`SELECT count(DISTINCT work_item_id) FROM test_cases WHERE project_id=$1::uuid`)
	if err != nil {
		return nil, err
	}
	bugs, err := count(`SELECT count(*) FROM work_items WHERE project_id=$1::uuid AND type='bug'`)
	if err != nil {
		return nil, err
	}
	result := map[string]any{"project": map[string]any{"id": id, "name": name, "key": key, "status": status}, "requirements": map[string]any{"total": total, "covered_by_tests": covered}, "issues": map[string]any{"by_type": map[string]int{"bug": bugs}}, "testing": map[string]any{}, "releases": map[string]any{}, "approvals": map[string]any{}}
	specs := []struct{ section, key, table, field, extra string }{{"requirements", "by_status", "work_items", "status", "AND requirement_kind IS NOT NULL"}, {"issues", "by_status", "work_items", "status", "AND type='bug'"}, {"issues", "by_priority", "work_items", "priority", "AND type='bug'"}, {"testing", "cases_by_status", "test_cases", "status", ""}, {"testing", "runs_by_status", "test_runs", "status", ""}, {"releases", "by_status", "releases", "status", ""}, {"approvals", "by_status", "approval_requests", "status", ""}}
	for _, q := range specs {
		v, err := grouped(q.table, q.field, q.extra)
		if err != nil {
			return nil, err
		}
		result[q.section].(map[string]any)[q.key] = v
	}
	rows, err := s.pool.Query(ctx, `SELECT t.status,count(*) FROM test_run_results t JOIN test_runs r ON r.id=t.run_id WHERE r.project_id=$1::uuid GROUP BY t.status`, id)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	results := map[string]int{}
	for rows.Next() {
		var status string
		var n int
		if err := rows.Scan(&status, &n); err != nil {
			return nil, err
		}
		results[status] = n
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	result["testing"].(map[string]any)["results_by_status"] = results
	return result, nil
}
