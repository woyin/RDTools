package store

import (
	"context"
	"fmt"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"math"
	"sort"
	"time"
)

// reportsManagementRisk renders one item as an overdue/blocked risk entry.
func reportsManagementRisk(i projectCRUDItem) map[string]any {
	return map[string]any{"work_item_id": i.ID, "key": i.Key, "title": i.Title, "status": i.Status, "due_date": projectCRUDDatePointer(i.Due), "owner_name": i.OwnerName}
}

// reportsManagementWindow is the open-item scan result for the report window.
type reportsManagementWindow struct {
	overdue                           []map[string]any
	remaining                         float64
	window, knownRemaining, unplanned int
}

// reportsManagementScan walks open items once: it collects overdue items,
// counts items overlapping [from, to], and sums their remaining estimates.
// Items without any date are counted as unplanned. It is pure.
func reportsManagementScan(items []projectCRUDItem, from, to, asOf time.Time) reportsManagementWindow {
	w := reportsManagementWindow{overdue: []map[string]any{}}
	for _, i := range items {
		if i.Category == "done" {
			continue
		}
		if i.Due != nil && i.Due.Before(asOf) {
			w.overdue = append(w.overdue, reportsManagementRisk(i))
		}
		start, end := i.Start, i.Due
		if start == nil {
			start = end
		}
		if end == nil {
			end = start
		}
		if start == nil {
			w.unplanned++
			continue
		}
		if start.After(to) || end.Before(from) {
			continue
		}
		w.window++
		if i.Estimate != nil {
			w.remaining += *i.Estimate
			w.knownRemaining++
		}
	}
	return w
}

// reportsManagementHours builds the work_hours section: original estimates of
// open window items, remaining estimates from w, and logged actual hours per
// day and per person. It is read-only.
func reportsManagementHours(ctx context.Context, q Querier, id string, ids []string, from, to time.Time, w reportsManagementWindow) (map[string]any, []map[string]any, error) {
	original := 0.0
	knownOriginal := 0
	originalRows, err := projectCRUDRows(ctx, q, `SELECT original_estimate::float8 AS original_estimate FROM work_items WHERE id=ANY($1::uuid[]) AND COALESCE(start_date,due_date)<=$3::date AND COALESCE(due_date,start_date)>=$2::date AND status NOT IN(SELECT key FROM workflow_statuses WHERE project_id=$4::uuid AND category='done')`, ids, from, to, id)
	if err != nil {
		return nil, nil, err
	}
	for _, row := range originalRows {
		if v, ok := row["original_estimate"].(float64); ok {
			original += v
			knownOriginal++
		}
	}
	daily, err := projectCRUDRows(ctx, q, `SELECT logged_date,sum(hours)::float8 AS hours,count(*) AS log_count FROM time_logs WHERE work_item_id=ANY($1::uuid[]) AND logged_date BETWEEN $2::date AND $3::date GROUP BY logged_date ORDER BY logged_date`, ids, from, to)
	if err != nil {
		return nil, nil, err
	}
	people, err := projectCRUDRows(ctx, q, `SELECT t.user_id,COALESCE(NULLIF(u.full_name,''),u.username,'未知用户') AS user_name,sum(t.hours)::float8 AS hours,count(*) AS log_count FROM time_logs t LEFT JOIN users u ON u.id=t.user_id WHERE work_item_id=ANY($1::uuid[]) AND logged_date BETWEEN $2::date AND $3::date GROUP BY t.user_id,u.full_name,u.username ORDER BY t.user_id`, ids, from, to)
	if err != nil {
		return nil, nil, err
	}
	actual := 0.0
	for _, row := range daily {
		actual += row["hours"].(float64)
	}
	round := func(v float64) float64 { return math.RoundToEven(v*100) / 100 }
	hours := map[string]any{}
	hours["original_estimate_hours"] = round(original)
	hours["remaining_estimate_hours"] = round(w.remaining)
	hours["actual_hours"] = round(actual)
	hours["unestimated_original_count"] = w.window - knownOriginal
	hours["unestimated_remaining_count"] = w.window - w.knownRemaining
	hours["unplanned_item_count"] = w.unplanned
	hours["daily_actual"] = daily
	hours["actual_by_person"] = people
	return hours, daily, nil
}

// reportsManagementBlocked lists open items blocked by open visible items or
// by items the caller cannot see (counted in restricted_blocker_count).
// It is read-only.
func reportsManagementBlocked(ctx context.Context, q Querier, id string, ids []string, items []projectCRUDItem, byID map[string]projectCRUDItem) ([]map[string]any, error) {
	links, err := projectCRUDRows(ctx, q, `SELECT l.source_id,l.target_id,l.link_type FROM work_item_links l JOIN work_items a ON a.id=l.source_id JOIN work_items b ON b.id=l.target_id WHERE a.project_id=$1::uuid AND b.project_id=$1::uuid AND l.link_type IN('blocks','blocked_by') AND (a.id=ANY($2::uuid[]) OR b.id=ANY($2::uuid[]))`, id, ids)
	if err != nil {
		return nil, err
	}
	blockers := map[string]map[string]bool{}
	hidden := map[string]int{}
	for _, link := range links {
		source, target := link["source_id"].(string), link["target_id"].(string)
		if link["link_type"] == "blocked_by" {
			source, target = target, source
		}
		blocked, ok := byID[target]
		if !ok || blocked.Category == "done" {
			continue
		}
		blocker, ok := byID[source]
		if !ok {
			hidden[target]++
		} else if blocker.Category != "done" {
			if blockers[target] == nil {
				blockers[target] = map[string]bool{}
			}
			title := blocker.Title
			if blocker.Key != nil {
				title = *blocker.Key
			}
			blockers[target][title] = true
		}
	}
	blocked := []map[string]any{}
	for _, i := range items {
		if len(blockers[i.ID])+hidden[i.ID] == 0 {
			continue
		}
		entry := reportsManagementRisk(i)
		titles := []string{}
		for title := range blockers[i.ID] {
			titles = append(titles, title)
		}
		sort.Strings(titles)
		entry["blocker_titles"] = titles
		entry["restricted_blocker_count"] = hidden[i.ID]
		blocked = append(blocked, entry)
	}
	return blocked, nil
}

// reportsManagementSortRisk orders risk entries by due date (undated last),
// then by key. The sort is stable.
func reportsManagementSortRisk(rows []map[string]any) {
	date := func(v map[string]any) string {
		if value, ok := v["due_date"].(string); ok {
			return value
		}
		return "9999-12-31"
	}
	sort.SliceStable(rows, func(a, b int) bool {
		if date(rows[a]) == date(rows[b]) {
			return fmt.Sprint(rows[a]["key"]) < fmt.Sprint(rows[b]["key"])
		}
		return date(rows[a]) < date(rows[b])
	})
}

// reportsManagementMilestones returns the project milestones with item,
// completed and open counts taken from the visible items. It is read-only.
func reportsManagementMilestones(ctx context.Context, q Querier, id string, items []projectCRUDItem) ([]map[string]any, error) {
	milestones, err := projectCRUDRows(ctx, q, `SELECT id AS milestone_id,name,status,due_date::date FROM milestones WHERE project_id=$1::uuid ORDER BY due_date,name`, id)
	if err != nil {
		return nil, err
	}
	for _, m := range milestones {
		count, done := 0, 0
		for _, i := range items {
			if i.Milestone != nil && *i.Milestone == m["milestone_id"] {
				count++
				if i.Category == "done" {
					done++
				}
			}
		}
		m["item_count"] = count
		m["completed_item_count"] = done
		m["open_item_count"] = count - done
	}
	return milestones, nil
}

// reportsManagementDefects counts visible bugs created inside [from, to] by
// type, severity, resolution, status category and priority. It is read-only.
func reportsManagementDefects(ctx context.Context, q Querier, ids []string, byID map[string]projectCRUDItem, from, to time.Time) (map[string]any, error) {
	defects := map[string]any{"total": 0}
	for _, key := range []string{"by_type", "by_severity", "by_resolution", "by_status_category", "by_priority"} {
		defects[key] = map[string]int{}
	}
	bugs, err := projectCRUDRows(ctx, q, `SELECT id,type,severity,resolution,status,priority FROM work_items WHERE id=ANY($1::uuid[]) AND type='bug' AND created_at::date BETWEEN $2::date AND $3::date`, ids, from, to)
	if err != nil {
		return nil, err
	}
	defects["total"] = len(bugs)
	for _, bug := range bugs {
		for key, field := range map[string]string{"by_type": "type", "by_severity": "severity", "by_resolution": "resolution", "by_status_category": "status", "by_priority": "priority"} {
			name := "unspecified"
			if value, ok := bug[field].(string); ok && value != "" {
				name = value
			}
			if field == "status" {
				name = byID[bug["id"].(string)].Category
			}
			defects[key].(map[string]int)[name]++
		}
	}
	return defects, nil
}

// reportsManagementWarnings lists the data-quality caveats shown with a report.
func reportsManagementWarnings(complete bool, dailyCount int, w reportsManagementWindow, knownOriginal int) []string {
	warnings := []string{}
	if !complete {
		warnings = append(warnings, "当前身份只能查看部分项目事项；工时、负荷、依赖、里程碑和缺陷数字只统计可见记录。")
	}
	if dailyCount == 0 {
		warnings = append(warnings, "所选日期区间没有已登记工时；实际工时为 0，未生成历史曲线。")
	}
	if w.knownRemaining != w.window {
		warnings = append(warnings, fmt.Sprintf("日期区间内有 %d 项缺少剩余工时估算。", w.window-w.knownRemaining))
	}
	if knownOriginal != w.window {
		warnings = append(warnings, fmt.Sprintf("日期区间内有 %d 项缺少原始工时估算。", w.window-knownOriginal))
	}
	if w.unplanned > 0 {
		warnings = append(warnings, fmt.Sprintf("有 %d 项没有计划日期，未计入区间工时估算。", w.unplanned))
	}
	return append(warnings, "工时历史仅由实际工时记录按登记日期汇总；当前估算未回填为历史曲线。")
}

// ReportsManagement builds the project management report for [from, to],
// measured from asOf: hours, workload, overdue and blocked items, milestones,
// defects and data-quality warnings.
//
// It is read-only and issues several separate pool queries without a shared
// snapshot or row locks. It requires project view access; the workload section
// additionally requires work_items and sprints view access. A range with
// to before from is rejected with a 422. Items hidden from the caller are
// excluded and visibility_complete reports whether any were.
func (s *Store) ReportsManagement(ctx context.Context, p authz.Principal, id string, from, to, asOf time.Time) (map[string]any, error) {
	if err := authz.CanViewProject(ctx, s.pool, p, &id); err != nil {
		return nil, err
	}
	if to.Before(from) {
		return nil, RuleError{Status: 422, Detail: "结束日期不能早于开始日期"}
	}
	items, err := s.projectCRUDItems(ctx, p, id)
	if err != nil {
		return nil, err
	}
	var total int
	if err := s.pool.QueryRow(ctx, `SELECT count(*) FROM work_items WHERE project_id=$1::uuid`, id).Scan(&total); err != nil {
		return nil, err
	}
	complete := total == len(items)
	ids := []string{}
	byID := map[string]projectCRUDItem{}
	for _, i := range items {
		ids = append(ids, i.ID)
		byID[i.ID] = i
	}
	workload, err := s.ProjectCRUDWorkload(ctx, p, id, from, to, asOf)
	if err != nil {
		return nil, err
	}
	w := reportsManagementScan(items, from, to, asOf)
	hours, daily, err := reportsManagementHours(ctx, s, id, ids, from, to, w)
	if err != nil {
		return nil, err
	}
	blocked, err := reportsManagementBlocked(ctx, s, id, ids, items, byID)
	if err != nil {
		return nil, err
	}
	reportsManagementSortRisk(w.overdue)
	reportsManagementSortRisk(blocked)
	milestones, err := reportsManagementMilestones(ctx, s, id, items)
	if err != nil {
		return nil, err
	}
	defects, err := reportsManagementDefects(ctx, s, ids, byID, from, to)
	if err != nil {
		return nil, err
	}
	// unestimated_original_count already holds window-knownOriginal.
	knownOriginal := w.window - hours["unestimated_original_count"].(int)
	warnings := reportsManagementWarnings(complete, len(daily), w, knownOriginal)
	return map[string]any{"project_id": id, "date_from": from.Format(time.DateOnly), "date_to": to.Format(time.DateOnly), "as_of": asOf.Format(time.DateOnly), "visible_work_item_count": len(items), "visibility_complete": complete, "work_hours": hours, "workload": workload, "overdue_items": w.overdue, "blocked_items": blocked, "milestones": milestones, "defects": defects, "warnings": warnings}, nil
}
