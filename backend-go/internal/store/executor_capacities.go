package store

import (
	"context"
	"encoding/json"
	"errors"
	"github.com/jackc/pgx/v5"
	"time"
)

// ExecutorCapacity records a project or sprint capacity allocation and its revision.
type ExecutorCapacity struct {
	ID               string    `json:"id"`
	ProjectID        string    `json:"project_id"`
	SprintID         *string   `json:"sprint_id"`
	UserID           string    `json:"user_id"`
	Kind             string    `json:"capacity_kind"`
	Hours            *float64  `json:"available_hours_per_day"`
	ReviewSlots      *int      `json:"max_review_slots"`
	Concurrency      *int      `json:"max_concurrency"`
	Tokens           *int      `json:"token_budget"`
	Timeout          *int      `json:"timeout_seconds_budget"`
	Share            *float64  `json:"capacity_share"`
	Dates            []string  `json:"unavailable_dates"`
	Revision         int       `json:"revision"`
	CreatedAt        time.Time `json:"-"`
	UpdatedAt        time.Time `json:"-"`
	ExpectedRevision *int      `json:"-"`
}

const capacityColumns = `id::text,project_id::text,sprint_id::text,user_id::text,capacity_kind,available_hours_per_day,max_review_slots,max_concurrency,token_budget,timeout_seconds_budget,capacity_share,unavailable_dates,revision,created_at,updated_at`

func scanCapacity(row pgx.Row) (ExecutorCapacity, error) {
	var c ExecutorCapacity
	var raw []byte
	err := row.Scan(&c.ID, &c.ProjectID, &c.SprintID, &c.UserID, &c.Kind, &c.Hours, &c.ReviewSlots, &c.Concurrency, &c.Tokens, &c.Timeout, &c.Share, &raw, &c.Revision, &c.CreatedAt, &c.UpdatedAt)
	if err == nil {
		err = json.Unmarshal(raw, &c.Dates)
	}
	return c, err
}

// ExecutorCapacities returns project-level and matching sprint capacity records.
func (s *Store) ExecutorCapacities(ctx context.Context, project string, sprint *string) ([]ExecutorCapacity, error) {
	rows, err := s.pool.Query(ctx, `SELECT `+capacityColumns+` FROM executor_capacities WHERE project_id=$1::uuid AND (sprint_id IS NULL OR ($2::uuid IS NOT NULL AND sprint_id=$2::uuid))`, project, sprint)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []ExecutorCapacity{}
	for rows.Next() {
		record, err := scanCapacity(rows)
		if err != nil {
			return nil, err
		}
		result = append(result, record)
	}
	return result, rows.Err()
}

// UpsertExecutorCapacity locks the project before the existing capacity row, checks membership and capacity scope, and applies the expected revision before writing.
func (s *Store) UpsertExecutorCapacity(ctx context.Context, project string, in ExecutorCapacity) (ExecutorCapacity, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return ExecutorCapacity{}, err
	}
	defer tx.Rollback(ctx)
	var kind string
	var active bool
	err = tx.QueryRow(ctx, `SELECT coalesce(user_kind,'human'),is_active FROM users WHERE id=$1::uuid`, in.UserID).Scan(&kind, &active)
	if errors.Is(err, pgx.ErrNoRows) || err == nil && !active {
		return ExecutorCapacity{}, RuleError{Status: 422, Detail: "用户不存在或已停用"}
	}
	if err != nil {
		return ExecutorCapacity{}, err
	}
	var owner string
	if err := tx.QueryRow(ctx, `SELECT owner_id::text FROM projects WHERE id=$1::uuid FOR UPDATE`, project).Scan(&owner); err != nil {
		return ExecutorCapacity{}, err
	}
	if owner != in.UserID {
		var member bool
		if err := tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM project_members WHERE project_id=$1::uuid AND user_id=$2::uuid)`, project, in.UserID).Scan(&member); err != nil {
			return ExecutorCapacity{}, err
		}
		if !member {
			return ExecutorCapacity{}, RuleError{Status: 422, Detail: "该用户不是该项目的成员"}
		}
	}
	if err := executorCapacityValidateKind(&in, kind); err != nil {
		return ExecutorCapacity{}, err
	}
	if in.SprintID != nil {
		if in.Share != nil || len(in.Dates) > 0 {
			return ExecutorCapacity{}, RuleError{Status: 422, Detail: "容量份额和不可用日期必须配置在项目级容量"}
		}
		var exists bool
		if err := tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM sprints WHERE id=$1::uuid AND project_id=$2::uuid)`, in.SprintID, project).Scan(&exists); err != nil {
			return ExecutorCapacity{}, err
		}
		if !exists {
			return ExecutorCapacity{}, RuleError{Status: 422, Detail: "迭代不存在或不属于该项目"}
		}
	}
	existing, err := scanCapacity(tx.QueryRow(ctx, `SELECT `+capacityColumns+` FROM executor_capacities WHERE project_id=$1::uuid AND user_id=$2::uuid AND sprint_id IS NOT DISTINCT FROM $3::uuid FOR UPDATE`, project, in.UserID, in.SprintID))
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		return ExecutorCapacity{}, err
	}
	found := err == nil
	if in.ExpectedRevision != nil {
		if !found {
			return ExecutorCapacity{}, RuleError{Status: 409, Detail: "容量配置已被删除，请刷新后重试"}
		}
		if existing.Revision != *in.ExpectedRevision {
			return ExecutorCapacity{}, RuleError{Status: 409, Detail: "容量配置已被其他人修改，请刷新后重试"}
		}
	}
	dates, err := json.Marshal(in.Dates)
	if err != nil {
		return ExecutorCapacity{}, err
	}
	args := []any{project, in.SprintID, in.UserID, in.Kind, in.Hours, in.ReviewSlots, in.Concurrency, in.Tokens, in.Timeout, in.Share, dates}
	query := `INSERT INTO executor_capacities(id,project_id,sprint_id,user_id,capacity_kind,available_hours_per_day,max_review_slots,max_concurrency,token_budget,timeout_seconds_budget,capacity_share,unavailable_dates,revision) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3::uuid,$4,$5,$6,$7,$8,$9,$10,$11,1) RETURNING ` + capacityColumns
	if found {
		args = append(args, existing.ID)
		query = `UPDATE executor_capacities SET project_id=$1::uuid,sprint_id=$2::uuid,user_id=$3::uuid,capacity_kind=$4,available_hours_per_day=$5,max_review_slots=$6,max_concurrency=$7,token_budget=$8,timeout_seconds_budget=$9,capacity_share=$10,unavailable_dates=$11,revision=revision+1,updated_at=now() WHERE id=$12::uuid RETURNING ` + capacityColumns
	}
	result, err := scanCapacity(tx.QueryRow(ctx, query, args...))
	if err != nil {
		return result, err
	}
	return result, tx.Commit(ctx)
}

func executorCapacityValidateKind(in *ExecutorCapacity, kind string) error {
	in.Kind = "human"
	if kind == "agent" {
		in.Kind = "agent"
		if in.Hours != nil {
			return RuleError{Status: 422, Detail: "Agent 成员不能配置人类工时"}
		}
		if in.Share != nil || len(in.Dates) > 0 {
			return RuleError{Status: 422, Detail: "Agent 成员不能配置人类容量份额或不可用日期"}
		}
	} else {
		if in.Tokens != nil {
			return RuleError{Status: 422, Detail: "人类成员不能配置 Agent Token 预算"}
		}
		if in.Concurrency != nil {
			return RuleError{Status: 422, Detail: "人类成员不能配置 Agent 并发数"}
		}
	}
	return nil
}
