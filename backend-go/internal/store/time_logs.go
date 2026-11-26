package store

import (
	"context"
	"errors"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// TimeLog is one work log entry of a user on a work item.
type TimeLog struct {
	ID           string
	WorkItemID   string
	UserID       string
	Hours        float64
	LoggedDate   time.Time
	Description  *string
	ActivityType string
	CreatedAt    time.Time
	UpdatedAt    time.Time
}

// TimeLogQuery holds the optional time log filters and the paging window.
type TimeLogQuery struct {
	WorkItemID, ProjectID, UserID *string
	DateFrom, DateTo              *string
	Limit, Offset                 int
}

const timeLogColumns = `t.id::text, t.work_item_id::text, t.user_id::text, t.hours, t.logged_date, t.description, t.activity_type, t.created_at, t.updated_at`

func scanTimeLog(row pgx.Row) (TimeLog, error) {
	var log TimeLog
	err := row.Scan(&log.ID, &log.WorkItemID, &log.UserID, &log.Hours, &log.LoggedDate, &log.Description, &log.ActivityType, &log.CreatedAt, &log.UpdatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return log, RuleError{Status: 404, Detail: "工时记录不存在"}
	}
	return log, err
}

func (s *Store) timeLogAccess(ctx context.Context, p authz.Principal, id, action string) error {
	item, err := s.WorkItemByID(ctx, id)
	if err != nil {
		return err
	}
	return EnsureWorkItemAccess(ctx, s, p.UserID, p.IsAdmin, item, action)
}

// CreateTimeLog inserts a time log for the principal after the edit access
// check on the work item.
func (s *Store) CreateTimeLog(ctx context.Context, p authz.Principal, in TimeLog) (TimeLog, error) {
	if err := s.timeLogAccess(ctx, p, in.WorkItemID, authz.ActionEdit); err != nil {
		return TimeLog{}, err
	}
	return scanTimeLog(s.pool.QueryRow(ctx, `INSERT INTO time_logs AS t (id,work_item_id,user_id,hours,logged_date,description,activity_type,created_at,updated_at) VALUES (gen_random_uuid(),$1::uuid,$2::uuid,$3,$4::date,$5,$6,now(),now()) RETURNING `+timeLogColumns, in.WorkItemID, p.UserID, in.Hours, in.LoggedDate, in.Description, in.ActivityType))
}

// ListTimeLogs returns time logs that match the query. A non-admin principal
// only sees visible work items.
func (s *Store) ListTimeLogs(ctx context.Context, p authz.Principal, q TimeLogQuery) ([]TimeLog, error) {
	if q.WorkItemID != nil {
		if err := s.timeLogAccess(ctx, p, *q.WorkItemID, authz.ActionView); err != nil {
			return nil, err
		}
	}
	if q.ProjectID != nil {
		if err := authz.EnsureProjectPermission(ctx, s, p, q.ProjectID, authz.ResourceWorkItems, authz.ActionView); err != nil {
			return nil, err
		}
	}
	sql := `SELECT ` + timeLogColumns + ` FROM time_logs t JOIN work_items w ON w.id=t.work_item_id WHERE true`
	args := []any{}
	if !p.IsAdmin {
		args = append(args, p.UserID)
		sql += ` AND ` + authz.VisibilityClause("$1")
	}
	for _, filter := range []struct {
		value  *string
		clause string
	}{{q.WorkItemID, "t.work_item_id = $%d::uuid"}, {q.ProjectID, "w.project_id = $%d::uuid"}, {q.UserID, "t.user_id = $%d::uuid"}, {q.DateFrom, "t.logged_date >= $%d::date"}, {q.DateTo, "t.logged_date <= $%d::date"}} {
		if filter.value != nil {
			args = append(args, *filter.value)
			sql += " AND " + fmt.Sprintf(filter.clause, len(args))
		}
	}
	args = append(args, q.Limit, q.Offset)
	sql += fmt.Sprintf(` ORDER BY t.logged_date DESC,t.created_at DESC LIMIT $%d OFFSET $%d`, len(args)-1, len(args))
	rows, err := s.pool.Query(ctx, sql, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	logs := []TimeLog{}
	for rows.Next() {
		log, err := scanTimeLog(rows)
		if err != nil {
			return nil, err
		}
		logs = append(logs, log)
	}
	return logs, rows.Err()
}

// TimeLogSummary is the hour total, entry count and activity breakdown of one
// work item.
type TimeLogSummary struct {
	WorkItemID string             `json:"work_item_id"`
	TotalHours float64            `json:"total_hours"`
	EntryCount int                `json:"entry_count"`
	ByActivity map[string]float64 `json:"by_activity"`
}

// SummarizeTimeLogs groups the time logs of one work item by activity type.
func (s *Store) SummarizeTimeLogs(ctx context.Context, p authz.Principal, id string) (TimeLogSummary, error) {
	result := TimeLogSummary{WorkItemID: id, ByActivity: map[string]float64{}}
	if err := s.timeLogAccess(ctx, p, id, authz.ActionView); err != nil {
		return result, err
	}
	rows, err := s.pool.Query(ctx, `SELECT activity_type,sum(hours),count(*) FROM time_logs WHERE work_item_id=$1::uuid GROUP BY activity_type`, id)
	if err != nil {
		return result, err
	}
	defer rows.Close()
	for rows.Next() {
		var activity string
		var hours float64
		var count int
		if err := rows.Scan(&activity, &hours, &count); err != nil {
			return result, err
		}
		result.ByActivity[activity] = hours
		result.TotalHours += hours
		result.EntryCount += count
	}
	return result, rows.Err()
}

// Values contains only validated fields explicitly present in the PUT body.
func (s *Store) MutateTimeLog(ctx context.Context, p authz.Principal, id string, values map[string]any, remove bool) (TimeLog, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return TimeLog{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	log, err := scanTimeLog(tx.QueryRow(ctx, `SELECT `+timeLogColumns+` FROM time_logs t WHERE t.id=$1::uuid FOR UPDATE`, id))
	if err != nil {
		return log, err
	}
	var item WorkItem
	err = tx.QueryRow(ctx, `SELECT project_id::text,reporter_id::text FROM work_items WHERE id=$1::uuid`, log.WorkItemID).Scan(&item.ProjectID, &item.ReporterID)
	if err != nil {
		return log, err
	}
	if err = EnsureWorkItemAccess(ctx, tx, p.UserID, p.IsAdmin, item, authz.ActionEdit); err != nil {
		return log, err
	}
	operation := "修改"
	if remove {
		operation = "删除"
	}
	if log.UserID != p.UserID && !p.IsAdmin {
		return log, RuleError{Status: 403, Detail: "只能" + operation + "自己的工时记录"}
	}
	if remove {
		_, err = tx.Exec(ctx, `DELETE FROM time_logs WHERE id=$1::uuid`, id)
	} else if len(values) > 0 {
		sql := `UPDATE time_logs t SET updated_at=now()`
		args := []any{id}
		for _, name := range []string{"hours", "logged_date", "description", "activity_type"} {
			if v, ok := values[name]; ok {
				args = append(args, v)
				sql += fmt.Sprintf(", %s=$%d", name, len(args))
			}
		}
		log, err = scanTimeLog(tx.QueryRow(ctx, sql+` WHERE t.id=$1::uuid RETURNING `+timeLogColumns, args...))
	}
	if err != nil {
		return log, err
	}
	return log, tx.Commit(ctx)
}
