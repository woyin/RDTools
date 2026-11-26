package store

import (
	"context"
	"github.com/jackc/pgx/v5"
)

// CSVWorkItem holds the work item fields used by CSV import and export.
type CSVWorkItem struct {
	Title, Kind, Status, Priority         string
	Description, AcceptanceCriteria, Tags *string
	StartDate, DueDate                    *string
	OriginalEstimate, RemainingEstimate   *float64
}

// ImportCSVWorkItems creates work items from the supplied CSV rows.
func (s *Store) ImportCSVWorkItems(ctx context.Context, project, reporter string, items []CSVWorkItem) error {
	if len(items) == 0 {
		return nil
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	var number int
	err = tx.QueryRow(ctx, `UPDATE projects SET next_work_item_number=next_work_item_number+$2 WHERE id=$1 RETURNING next_work_item_number-$2`, project, len(items)).Scan(&number)
	if err != nil {
		return err
	}
	for i, item := range items {
		_, err = tx.Exec(ctx, `INSERT INTO work_items (id,project_id,reporter_id,number,title,type,status,priority,revision,description,
  acceptance_criteria,tags,start_date,due_date,original_estimate,remaining_estimate,completion_percentage,clarification_questions)
  VALUES (gen_random_uuid(),$1,$2,$3,$4,$5,$6,$7,1,$8,$9,$10,$11::text::date,$12::text::date,$13,$14,0,'[]')`,
			project, reporter, number+i, item.Title, item.Kind, item.Status, item.Priority, item.Description, item.AcceptanceCriteria, item.Tags, item.StartDate, item.DueDate, item.OriginalEstimate, item.RemainingEstimate)
		if err != nil {
			return err
		}
	}
	return tx.Commit(ctx)
}

// CSVCustomField describes a custom-field column in a project CSV.
type CSVCustomField struct{ ID, Name, Key string }

// CSVCustomFields lists project field definitions used by the CSV mapping.
func (s *Store) CSVCustomFields(ctx context.Context, project string) ([]CSVCustomField, error) {
	rows, err := s.pool.Query(ctx, `SELECT id,name,field_key FROM custom_fields WHERE project_id=$1 ORDER BY sort_order`, project)
	if err != nil {
		return nil, err
	}
	return pgx.CollectRows(rows, func(row pgx.CollectableRow) (CSVCustomField, error) {
		var f CSVCustomField
		err := row.Scan(&f.ID, &f.Name, &f.Key)
		return f, err
	})
}

// ExportCSVWorkItems reads project work item data for CSV output.
func (s *Store) ExportCSVWorkItems(ctx context.Context, project string, custom []CSVCustomField) ([][]string, error) {
	ids := make([]string, 0, len(custom))
	for _, field := range custom {
		ids = append(ids, field.ID)
	}
	rows, err := s.pool.Query(ctx, `SELECT ARRAY[w.id::text,title,type,status,priority,COALESCE(description,''),COALESCE(acceptance_criteria,''),
 COALESCE(start_date::text,''),COALESCE(due_date::text,''),COALESCE(NULLIF(original_estimate,0)::text,''),COALESCE(NULLIF(remaining_estimate,0)::text,''),
 COALESCE(completion_percentage::text,'None'),COALESCE(tags,''),created_at::text,updated_at::text] || ARRAY(
 SELECT COALESCE(NULLIF(v.value_text,''),NULLIF(v.value_number,0)::text,v.value_date::text,NULLIF(v.value_json,''),'')
 FROM unnest($2::text[]) WITH ORDINALITY AS field(id,seq)
 LEFT JOIN custom_field_values v ON v.field_id=field.id::uuid AND v.work_item_id=w.id ORDER BY seq)
 FROM work_items w WHERE project_id=$1 ORDER BY created_at`, project, ids)
	if err != nil {
		return nil, err
	}
	return pgx.CollectRows(rows, pgx.RowTo[[]string])
}
