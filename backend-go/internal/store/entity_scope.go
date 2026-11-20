package store

import (
	"context"
	"errors"
	"github.com/jackc/pgx/v5"
)

func resolveEntityProject(ctx context.Context, q Querier, kind, id string) (string, error) {
	var sql string
	switch kind {
	case "project":
		sql = `SELECT id::text FROM projects WHERE id=$1::uuid`
	case "work_item", "release", "sprint", "test_case", "test_run":
		table := map[string]string{"work_item": "work_items", "release": "releases", "sprint": "sprints", "test_case": "test_cases", "test_run": "test_runs"}[kind]
		sql = `SELECT project_id::text FROM ` + table + ` WHERE id=$1::uuid`
	case "wiki_page":
		sql = `SELECT s.project_id::text FROM wiki_pages p JOIN wiki_spaces s ON s.id=p.space_id WHERE p.id=$1::uuid`
	case "requirement", "issue":
		sql = `SELECT project_id::text FROM work_items WHERE id=COALESCE((SELECT id FROM work_items WHERE id=$1::uuid),(SELECT work_item_id FROM legacy_id_map WHERE entity_type=$2 AND legacy_id=$1::uuid))`
	default:
		return "", RuleError{Status: 400, Detail: "不支持的实体类型"}
	}
	var project *string
	args := []any{id}
	if kind == "requirement" || kind == "issue" {
		args = append(args, kind)
	}
	err := q.QueryRow(ctx, sql, args...).Scan(&project)
	if errors.Is(err, pgx.ErrNoRows) || (err == nil && project == nil) {
		return "", RuleError{Status: 404, Detail: "关联实体不存在"}
	}
	if err != nil {
		return "", err
	}
	return *project, nil
}
