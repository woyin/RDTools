package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// CustomField describes a project-specific field definition and its value constraints.
type CustomField struct {
	ID, ProjectID, Name, FieldKey, FieldType string
	Options                                  *string
	Required                                 bool
	DefaultValue, Description                *string
	SortOrder                                int
	CreatedAt, UpdatedAt                     time.Time
}

const customFieldColumns = `id::text,project_id::text,name,field_key,field_type,options,required,default_value,description,sort_order,created_at,updated_at`

func scanCustomField(row pgx.Row) (CustomField, error) {
	var f CustomField
	err := row.Scan(&f.ID, &f.ProjectID, &f.Name, &f.FieldKey, &f.FieldType, &f.Options, &f.Required, &f.DefaultValue, &f.Description, &f.SortOrder, &f.CreatedAt, &f.UpdatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		err = RuleError{Status: 404, Detail: "自定义字段不存在"}
	}
	return f, err
}

// ListCustomFields returns definitions for a project the caller can view.
func (s *Store) ListCustomFields(ctx context.Context, p authz.Principal, project string) ([]CustomField, error) {
	if err := authz.EnsureProjectPermission(ctx, s, p, &project, authz.ResourceProjects, authz.ActionView); err != nil {
		return nil, err
	}
	rows, err := s.pool.Query(ctx, `SELECT `+customFieldColumns+` FROM custom_fields WHERE project_id=$1::uuid ORDER BY sort_order,created_at`, project)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []CustomField{}
	for rows.Next() {
		f, err := scanCustomField(rows)
		if err != nil {
			return nil, err
		}
		result = append(result, f)
	}
	return result, rows.Err()
}

// CreateCustomField requires project administration permission and records a new field definition.
func (s *Store) CreateCustomField(ctx context.Context, p authz.Principal, in CustomField) (CustomField, error) {
	if err := authz.EnsureProjectPermission(ctx, s, p, &in.ProjectID, authz.ResourceProjects, authz.ActionAdminister); err != nil {
		return CustomField{}, err
	}
	f, err := scanCustomField(s.pool.QueryRow(ctx, `INSERT INTO custom_fields(id,project_id,name,field_key,field_type,options,required,default_value,description,sort_order,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2,$3,$4,$5,$6,$7,$8,$9,now(),now()) RETURNING `+customFieldColumns, in.ProjectID, in.Name, in.FieldKey, in.FieldType, in.Options, in.Required, in.DefaultValue, in.Description, in.SortOrder))
	var pgErr *pgconn.PgError
	if errors.As(err, &pgErr) && pgErr.Code == "23505" && pgErr.ConstraintName == "uq_custom_field_project_key" {
		err = RuleError{Status: 409, Detail: "字段标识已存在"}
	}
	return f, err
}

// changes contains only fields explicitly provided by CustomFieldUpdate.
func (s *Store) MutateCustomField(ctx context.Context, p authz.Principal, id string, changes map[string]any, remove bool) (CustomField, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return CustomField{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	f, err := scanCustomField(tx.QueryRow(ctx, `SELECT `+customFieldColumns+` FROM custom_fields WHERE id=$1::uuid FOR UPDATE`, id))
	if err != nil {
		return f, err
	}
	if err = authz.EnsureProjectPermission(ctx, tx, p, &f.ProjectID, authz.ResourceProjects, authz.ActionAdminister); err != nil {
		return f, err
	}
	if remove {
		_, err = tx.Exec(ctx, `DELETE FROM custom_fields WHERE id=$1::uuid`, id)
	} else {
		sets := []string{}
		args := []any{id}
		for _, name := range []string{"name", "field_type", "options", "required", "default_value", "description", "sort_order"} {
			if value, ok := changes[name]; ok {
				args = append(args, value)
				sets = append(sets, fmt.Sprintf("%s=$%d", name, len(args)))
			}
		}
		if len(sets) > 0 {
			sets = append(sets, "updated_at=now()")
			f, err = scanCustomField(tx.QueryRow(ctx, `UPDATE custom_fields SET `+strings.Join(sets, ",")+` WHERE id=$1::uuid RETURNING `+customFieldColumns, args...))
		}
	}
	if err != nil {
		return f, err
	}
	return f, tx.Commit(ctx)
}

// CustomFieldValue represents the stored value of one field on a work item.
type CustomFieldValue struct {
	ID, WorkItemID, FieldID string
	ValueText               *string
	ValueNumber             *float64
	ValueDate               *time.Time
	ValueJSON               *string
	CreatedAt, UpdatedAt    time.Time
}

// CustomFieldValueInput carries the requested value for a field on a work item.
type CustomFieldValueInput struct {
	FieldID     string
	ValueText   *string
	ValueNumber *float64
	ValueDate   *time.Time
	ValueJSON   map[string]any
}

const customFieldValueColumns = `id::text,work_item_id::text,field_id::text,value_text,value_number,value_date,value_json,created_at,updated_at`

func scanCustomFieldValue(row pgx.Row) (CustomFieldValue, error) {
	var v CustomFieldValue
	err := row.Scan(&v.ID, &v.WorkItemID, &v.FieldID, &v.ValueText, &v.ValueNumber, &v.ValueDate, &v.ValueJSON, &v.CreatedAt, &v.UpdatedAt)
	return v, err
}
func customFieldItem(ctx context.Context, q Querier, p authz.Principal, id, action string, lock bool) (WorkItem, error) {
	var item WorkItem
	sql := `SELECT project_id::text,reporter_id::text FROM work_items WHERE id=$1::uuid`
	if lock {
		sql += ` FOR UPDATE`
	}
	err := q.QueryRow(ctx, sql, id).Scan(&item.ProjectID, &item.ReporterID)
	if errors.Is(err, pgx.ErrNoRows) {
		return item, ErrNotFound
	}
	if err != nil {
		return item, err
	}
	return item, EnsureWorkItemAccess(ctx, q, p.UserID, p.IsAdmin, item, action)
}

// Value endpoints explicitly enforce item access. The Python router omits
// these guards; this is an intentional permission correction for this port.
func (s *Store) GetCustomFieldValues(ctx context.Context, p authz.Principal, item string) ([]CustomFieldValue, error) {
	if _, err := customFieldItem(ctx, s, p, item, authz.ActionView, false); err != nil {
		return nil, err
	}
	rows, err := s.pool.Query(ctx, `SELECT `+customFieldValueColumns+` FROM custom_field_values WHERE work_item_id=$1::uuid`, item)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []CustomFieldValue{}
	for rows.Next() {
		v, err := scanCustomFieldValue(rows)
		if err != nil {
			return nil, err
		}
		result = append(result, v)
	}
	return result, rows.Err()
}

// SetCustomFieldValues locks the work item and checks edit access before taking share locks on field definitions in ID order. The batch rejects foreign-project fields before writing any values.
func (s *Store) SetCustomFieldValues(ctx context.Context, p authz.Principal, id string, values []CustomFieldValueInput) ([]CustomFieldValue, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	item, err := customFieldItem(ctx, tx, p, id, authz.ActionEdit, true)
	if err != nil {
		return nil, err
	}
	ids := make([]string, 0, len(values))
	for _, v := range values {
		ids = append(ids, v.FieldID)
	}
	if err := customFieldValidateValueBatch(ctx, tx, item, ids, values); err != nil {
		return nil, err
	}
	rows, err := tx.Query(ctx, `SELECT `+customFieldValueColumns+` FROM custom_field_values WHERE work_item_id=$1::uuid AND field_id=ANY($2::uuid[])`, id, ids)
	if err != nil {
		return nil, err
	}
	existing := map[string]string{}
	for rows.Next() {
		v, e := scanCustomFieldValue(rows)
		if e != nil {
			rows.Close()
			return nil, e
		}
		existing[v.FieldID] = v.ID
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return nil, err
	}
	results := make([]string, 0, len(values))
	for _, v := range values {
		var jsonText *string
		if v.ValueJSON != nil {
			encoded, e := json.Marshal(v.ValueJSON)
			if e != nil {
				return nil, e
			}
			text := string(encoded)
			jsonText = &text
		}
		valueID, found := existing[v.FieldID]
		if found {
			if v.ValueText != nil || v.ValueNumber != nil || v.ValueDate != nil || jsonText != nil {
				_, err = tx.Exec(ctx, `UPDATE custom_field_values SET value_text=COALESCE($2::varchar,value_text),value_number=COALESCE($3::double precision,value_number),value_date=COALESCE($4::date,value_date),value_json=COALESCE($5::text,value_json),updated_at=now() WHERE id=$1::uuid`, valueID, v.ValueText, v.ValueNumber, v.ValueDate, jsonText)
			}
		} else {
			// The source distinguishes an empty JSON object on insert from update.
			if len(v.ValueJSON) == 0 {
				jsonText = nil
			}
			err = tx.QueryRow(ctx, `INSERT INTO custom_field_values(id,work_item_id,field_id,value_text,value_number,value_date,value_json,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3,$4,$5::date,$6,now(),now()) RETURNING id::text`, id, v.FieldID, v.ValueText, v.ValueNumber, v.ValueDate, jsonText).Scan(&valueID)
		}
		if err != nil {
			return nil, err
		}
		results = append(results, valueID)
	}
	// Refresh after the whole batch: repeated existing field IDs return the
	// same final row, as the ORM response does. Repeated new IDs fail atomically.
	rows, err = tx.Query(ctx, `SELECT `+customFieldValueColumns+` FROM custom_field_values WHERE id=ANY($1::uuid[])`, results)
	if err != nil {
		return nil, err
	}
	refreshed := map[string]CustomFieldValue{}
	for rows.Next() {
		v, e := scanCustomFieldValue(rows)
		if e != nil {
			rows.Close()
			return nil, e
		}
		refreshed[v.ID] = v
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return nil, err
	}
	out := make([]CustomFieldValue, 0, len(results))
	for _, valueID := range results {
		out = append(out, refreshed[valueID])
	}
	return out, tx.Commit(ctx)
}

func customFieldValidateValueBatch(ctx context.Context, tx pgx.Tx, item WorkItem, ids []string, values []CustomFieldValueInput) error {
	// Load definitions and existing rows in batches, rather than querying once
	// for each value. Lock definitions so deletion cannot race a batch write.
	definitions, err := tx.Query(ctx, `SELECT id::text,project_id::text FROM custom_fields WHERE id=ANY($1::uuid[]) ORDER BY id FOR SHARE`, ids)
	if err != nil {
		return err
	}
	projects := map[string]string{}
	for definitions.Next() {
		var field, project string
		if err = definitions.Scan(&field, &project); err != nil {
			definitions.Close()
			return err
		}
		projects[field] = project
	}
	err = definitions.Err()
	definitions.Close()
	if err != nil {
		return err
	}
	for _, v := range values {
		project, exists := projects[v.FieldID]
		if !exists {
			return RuleError{Status: 404, Detail: "自定义字段不存在"}
		}
		if item.ProjectID == nil || *item.ProjectID != project {
			return RuleError{Status: 422, Detail: "自定义字段与事项不属于同一项目"}
		}
		// Python permits non-finite float input but its JSON response fails and
		// rolls back. Fail before writing rather than commit an unserializable row.
		if v.ValueNumber != nil && (math.IsNaN(*v.ValueNumber) || math.IsInf(*v.ValueNumber, 0)) {
			return RuleError{Status: 500, Detail: "数据库错误"}
		}
	}
	return nil
}
