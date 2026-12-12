// Package testdb hands tests a fully migrated, disposable PostgreSQL database.
//
// Replaying every migration into a fresh schema costs more than a second per
// test on a shared runner. Fresh instead migrates once per test binary into a
// template database and clones that template for each test, which PostgreSQL
// does by copying files. When the role may not create databases, Fresh falls
// back to a private schema in the caller's database, so tests never need more
// privileges than they needed before.
package testdb

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"net/url"
	"os"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"

	"github.com/woyin/RDTools/backend-go/internal/migrate"
)

const (
	templatePrefix        = "rdtools_test_tmpl_"
	databasePrefix        = "rdtools_test_"
	insufficientPrivilege = "42501"
	// A test binary that `go test` killed leaves its template behind; one that
	// is older than this cannot belong to a running binary.
	templateMaxAge = time.Hour
)

var (
	templateOnce sync.Once
	templateName string
	templateErr  error
	// schemaOnly is set when the role may not create databases.
	schemaOnly bool
)

// Fresh returns a connection string for a database migrated to the head
// revision that only the caller uses, and a function that removes it. cleanup
// must run after the caller closed what it opened, or be given a context that
// allows terminating the rest.
//
// baseDSN must be a postgres:// or postgresql:// URL of a database the caller
// may connect to. The returned connection string keeps its query parameters,
// adds synchronous_commit=off because test commits need no durability, and in
// the fallback mode points at a private schema through search_path.
func Fresh(ctx context.Context, baseDSN string) (dsn string, cleanup func(context.Context) error, err error) {
	base, err := url.Parse(baseDSN)
	if err != nil || (base.Scheme != "postgres" && base.Scheme != "postgresql") {
		return "", nil, fmt.Errorf("testdb: base DSN must be a postgres URL: %w", err)
	}
	admin, err := pgx.Connect(ctx, baseDSN)
	if err != nil {
		return "", nil, fmt.Errorf("testdb: connect to %s: %w", base.Path, err)
	}
	defer admin.Close(ctx)
	templateOnce.Do(func() { templateErr = buildTemplate(ctx, admin, base) })
	if templateErr != nil {
		return "", nil, templateErr
	}
	if schemaOnly {
		return privateSchema(ctx, admin, base, baseDSN)
	}
	name := databasePrefix + strconv.Itoa(os.Getpid()) + "_" + strconv.FormatInt(time.Now().UnixNano(), 10)
	if _, err = admin.Exec(ctx, "CREATE DATABASE "+pgx.Identifier{name}.Sanitize()+" TEMPLATE "+pgx.Identifier{templateName}.Sanitize()); err != nil {
		return "", nil, fmt.Errorf("testdb: clone the template: %w", err)
	}
	return dsnFor(base, name, ""), func(ctx context.Context) error {
		return withBase(ctx, baseDSN, func(conn *pgx.Conn) error {
			_, err := conn.Exec(ctx, "DROP DATABASE "+pgx.Identifier{name}.Sanitize()+" WITH (FORCE)")
			return err
		})
	}, nil
}

// buildTemplate migrates an empty database once per process. A concurrent
// process builds its own template, so nothing is ever shared or stale.
func buildTemplate(ctx context.Context, admin *pgx.Conn, base *url.URL) error {
	collectGarbage(ctx, admin)
	name := templatePrefix + strconv.FormatInt(time.Now().UnixNano(), 10)
	if _, err := admin.Exec(ctx, "CREATE DATABASE "+pgx.Identifier{name}.Sanitize()); err != nil {
		var pgErr *pgconn.PgError
		if errors.As(err, &pgErr) && pgErr.Code == insufficientPrivilege {
			schemaOnly = true
			return nil
		}
		return fmt.Errorf("testdb: create the template database: %w", err)
	}
	templateName = name
	conn, err := pgx.Connect(ctx, dsnFor(base, name, ""))
	if err != nil {
		return fmt.Errorf("testdb: connect to the template database: %w", err)
	}
	defer conn.Close(context.Background())
	if _, err = migrate.Run(ctx, conn, "public", "up", "head"); err != nil {
		_, _ = admin.Exec(context.Background(), "DROP DATABASE "+pgx.Identifier{name}.Sanitize()+" WITH (FORCE)")
		return fmt.Errorf("testdb: migrate the template database: %w", err)
	}
	return nil
}

// collectGarbage drops templates left behind by test binaries that were killed.
func collectGarbage(ctx context.Context, admin *pgx.Conn) {
	rows, err := admin.Query(ctx, "SELECT datname FROM pg_database WHERE datname LIKE $1", templatePrefix+"%")
	if err != nil {
		return
	}
	var stale []string
	cutoff := time.Now().Add(-templateMaxAge).UnixNano()
	for rows.Next() {
		var name string
		if rows.Scan(&name) != nil || !strings.HasPrefix(name, templatePrefix) {
			continue
		}
		created, err := strconv.ParseInt(strings.TrimPrefix(name, templatePrefix), 10, 64)
		if err == nil && created < cutoff {
			stale = append(stale, name)
		}
	}
	_ = rows.Err()
	rows.Close()
	for _, name := range stale {
		_, _ = admin.Exec(ctx, "DROP DATABASE "+pgx.Identifier{name}.Sanitize()+" WITH (FORCE)")
	}
}

// privateSchema is the fallback for roles without CREATEDB: it replays the
// migrations into a schema that only this caller uses.
func privateSchema(ctx context.Context, admin *pgx.Conn, base *url.URL, baseDSN string) (string, func(context.Context) error, error) {
	suffix := make([]byte, 8)
	if _, err := rand.Read(suffix); err != nil {
		return "", nil, fmt.Errorf("testdb: random schema name: %w", err)
	}
	schema := "testdb_" + hex.EncodeToString(suffix)
	quoted := pgx.Identifier{schema}.Sanitize()
	if _, err := admin.Exec(ctx, "CREATE SCHEMA "+quoted); err != nil {
		return "", nil, fmt.Errorf("testdb: create schema %s: %w", schema, err)
	}
	if _, err := migrate.Run(ctx, admin, schema, "up", "head"); err != nil {
		_, _ = admin.Exec(ctx, "DROP SCHEMA "+quoted+" CASCADE")
		return "", nil, fmt.Errorf("testdb: migrate schema %s: %w", schema, err)
	}
	return dsnFor(base, base.Path, schema), func(ctx context.Context) error {
		return withBase(ctx, baseDSN, func(conn *pgx.Conn) error {
			_, err := conn.Exec(ctx, "DROP SCHEMA "+quoted+" CASCADE")
			return err
		})
	}, nil
}

// withBase runs body on a fresh connection to the caller's database.
func withBase(ctx context.Context, baseDSN string, body func(*pgx.Conn) error) error {
	conn, err := pgx.Connect(ctx, baseDSN)
	if err != nil {
		return err
	}
	defer conn.Close(context.Background())
	return body(conn)
}

// dsnFor derives a connection string from the base URL: database is either a
// name or the base path, and search_path is set only for the schema fallback.
func dsnFor(base *url.URL, database, searchPath string) string {
	u := *base
	if strings.HasPrefix(database, "/") {
		u.Path = database
	} else {
		u.Path = "/" + database
	}
	query := u.Query()
	query.Del("search_path")
	if searchPath != "" {
		query.Set("search_path", searchPath)
	}
	if query.Get("synchronous_commit") == "" {
		query.Set("synchronous_commit", "off")
	}
	u.RawQuery = query.Encode()
	return u.String()
}
