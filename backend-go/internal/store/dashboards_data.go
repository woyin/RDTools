package store

import (
	"context"
	"encoding/json"
	"fmt"
	"math"
	"time"
)

// DashboardWidgetData retrieves a widget configuration through the dashboard access check and resolves its data.
func (s *Store) DashboardWidgetData(ctx context.Context, user, id, widget string) (map[string]any, error) {
	d, err := s.DashboardGet(ctx, user, id)
	if err != nil {
		return nil, err
	}
	var selected map[string]any
	for _, raw := range d["widgets"].([]any) {
		v := raw.(map[string]any)
		if v["id"] == widget {
			selected = v
			break
		}
	}
	if selected == nil {
		return nil, RuleError{Status: 404, Detail: "组件不存在"}
	}
	result := map[string]any{"widget_id": widget, "widget_type": selected["widget_type"], "title": selected["title"]}
	if d["project_id"] == nil {
		result["data"] = map[string]any{"error": "Project scope is required for live widget data"}
		return result, nil
	}
	config := map[string]any{}
	if text, ok := selected["config"].(string); ok {
		_ = json.Unmarshal([]byte(text), &config)
		if config == nil {
			config = map[string]any{}
		}
	}
	data, err := s.dashboardLiveData(ctx, d["project_id"].(string), selected["widget_type"].(string), config)
	if err != nil {
		return nil, err
	}
	result["data"] = data
	return result, nil
}

// dashboardLiveData executes project-scoped widget queries using the stored widget configuration.
func (s *Store) dashboardLiveData(ctx context.Context, project, kind string, config map[string]any) (map[string]any, error) {
	number := func(key string, defaultValue int) int {
		if v, ok := config[key].(float64); ok {
			return int(v)
		}
		return defaultValue
	}
	count := func(extra string, args ...any) (int, error) {
		var n int
		values := append([]any{project}, args...)
		err := s.pool.QueryRow(ctx, `SELECT count(*) FROM work_items WHERE project_id=$1::uuid `+extra, values...).Scan(&n)
		return n, err
	}
	switch kind {
	case "chart_number":
		extra := ""
		args := []any{}
		if status, ok := config["status"].(string); ok && status != "" {
			extra = `AND status=$2`
			args = append(args, status)
		}
		n, err := count(extra, args...)
		label := any("Total")
		if v, ok := config["label"]; ok {
			label = v
		}
		return map[string]any{"value": n, "label": label}, err
	case "chart_burndown":
		total, err := count("")
		if err != nil {
			return nil, err
		}
		done, err := count(`AND status IN ('done','closed')`)
		percent := 0.0
		if total > 0 {
			percent = math.Round(float64(done)/float64(total)*1000) / 10
		}
		return map[string]any{"total_items": total, "completed_items": done, "remaining_items": total - done, "completion_percentage": percent}, err
	case "list_recent":
		rows, err := s.pool.Query(ctx, `SELECT jsonb_build_object('id',id::text,'title',title,'status',status,'type',type,'priority',priority,'updated_at',updated_at) FROM work_items WHERE project_id=$1::uuid ORDER BY updated_at DESC LIMIT $2`, project, number("limit", 10))
		if err != nil {
			return nil, err
		}
		defer rows.Close()
		items := []map[string]any{}
		for rows.Next() {
			var raw []byte
			if err := rows.Scan(&raw); err != nil {
				return nil, err
			}
			v, err := dashboardObject(raw)
			if err != nil {
				return nil, err
			}
			items = append(items, v)
		}
		return map[string]any{"items": items}, rows.Err()
	case "chart_line", "chart_area":
		rows, err := s.pool.Query(ctx, `SELECT created_at::date::text,count(*) FROM work_items WHERE project_id=$1::uuid AND created_at >= $2 GROUP BY created_at::date ORDER BY created_at::date`, project, time.Now().AddDate(0, 0, -number("days", 30)))
		if err != nil {
			return nil, err
		}
		defer rows.Close()
		series := []map[string]any{}
		for rows.Next() {
			var date string
			var n int
			if err := rows.Scan(&date, &n); err != nil {
				return nil, err
			}
			series = append(series, map[string]any{"date": date, "value": n})
		}
		return map[string]any{"series": series}, rows.Err()
	case "chart_bar", "chart_pie", "custom_query":
		return s.dashboardGroupedData(ctx, project, kind, config)
	}
	if data, ok := config["data"].(map[string]any); ok {
		return data, nil
	}
	return map[string]any{}, nil
}

func (s *Store) dashboardGroupedData(ctx context.Context, project, kind string, config map[string]any) (map[string]any, error) {
	field := "status"
	key := "categories"
	label := "name"
	value := "value"
	if kind == "chart_bar" && config["group_by"] == "type" {
		field = "type"
	}
	if kind == "chart_pie" {
		key = "slices"
		label = "label"
		if config["group_by"] == "priority" {
			field = "priority"
		}
	}
	if kind == "custom_query" {
		if config["template"] != "items_by_priority" {
			return map[string]any{"error": fmt.Sprintf("Unknown template: %v", config["template"])}, nil
		}
		field = "priority"
		key = "results"
		label = "priority"
		value = "count"
	}
	rows, err := s.pool.Query(ctx, `SELECT `+field+`,count(*) FROM work_items WHERE project_id=$1::uuid GROUP BY `+field, project)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	entries := []map[string]any{}
	for rows.Next() {
		var name *string
		var n int
		if err := rows.Scan(&name, &n); err != nil {
			return nil, err
		}
		text := "None"
		if name != nil {
			text = *name
		}
		entries = append(entries, map[string]any{label: text, value: n})
	}
	return map[string]any{key: entries}, rows.Err()
}
