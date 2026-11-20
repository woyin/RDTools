package migrate

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"github.com/jackc/pgx/v5"
	"sort"
	"strings"
)

type record map[string]any

func records(ctx context.Context, tx pgx.Tx, query string, args ...any) ([]record, error) {
	rows, e := tx.Query(ctx, "SELECT row_to_json(history_row) FROM ("+query+") history_row", args...)
	if e != nil {
		return nil, e
	}
	defer rows.Close()
	out := []record{}
	for rows.Next() {
		var raw []byte
		if e = rows.Scan(&raw); e != nil {
			return nil, e
		}
		var r record
		d := json.NewDecoder(bytes.NewReader(raw))
		d.UseNumber()
		if e = d.Decode(&r); e != nil {
			return nil, e
		}
		out = append(out, r)
	}
	return out, rows.Err()
}
func str(v any) string {
	if v == nil {
		return ""
	}
	return fmt.Sprint(v)
}
func truth(v any) bool { return v != nil && v != "" && v != false }
func insertRecord(ctx context.Context, tx pgx.Tx, table string, r record) error {
	return writeRecord(ctx, tx, table, r, false)
}
func updateRecord(ctx context.Context, tx pgx.Tx, table string, r record) error {
	return writeRecord(ctx, tx, table, r, true)
}

// PostgreSQL's own historical composite type decodes UUID/date/JSON values.
func writeRecord(ctx context.Context, tx pgx.Tx, table string, r record, update bool) error {
	keys := []string{}
	for k := range r {
		if !update || k != "id" {
			keys = append(keys, k)
		}
	}
	sort.Strings(keys)
	columns := []string{}
	values := []string{}
	for _, k := range keys {
		q := pgx.Identifier{k}.Sanitize()
		columns = append(columns, q)
		values = append(values, "h."+q)
	}
	raw, e := json.Marshal(r)
	if e != nil {
		return e
	}
	t := pgx.Identifier{table}.Sanitize()
	source := "json_populate_record(NULL::" + t + ",$1::json) h"
	sql := "INSERT INTO " + t + " (" + strings.Join(columns, ",") + ") SELECT " + strings.Join(values, ",") + " FROM " + source
	if update {
		sql = "UPDATE " + t + " SET (" + strings.Join(columns, ",") + ")=(SELECT " + strings.Join(values, ",") + " FROM " + source + ") WHERE id=(SELECT id FROM " + source + ")"
	}
	_, e = tx.Exec(ctx, sql, string(raw))
	return e
}
func historicalDDL(ctx context.Context, tx pgx.Tx, id string, up bool) error {
	dir := "down"
	if up {
		dir = "up"
	}
	b, e := historicalSQL.ReadFile("sql/" + id + "." + dir + ".sql")
	if e != nil {
		return e
	}
	return execSQL(ctx, tx, string(b))
}
func rankIncrement(rank string) (string, error) {
	const alphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
	if rank == "" {
		return "0", nil
	}
	for _, r := range rank {
		if !strings.ContainsRune(alphabet, r) {
			return "", fmt.Errorf("rank must only contain base62 ASCII characters")
		}
	}
	s := strings.TrimRight(rank, "z")
	if s == "" {
		return rank + "0", nil
	}
	i := strings.IndexByte(alphabet, s[len(s)-1])
	return s[:len(s)-1] + string(alphabet[i+1]), nil
}

type allocation struct {
	number           int
	rank, key, owner string
}

func allocations(ctx context.Context, tx pgx.Tx) (map[string]*allocation, error) {
	rows, e := records(ctx, tx, "SELECT p.id,p.key,p.owner_id,p.next_work_item_number,(SELECT max(rank) FROM work_items w WHERE w.project_id=p.id) AS rank FROM projects p")
	if e != nil {
		return nil, e
	}
	out := map[string]*allocation{}
	for _, r := range rows {
		var n int
		fmt.Sscan(str(r["next_work_item_number"]), &n)
		out[str(r["id"])] = &allocation{n, str(r["rank"]), str(r["key"]), str(r["owner_id"])}
	}
	return out, nil
}
func allocate(a map[string]*allocation, project string) (int, string, error) {
	v := a[project]
	if v == nil {
		return 0, "", fmt.Errorf("missing project %s", project)
	}
	rank, e := rankIncrement(v.rank)
	if e != nil {
		return 0, "", e
	}
	n := v.number
	v.number++
	v.rank = rank
	return n, rank, nil
}
func persistAllocations(ctx context.Context, tx pgx.Tx, a map[string]*allocation) error {
	for id, v := range a {
		if _, e := tx.Exec(ctx, "UPDATE projects SET next_work_item_number=$1 WHERE id=$2", v.number, id); e != nil {
			return e
		}
	}
	return nil
}
func legacyMappings(ctx context.Context, tx pgx.Tx, kind string) (map[string]string, error) {
	rows, e := records(ctx, tx, "SELECT legacy_id,work_item_id FROM legacy_id_map WHERE entity_type=$1", kind)
	if e != nil {
		return nil, e
	}
	m := map[string]string{}
	for _, r := range rows {
		m[str(r["legacy_id"])] = str(r["work_item_id"])
	}
	return m, nil
}
func addMapping(ctx context.Context, tx pgx.Tx, kind, id, target string) error {
	return insertRecord(ctx, tx, "legacy_id_map", record{"id": uuid4(), "entity_type": kind, "legacy_id": id, "work_item_id": target})
}
func nullable(s string) any {
	if s == "" {
		return nil
	}
	return s
}
func section(existing any, title string, content any) string {
	prefix := str(existing)
	if prefix != "" {
		prefix += "\n\n"
	}
	return prefix + "## " + title + "\n\n" + str(content)
}
func addRelated(ctx context.Context, tx pgx.Tx, source, target string, ts any) error {
	if source == target {
		return nil
	}
	_, e := tx.Exec(ctx, `INSERT INTO work_item_links(id,source_id,target_id,link_type,created_at,updated_at) SELECT $1,$2,$3,'relates_to',$4::text::timestamp,$4::text::timestamp WHERE NOT EXISTS(SELECT 1 FROM work_item_links WHERE source_id=$2 AND target_id=$3 AND link_type='relates_to')`, uuid4(), source, target, str(ts))
	return e
}
