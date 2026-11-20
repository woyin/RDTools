package store

import (
	"context"
	"encoding/json"
	"errors"
	"strconv"
	"strings"

	"github.com/jackc/pgx/v5"
)

const pmTemplateJSON = `to_jsonb(t)||jsonb_build_object('dimensions',COALESCE((SELECT jsonb_agg(to_jsonb(d) ORDER BY sort_order) FROM assessment_dimensions d WHERE d.template_id=t.id),'[]'))`
const pmScoreJSON = `to_jsonb(s)||jsonb_build_object('dimension_name',d.name,'dimension_category',d.category,'weight',d.weight)`
const pmRecordJSON = `to_jsonb(r)||jsonb_build_object('project_name',p.name,'pm_user_name',COALESCE(NULLIF(u.full_name,''),u.username),'template_name',t.name,'dimension_scores',COALESCE((SELECT jsonb_agg(` + pmScoreJSON + ` ORDER BY d.sort_order) FROM dimension_scores s JOIN assessment_dimensions d ON d.id=s.dimension_id WHERE s.record_id=r.id),'[]'))`
const pmRecordFrom = ` FROM assessment_records r JOIN projects p ON p.id=r.project_id JOIN users u ON u.id=r.pm_user_id JOIN assessment_templates t ON t.id=r.template_id`

func pmMissing(detail string) error { return ProjectCRUDDetailError{Status: 404, Detail: detail} }

func pmRow(row pgx.Row, detail string) (json.RawMessage, error) {
	var result json.RawMessage
	err := row.Scan(&result)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, pmMissing(detail)
	}
	return result, err
}

func pmRows(rows pgx.Rows, err error) ([]json.RawMessage, error) {
	if err != nil {
		return nil, err
	}
	return pgx.CollectRows(rows, pgx.RowTo[json.RawMessage])
}

func (s *Store) PMTemplates(ctx context.Context, active bool, skip, limit int) ([]json.RawMessage, error) {
	return pmRows(s.pool.Query(ctx, `SELECT `+pmTemplateJSON+` FROM assessment_templates t WHERE NOT $1 OR is_active ORDER BY created_at DESC OFFSET $2 LIMIT $3`, active, skip, limit))
}

func (s *Store) PMTemplate(ctx context.Context, id string) (json.RawMessage, error) {
	return pmTemplate(ctx, s.pool, id)
}
func pmTemplate(ctx context.Context, q Querier, id string) (json.RawMessage, error) {
	return pmRow(q.QueryRow(ctx, `SELECT `+pmTemplateJSON+` FROM assessment_templates t WHERE id=$1`, id), "考核模板不存在")
}

func (s *Store) CreatePMTemplate(ctx context.Context, fields map[string]any, dimensions []map[string]any, standard bool) (json.RawMessage, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	var id string
	if standard {
		if _, err := tx.Exec(ctx, `LOCK TABLE assessment_templates IN SHARE ROW EXCLUSIVE MODE`); err != nil {
			return nil, err
		}
		err = tx.QueryRow(ctx, `SELECT id FROM assessment_templates WHERE name=$1`, fields["name"]).Scan(&id)
		if err == nil {
			return pmTemplate(ctx, tx, id)
		}
		if !errors.Is(err, pgx.ErrNoRows) {
			return nil, err
		}
	}
	err = tx.QueryRow(ctx, `INSERT INTO assessment_templates(id,name,description,period_type,is_active) VALUES(gen_random_uuid(),$1,$2,COALESCE($3,'monthly'),true) RETURNING id`, fields["name"], fields["description"], fields["period_type"]).Scan(&id)
	if err != nil {
		return nil, err
	}
	for _, dimension := range dimensions {
		if _, err := pmInsertDimension(ctx, tx, id, dimension); err != nil {
			return nil, err
		}
	}
	result, err := pmTemplate(ctx, tx, id)
	if err != nil {
		return nil, err
	}
	return result, tx.Commit(ctx)
}

func pmInsertDimension(ctx context.Context, q Querier, template string, in map[string]any) (json.RawMessage, error) {
	return pmRow(q.QueryRow(ctx, `INSERT INTO assessment_dimensions AS d (id,template_id,name,category,weight,description,auto_score_rule,sort_order)
 VALUES(gen_random_uuid(),$1,$2,COALESCE($3,'delivery'),COALESCE($4,1),$5,$6,COALESCE($7,0)) RETURNING to_jsonb(d)`, template, in["name"], in["category"], in["weight"], in["description"], in["auto_score_rule"], in["sort_order"]), "维度不存在")
}

func (s *Store) AddPMDimension(ctx context.Context, template string, fields map[string]any) (json.RawMessage, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	var id string
	err = tx.QueryRow(ctx, `SELECT id FROM assessment_templates WHERE id=$1 FOR KEY SHARE`, template).Scan(&id)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, pmMissing("考核模板不存在")
	}
	if err != nil {
		return nil, err
	}
	result, err := pmInsertDimension(ctx, tx, template, fields)
	if err != nil {
		return nil, err
	}
	return result, tx.Commit(ctx)
}

func (s *Store) UpdatePMResource(ctx context.Context, kind, id, template string, fields map[string]any) (json.RawMessage, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	table, detail, where, allowed := pmResource(kind)
	args := []any{id}
	if kind == "dimension" {
		args = append(args, template)
	}
	if len(fields) != 0 {
		set := []string{"updated_at=now()"}
		for _, key := range allowed {
			if value, ok := fields[key]; ok {
				args = append(args, value)
				set = append(set, key+"=$"+strconv.Itoa(len(args)))
			}
		}
		if _, err := tx.Exec(ctx, `UPDATE `+table+` SET `+strings.Join(set, ",")+` WHERE `+where, args...); err != nil {
			return nil, err
		}
	}
	var result json.RawMessage
	switch kind {
	case "template":
		result, err = pmTemplate(ctx, tx, id)
	case "dimension":
		result, err = pmRow(tx.QueryRow(ctx, `SELECT to_jsonb(d) FROM assessment_dimensions d WHERE `+where, id, template), detail)
	case "record":
		result, err = pmRecord(ctx, tx, id)
	}
	if err != nil {
		return nil, err
	}
	return result, tx.Commit(ctx)
}

func pmResource(kind string) (table, detail, where string, fields []string) {
	switch kind {
	case "template":
		return "assessment_templates", "考核模板不存在", "id=$1", []string{"name", "description", "period_type", "is_active"}
	case "dimension":
		return "assessment_dimensions", "维度不存在", "id=$1 AND template_id=$2", []string{"name", "description", "category", "weight", "auto_score_rule", "sort_order"}
	default:
		return "assessment_records", "考核记录不存在", "id=$1", []string{"status", "comment", "period_start", "period_end"}
	}
}

func (s *Store) DeletePMResource(ctx context.Context, kind, id, template string) error {
	table, detail, where, _ := pmResource(kind)
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	args := []any{id}
	if kind == "dimension" {
		args = append(args, template)
	}
	var found string
	err = tx.QueryRow(ctx, `SELECT id FROM `+table+` WHERE `+where+` FOR UPDATE`, args...).Scan(&found)
	if errors.Is(err, pgx.ErrNoRows) {
		return pmMissing(detail)
	}
	if err != nil {
		return err
	}
	var children []string
	switch kind {
	case "template":
		children = []string{`DELETE FROM dimension_scores WHERE record_id IN(SELECT id FROM assessment_records WHERE template_id=$1) OR dimension_id IN(SELECT id FROM assessment_dimensions WHERE template_id=$1)`, `DELETE FROM assessment_records WHERE template_id=$1`, `DELETE FROM assessment_dimensions WHERE template_id=$1`}
	case "dimension":
		children = []string{`DELETE FROM dimension_scores WHERE dimension_id=$1`}
	case "record":
		children = []string{`DELETE FROM dimension_scores WHERE record_id=$1`}
	}
	for _, q := range children {
		if _, err := tx.Exec(ctx, q, id); err != nil {
			return err
		}
	}
	if _, err := tx.Exec(ctx, `DELETE FROM `+table+` WHERE `+where, args...); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

func (s *Store) PMRecords(ctx context.Context, project, user, status *string, skip, limit int) ([]json.RawMessage, error) {
	return pmRows(s.pool.Query(ctx, `SELECT `+pmRecordJSON+pmRecordFrom+` WHERE ($1::uuid IS NULL OR r.project_id=$1) AND ($2::uuid IS NULL OR r.pm_user_id=$2) AND ($3::text IS NULL OR r.status=$3) ORDER BY r.created_at DESC OFFSET $4 LIMIT $5`, project, user, status, skip, limit))
}

func pmRecord(ctx context.Context, q Querier, id string) (json.RawMessage, error) {
	return pmRow(q.QueryRow(ctx, `SELECT `+pmRecordJSON+pmRecordFrom+` WHERE r.id=$1`, id), "考核记录不存在")
}
func (s *Store) PMRecord(ctx context.Context, id string) (json.RawMessage, error) {
	return pmRecord(ctx, s.pool, id)
}
func (s *Store) PMRecordProject(ctx context.Context, id string) (string, error) {
	var project string
	err := s.pool.QueryRow(ctx, `SELECT project_id FROM assessment_records WHERE id=$1`, id).Scan(&project)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", pmMissing("考核记录不存在")
	}
	return project, err
}

func (s *Store) CreatePMRecord(ctx context.Context, in map[string]any) (json.RawMessage, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	var template, id string
	err = tx.QueryRow(ctx, `SELECT id FROM assessment_templates WHERE id=$1 FOR KEY SHARE`, in["template_id"]).Scan(&template)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, ProjectCRUDDetailError{Status: 400, Detail: "考核模板不存在"}
	}
	if err != nil {
		return nil, err
	}
	err = tx.QueryRow(ctx, `INSERT INTO assessment_records(id,template_id,project_id,pm_user_id,period_start,period_end,status,max_score) VALUES(gen_random_uuid(),$1,$2,$3,$4,$5,'draft',100) RETURNING id`, template, in["project_id"], in["pm_user_id"], in["period_start"], in["period_end"]).Scan(&id)
	if err != nil {
		return nil, err
	}
	if _, err := tx.Exec(ctx, `INSERT INTO dimension_scores(id,record_id,dimension_id,score,max_score) SELECT gen_random_uuid(),$1,id,0,100 FROM assessment_dimensions WHERE template_id=$2`, id, template); err != nil {
		return nil, err
	}
	result, err := pmRecord(ctx, tx, id)
	if err != nil {
		return nil, err
	}
	return result, tx.Commit(ctx)
}

func (s *Store) SetPMManualScore(ctx context.Context, record, dimension string, score float64, comment any) (json.RawMessage, error) {
	return pmRow(s.pool.QueryRow(ctx, `WITH updated AS (UPDATE dimension_scores SET manual_score=$3,score=$3,comment=$4,updated_at=now() WHERE record_id=$1 AND dimension_id=$2 RETURNING *) SELECT `+pmScoreJSON+` FROM updated s JOIN assessment_dimensions d ON d.id=s.dimension_id`, record, dimension, score, comment), "维度评分记录不存在")
}
