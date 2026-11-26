package store

import (
	"context"
	"errors"
	"fmt"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"time"
)

// ReportExportInput selects the report to export: its type, title, optional
// project or sprint scope and extra filters.
type ReportExportInput struct {
	ReportType string         `json:"report_type"`
	Title      string         `json:"title"`
	ProjectID  *string        `json:"project_id"`
	SprintID   *string        `json:"sprint_id"`
	Filters    map[string]any `json:"filters"`
}

// ReportsExportRows returns the rows of the requested report. It is read-only.
// When a project is given, the caller needs view access to it.
func (s *Store) ReportsExportRows(ctx context.Context, p authz.Principal, input ReportExportInput) ([]map[string]any, error) {
	if input.ProjectID != nil {
		if err := authz.CanViewProject(ctx, s.pool, p, input.ProjectID); err != nil {
			return nil, err
		}
	}
	value := func(v *string) string {
		if v == nil {
			return ""
		}
		return *v
	}
	rows := []map[string]any{{"field": "report_type", "value": input.ReportType}, {"field": "title", "value": input.Title}, {"field": "project_id", "value": value(input.ProjectID)}, {"field": "sprint_id", "value": value(input.SprintID)}, {"field": "generated_at", "value": time.Now().UTC().Format(time.RFC3339Nano)}}
	args := []any{input.ProjectID, input.SprintID}
	where := ` WHERE ($1::uuid IS NULL OR w.project_id=$1::uuid) AND ($2::uuid IS NULL OR EXISTS(SELECT 1 FROM sprint_items i WHERE i.sprint_id=$2::uuid AND i.work_item_id=w.id))`
	for _, key := range []string{"status", "type", "priority"} {
		if v, ok := input.Filters[key]; ok {
			args = append(args, v)
			where += fmt.Sprintf(` AND w.%s=ANY($%d::text[])`, key, len(args))
		}
	}
	field := ""
	switch input.ReportType {
	case "work_item_summary":
		field = "status"
	case "work_item_by_type":
		field = "type"
	case "work_item_by_priority":
		field = "priority"
	}
	if field != "" {
		groups, err := projectCRUDRows(ctx, s, `SELECT w.`+field+` AS name,count(*) AS count FROM work_items w`+where+` GROUP BY w.`+field, args...)
		if err != nil {
			return nil, err
		}
		for _, g := range groups {
			rows = append(rows, map[string]any{"field": field + "_" + fmt.Sprint(g["name"]), "value": g["count"]})
		}
	}
	if input.ReportType == "sprint_progress" && input.SprintID != nil {
		var name, status string
		err := s.pool.QueryRow(ctx, `SELECT name,status FROM sprints WHERE id=$1::uuid`, *input.SprintID).Scan(&name, &status)
		if err != nil && !errors.Is(err, pgx.ErrNoRows) {
			return nil, err
		}
		if err == nil {
			rows = append(rows, map[string]any{"field": "sprint_name", "value": name}, map[string]any{"field": "sprint_status", "value": status})
		}
	}
	if input.ReportType == "work_item_completion" || input.ReportType == "sprint_progress" {
		var total, done int
		if err := s.pool.QueryRow(ctx, `SELECT count(*),count(*) FILTER(WHERE status IN('done','closed')) FROM work_items w`+where, args...).Scan(&total, &done); err != nil {
			return nil, err
		}
		rate := "0%"
		if total > 0 {
			rate = fmt.Sprintf("%.1f%%", float64(done)/float64(total)*100)
		}
		rateField := "completion_rate"
		if input.ReportType == "sprint_progress" {
			rateField = "progress"
		}
		rows = append(rows, map[string]any{"field": "total_items", "value": total}, map[string]any{"field": "completed_items", "value": done}, map[string]any{"field": "remaining_items", "value": total - done}, map[string]any{"field": rateField, "value": rate})
	}
	return rows, nil
}
