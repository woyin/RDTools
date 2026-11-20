package migrate

import (
	"os"
	"sort"
	"strings"
	"testing"
)

// Opt-in parity against a separately prepared historical Alembic head schema.
// The reference is read-only. The Go candidate uses the normal private fixture.
func TestPostgresSchemaParity(t *testing.T) {
	reference := os.Getenv("RDTOOLS_MIGRATION_REFERENCE_SCHEMA")
	if reference == "" {
		t.Skip("set RDTOOLS_MIGRATION_REFERENCE_SCHEMA to a prepared reference head schema")
	}
	ctx, conn, schema := testDB(t)
	if _, err := Run(ctx, conn, schema, "up", "head"); err != nil {
		t.Fatal(err)
	}
	queries := []struct{ name, sql string }{
		{"relations", `SELECT c.relname,c.relkind::text FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=$1 AND c.relkind IN('r','p','v','m')`},
		{"columns", `SELECT c.relname||'.'||a.attname,jsonb_build_object('type',format_type(a.atttypid,a.atttypmod),'nullable',NOT a.attnotnull,'default',COALESCE(pg_get_expr(d.adbin,d.adrelid),''),'identity',a.attidentity,'generated',a.attgenerated)::text FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum WHERE n.nspname=$1 AND c.relkind IN('r','p') AND a.attnum>0 AND NOT a.attisdropped`},
		{"constraints", `SELECT c.relname||'.'||k.conname,pg_get_constraintdef(k.oid,true)||' validated='||k.convalidated::text FROM pg_constraint k JOIN pg_class c ON c.oid=k.conrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=$1`},
		{"indexes", `SELECT tablename||'.'||indexname,indexdef FROM pg_indexes WHERE schemaname=$1`},
		{"triggers", `SELECT c.relname||'.'||t.tgname,pg_get_triggerdef(t.oid,true) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=$1 AND NOT t.tgisinternal`},
		{"functions", `SELECT p.proname||'('||pg_get_function_identity_arguments(p.oid)||')',pg_get_functiondef(p.oid) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname=$1 AND p.prokind IN('f','p')`},
		{"sequences", `SELECT sequencename,jsonb_build_object('type',data_type,'start',start_value,'min',min_value,'max',max_value,'increment',increment_by,'cycle',cycle,'cache',cache_size)::text FROM pg_sequences WHERE schemaname=$1`},
		{"views", `SELECT table_name,view_definition FROM information_schema.views WHERE table_schema=$1`},
		{"enums", `SELECT t.typname,string_agg(e.enumlabel,',' ORDER BY e.enumsortorder) FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace JOIN pg_enum e ON e.enumtypid=t.oid WHERE n.nspname=$1 GROUP BY t.typname`},
	}
	normalize := func(value string) string {
		for _, s := range []string{schema, reference} {
			value = strings.ReplaceAll(value, `"`+s+`".`, "")
			value = strings.ReplaceAll(value, s+".", "")
		}
		return value
	}
	differences := 0
	for _, query := range queries {
		versions := []map[string]string{}
		for _, namespace := range []string{reference, schema} {
			rows, err := conn.Query(ctx, query.sql, namespace)
			if err != nil {
				t.Fatal(query.name, err)
			}
			values := map[string]string{}
			for rows.Next() {
				var name, value string
				if err := rows.Scan(&name, &value); err != nil {
					t.Fatal(err)
				}
				values[name] = normalize(value)
			}
			if err := rows.Err(); err != nil {
				t.Fatal(err)
			}
			rows.Close()
			versions = append(versions, values)
		}
		keys := map[string]bool{}
		for _, version := range versions {
			for key := range version {
				keys[key] = true
			}
		}
		ordered := []string{}
		for key := range keys {
			ordered = append(ordered, key)
		}
		sort.Strings(ordered)
		for _, key := range ordered {
			expected, exists := versions[0][key]
			actual, present := versions[1][key]
			if !exists || !present || expected != actual {
				differences++
				t.Logf("%s %s: reference(%v)=%s; go(%v)=%s", query.name, key, exists, expected, present, actual)
			}
		}
		t.Logf("%s reference=%d go=%d", query.name, len(versions[0]), len(versions[1]))
	}
	if differences > 0 {
		t.Fatalf("schema differences: %d", differences)
	}
}
