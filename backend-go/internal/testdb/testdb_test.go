package testdb

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"net/url"
	"os"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"github.com/woyin/RDTools/backend-go/internal/migrate"
)

// resetForTest makes the next Fresh call decide again how to build databases.
func resetForTest() {
	templateOnce, templateName, templateErr, schemaOnly = sync.Once{}, "", nil, false
}

func testBaseDSN(t *testing.T) string {
	t.Helper()
	base := os.Getenv("RDTOOLS_TEST_DATABASE_URL")
	if base == "" {
		t.Skip("set RDTOOLS_TEST_DATABASE_URL to run the disposable database tests")
	}
	return base
}

// atHead reports whether schema in the database of dsn carries exactly one head revision.
func atHead(ctx context.Context, t *testing.T, dsn, schema string) {
	t.Helper()
	conn, err := pgx.Connect(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close(ctx)
	heads, err := migrate.Run(ctx, conn, schema, "status", "")
	if err != nil || len(heads) != 1 {
		t.Fatalf("%s: heads=%v err=%v", schema, heads, err)
	}
}

func exists(ctx context.Context, t *testing.T, dsn, query string, name string) bool {
	t.Helper()
	conn, err := pgx.Connect(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close(ctx)
	var found bool
	if err = conn.QueryRow(ctx, query, name).Scan(&found); err != nil {
		t.Fatal(err)
	}
	return found
}

func TestFreshClonesAMigratedDatabase(t *testing.T) {
	base := testBaseDSN(t)
	ctx := context.Background()
	const databases = "SELECT EXISTS(SELECT 1 FROM pg_database WHERE datname=$1)"
	start := time.Now()
	for i := 0; i < 3; i++ {
		dsn, cleanup, err := Fresh(ctx, base)
		if err != nil {
			t.Fatal(err)
		}
		u, err := url.Parse(dsn)
		if err != nil || !strings.HasPrefix(u.Path, "/"+databasePrefix) {
			t.Fatalf("%s is not a cloned database: %v", dsn, err)
		}
		if u.Query().Get("synchronous_commit") != "off" {
			t.Fatalf("%s does not switch durable commits off", dsn)
		}
		atHead(ctx, t, dsn, "public")
		name := strings.TrimPrefix(u.Path, "/")
		if err = cleanup(ctx); err != nil {
			t.Fatal(err)
		}
		if exists(ctx, t, base, databases, name) {
			t.Fatalf("%s survived its cleanup", name)
		}
	}
	t.Logf("three fresh databases, the first one after building the template: %v", time.Since(start))
}

func TestFreshFallsBackToASchemaWithoutCreatedb(t *testing.T) {
	base := testBaseDSN(t)
	ctx := context.Background()
	admin, err := pgx.Connect(ctx, base)
	if err != nil {
		t.Fatal(err)
	}
	defer admin.Close(ctx)
	suffix := make([]byte, 6)
	if _, err = rand.Read(suffix); err != nil {
		t.Fatal(err)
	}
	role, name := "testdb_limited_"+hex.EncodeToString(suffix), "testdb_limited_"+hex.EncodeToString(suffix)
	if _, err = admin.Exec(ctx, "CREATE ROLE "+pgx.Identifier{role}.Sanitize()+" LOGIN PASSWORD 'probe-only' NOSUPERUSER NOCREATEDB NOCREATEROLE"); err != nil {
		t.Skipf("the test role cannot create roles: %v", err)
	}
	defer admin.Exec(ctx, "DROP ROLE "+pgx.Identifier{role}.Sanitize())
	if _, err = admin.Exec(ctx, "CREATE DATABASE "+pgx.Identifier{name}.Sanitize()+" OWNER "+pgx.Identifier{role}.Sanitize()); err != nil {
		t.Fatal(err)
	}
	defer admin.Exec(ctx, "DROP DATABASE "+pgx.Identifier{name}.Sanitize()+" WITH (FORCE)")
	u, err := url.Parse(base)
	if err != nil {
		t.Fatal(err)
	}
	u.User = url.UserPassword(role, "probe-only")
	u.Path = "/" + name
	limited := u.String()

	resetForTest()
	dsn, cleanup, err := Fresh(ctx, limited)
	if err != nil {
		t.Fatal(err)
	}
	u, err = url.Parse(dsn)
	if err != nil {
		t.Fatal(err)
	}
	schema := u.Query().Get("search_path")
	if !strings.HasPrefix(schema, "testdb_") {
		t.Fatalf("without CREATEDB the fallback must use a private schema, got %q", schema)
	}
	atHead(ctx, t, dsn, schema)
	if err = cleanup(ctx); err != nil {
		t.Fatal(err)
	}
	const schemas = "SELECT EXISTS(SELECT 1 FROM pg_namespace WHERE nspname=$1)"
	if exists(ctx, t, limited, schemas, schema) {
		t.Fatalf("schema %s survived its cleanup", schema)
	}
}
