package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

func dashboardObject(raw []byte) (map[string]any, error) {
	var v map[string]any
	err := json.Unmarshal(raw, &v)
	return v, err
}

// DashboardGet retrieves a dashboard within the requesting user's scope.
func (s *Store) DashboardGet(ctx context.Context, user, id string) (map[string]any, error) {
	var raw []byte
	err := s.pool.QueryRow(ctx, `SELECT to_jsonb(d)||jsonb_build_object('widgets',COALESCE((SELECT jsonb_agg(to_jsonb(w)) FROM dashboard_widgets w WHERE w.dashboard_id=d.id),'[]'::jsonb)) FROM dashboards d WHERE id=$1::uuid AND owner_id=$2::uuid`, id, user).Scan(&raw)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, RuleError{Status: 404, Detail: "仪表盘不存在"}
	}
	if err != nil {
		return nil, err
	}
	return dashboardObject(raw)
}

// DashboardList returns dashboards visible in the requested scope.
func (s *Store) DashboardList(ctx context.Context, p authz.Principal, project *string) ([]map[string]any, error) {
	if project != nil {
		if err := authz.EnsureProjectPermission(ctx, s.pool, p, project, authz.ResourceDashboards, authz.ActionView); err != nil {
			return nil, err
		}
	}
	rows, err := s.pool.Query(ctx, `SELECT id::text FROM dashboards WHERE owner_id=$1::uuid AND ($2::uuid IS NULL OR project_id=$2::uuid)`, p.UserID, project)
	if err != nil {
		return nil, err
	}
	ids := []string{}
	for rows.Next() {
		var id string
		if err := rows.Scan(&id); err != nil {
			rows.Close()
			return nil, err
		}
		ids = append(ids, id)
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return nil, err
	}
	out := make([]map[string]any, 0, len(ids))
	for _, id := range ids {
		v, err := s.DashboardGet(ctx, p.UserID, id)
		if err != nil {
			return nil, err
		}
		out = append(out, v)
	}
	return out, nil
}

// DashboardCreate stores a dashboard for its owner.
func (s *Store) DashboardCreate(ctx context.Context, p authz.Principal, body map[string]any) (map[string]any, error) {
	var project *string
	if v, ok := body["project_id"].(string); ok {
		project = &v
		if err := authz.EnsureProjectPermission(ctx, s.pool, p, project, authz.ResourceDashboards, authz.ActionCreate); err != nil {
			return nil, err
		}
	}
	shared := false
	if v, ok := body["is_shared"].(bool); ok {
		shared = v
	}
	var id string
	err := s.pool.QueryRow(ctx, `INSERT INTO dashboards(id,owner_id,project_id,name,is_shared,layout,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3,$4,$5,now(),now()) RETURNING id::text`, p.UserID, project, body["name"], shared, body["layout"]).Scan(&id)
	if err != nil {
		return nil, err
	}
	return s.DashboardGet(ctx, p.UserID, id)
}

// DashboardMutate applies changes to a dashboard in the requesting user's scope.
func (s *Store) DashboardMutate(ctx context.Context, user, id, widget, method string, body map[string]any) (any, error) {
	if _, err := s.DashboardGet(ctx, user, id); err != nil {
		return nil, err
	}
	if widget == "" && method == "DELETE" {
		tx, err := s.pool.Begin(ctx)
		if err != nil {
			return nil, err
		}
		defer tx.Rollback(ctx)
		if _, err = tx.Exec(ctx, `DELETE FROM dashboard_widgets WHERE dashboard_id=$1::uuid`, id); err != nil {
			return nil, err
		}
		if _, err = tx.Exec(ctx, `DELETE FROM dashboards WHERE id=$1::uuid AND owner_id=$2::uuid`, id, user); err != nil {
			return nil, err
		}
		return nil, tx.Commit(ctx)
	}
	if widget == "" {
		if err := s.dashboardUpdate(ctx, "dashboards", id, "", body); err != nil {
			return nil, err
		}
		return s.DashboardGet(ctx, user, id)
	}
	if widget == "new" {
		defaults := map[string]any{"widget_type": "chart_number", "position_x": 0, "position_y": 0, "width": 4, "height": 3}
		for k, v := range defaults {
			if _, ok := body[k]; !ok {
				body[k] = v
			}
		}
		var raw []byte
		err := s.pool.QueryRow(ctx, `INSERT INTO dashboard_widgets(id,dashboard_id,widget_type,title,config,position_x,position_y,width,height,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2,$3,$4,$5,$6,$7,$8,now(),now()) RETURNING to_jsonb(dashboard_widgets)`, id, body["widget_type"], body["title"], body["config"], body["position_x"], body["position_y"], body["width"], body["height"]).Scan(&raw)
		if err != nil {
			return nil, err
		}
		return dashboardObject(raw)
	}
	if method == "DELETE" {
		result, err := s.pool.Exec(ctx, `DELETE FROM dashboard_widgets WHERE id=$1::uuid AND dashboard_id=$2::uuid`, widget, id)
		if err != nil {
			return nil, err
		}
		if result.RowsAffected() == 0 {
			return nil, RuleError{Status: 404, Detail: "组件不存在"}
		}
		return nil, nil
	}
	if err := s.dashboardUpdate(ctx, "dashboard_widgets", widget, id, body); err != nil {
		return nil, err
	}
	var raw []byte
	err := s.pool.QueryRow(ctx, `SELECT to_jsonb(w) FROM dashboard_widgets w WHERE id=$1::uuid AND dashboard_id=$2::uuid`, widget, id).Scan(&raw)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, RuleError{Status: 404, Detail: "组件不存在"}
	}
	if err != nil {
		return nil, err
	}
	return dashboardObject(raw)
}
func (s *Store) dashboardUpdate(ctx context.Context, table, id, parent string, body map[string]any) error {
	allowed := []string{"name", "is_shared", "layout"}
	if parent != "" {
		allowed = []string{"widget_type", "title", "config", "position_x", "position_y", "width", "height"}
	}
	args := []any{id}
	sql := `UPDATE ` + table + ` SET updated_at=now()`
	for _, key := range allowed {
		if value, ok := body[key]; ok {
			args = append(args, value)
			sql += fmt.Sprintf(",%s=$%d", key, len(args))
		}
	}
	sql += ` WHERE id=$1::uuid`
	if parent != "" {
		args = append(args, parent)
		sql += fmt.Sprintf(` AND dashboard_id=$%d::uuid`, len(args))
	}
	_, err := s.pool.Exec(ctx, sql, args...)
	return err
}
