package store

import (
	"context"
	"encoding/json"
	"fmt"
	"github.com/jackc/pgx/v5"
	"sort"
	"strings"
)

// TestingDocument stores database JSON without losing explicit null fields.
type TestingDocument map[string]any

func testingDocument(row pgx.Row, missing string) (TestingDocument, error) {
	var raw []byte
	if err := row.Scan(&raw); err != nil {
		if err == pgx.ErrNoRows {
			return nil, ruleError(404, missing)
		}
		return nil, err
	}
	var out TestingDocument
	err := json.Unmarshal(raw, &out)
	return out, err
}
func (s *Store) testingGet(ctx context.Context, table, id, missing string) (TestingDocument, error) {
	return testingDocument(s.pool.QueryRow(ctx, `SELECT to_jsonb(t) FROM `+table+` t WHERE id=$1::uuid`, id), missing)
}
func (s *Store) testingList(ctx context.Context, table string, filters map[string]any, skip, limit int) ([]TestingDocument, error) {
	keys := []string{}
	for key := range filters {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	where := []string{}
	args := []any{}
	for _, key := range keys {
		args = append(args, filters[key])
		where = append(where, fmt.Sprintf("%s=$%d::uuid", key, len(args)))
	}
	query := `SELECT to_jsonb(t) FROM ` + table + ` t`
	if len(where) > 0 {
		query += " WHERE " + strings.Join(where, " AND ")
	}
	args = append(args, skip, limit)
	query += fmt.Sprintf(" ORDER BY created_at DESC OFFSET $%d LIMIT $%d", len(args)-1, len(args))
	rows, err := s.pool.Query(ctx, query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []TestingDocument{}
	for rows.Next() {
		doc, e := testingDocument(rows, "")
		if e != nil {
			return nil, e
		}
		out = append(out, doc)
	}
	return out, rows.Err()
}
func (s *Store) testingWrite(ctx context.Context, table, id, missing string, data map[string]any) (TestingDocument, error) {
	return testingWriteOn(ctx, s.pool, table, id, missing, data)
}
func testingWriteOn(ctx context.Context, q Querier, table, id, missing string, data map[string]any) (TestingDocument, error) {
	keys := []string{}
	for key := range data {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	args := []any{}
	values := []string{}
	for _, key := range keys {
		args = append(args, data[key])
		value := fmt.Sprintf("$%d", len(args))
		if key == "covered_acceptance_item_ids" || key == "payload" || key == "original_payload" {
			if data[key] != nil {
				raw, err := json.Marshal(data[key])
				if err != nil {
					return nil, err
				}
				args[len(args)-1] = string(raw)
			}
			value += "::json"
		}
		if id != "" {
			value = key + "=" + value
		}
		values = append(values, value)
	}
	var query string
	if id == "" {
		query = `INSERT INTO ` + table + ` AS t (id,created_at,updated_at,` + strings.Join(keys, ",") + `) VALUES(gen_random_uuid(),now(),now(),` + strings.Join(values, ",") + `) RETURNING to_jsonb(t)`
	} else {
		if len(keys) == 0 {
			return testingDocument(q.QueryRow(ctx, `SELECT to_jsonb(t) FROM `+table+` t WHERE id=$1::uuid`, id), missing)
		}
		args = append(args, id)
		query = `UPDATE ` + table + ` AS t SET updated_at=now(),` + strings.Join(values, ",") + fmt.Sprintf(" WHERE id=$%d::uuid RETURNING to_jsonb(t)", len(args))
	}
	return testingDocument(q.QueryRow(ctx, query, args...), missing)
}

// ReleaseByID returns one release document.
func (s *Store) ReleaseByID(ctx context.Context, id string) (TestingDocument, error) {
	return s.testingGet(ctx, "releases", id, "发布不存在")
}

// ListReleases returns the releases of one project.
func (s *Store) ListReleases(ctx context.Context, project string, skip, limit int) ([]TestingDocument, error) {
	return s.testingList(ctx, "releases", map[string]any{"project_id": project}, skip, limit)
}

// SaveRelease updates one release with the given fields.
func (s *Store) SaveRelease(ctx context.Context, id string, data map[string]any) (TestingDocument, error) {
	return s.testingWrite(ctx, "releases", id, "发布不存在", data)
}

// DeleteRelease deletes one release and its items in one transaction.
func (s *Store) DeleteRelease(ctx context.Context, id string) error {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	if _, err = tx.Exec(ctx, `DELETE FROM release_items WHERE release_id=$1::uuid`, id); err != nil {
		return err
	}
	if _, err = tx.Exec(ctx, `DELETE FROM releases WHERE id=$1::uuid`, id); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

// ListReleaseItems returns all items of one release.
func (s *Store) ListReleaseItems(ctx context.Context, id string) ([]TestingDocument, error) {
	return s.testingList(ctx, "release_items", map[string]any{"release_id": id}, 0, 2147483647)
}

// ReleaseItemByID returns one release item. An item of another release
// returns a 404 rule error.
func (s *Store) ReleaseItemByID(ctx context.Context, release, id string) (TestingDocument, error) {
	item, err := s.testingGet(ctx, "release_items", id, "发布项不存在")
	if err == nil && item["release_id"] != release {
		return nil, ruleError(404, "发布项不存在")
	}
	return item, err
}

// SaveReleaseItem updates one release item. A missing title is filled from
// the linked work item.
func (s *Store) SaveReleaseItem(ctx context.Context, id string, data map[string]any) (TestingDocument, error) {
	if workID, ok := data["work_item_id"].(string); ok {
		item, err := s.WorkItemByID(ctx, workID)
		if err != nil {
			return nil, err
		}
		if data["title"] == "" {
			data["title"] = item.Title
		}
	}
	return s.testingWrite(ctx, "release_items", id, "发布项不存在", data)
}

// DeleteReleaseItem deletes one item of a release. A missing item returns a
// 404 rule error.
func (s *Store) DeleteReleaseItem(ctx context.Context, release, id string) error {
	tag, err := s.pool.Exec(ctx, `DELETE FROM release_items WHERE release_id=$1::uuid AND id=$2::uuid`, release, id)
	if err == nil && tag.RowsAffected() == 0 {
		return ruleError(404, "发布项不存在")
	}
	return err
}
