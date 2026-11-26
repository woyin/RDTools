// Package migrate implements RDTools' native 88-revision PostgreSQL schema
// migration engine, preserving Alembic lineage and data-loss downgrade guards.
package migrate

import (
	"context"
	"fmt"
	"hash/fnv"

	"github.com/jackc/pgx/v5"
)

type step func(context.Context, pgx.Tx, bool) error

var steps = map[string]step{}

// Supported returns revisions with both upgrade and downgrade implementations.
func Supported() []string {
	g, _ := History()
	out := []string{}
	for _, id := range g.Order {
		if _, ok := steps[id]; ok {
			out = append(out, id)
		}
	}
	return out
}

const publicMigrationLockID int64 = 721845731209

// advisoryLockID scopes the session advisory lock to the target schema so
// isolated test schemas run concurrently while same-schema runs stay serialized.
func advisoryLockID(schema string) int64 {
	if schema == "public" {
		return publicMigrationLockID
	}
	h := fnv.New64a()
	_, _ = h.Write([]byte("rdtools_migrate:" + schema))
	id := int64(h.Sum64() & 0x7fffffffffffffff)
	if id == publicMigrationLockID || id == 0 {
		id++
	}
	return id
}

// Run serializes cooperating migration processes targeting the same schema.
// The caller owns conn. Each revision and its version frontier commit atomically.
func Run(ctx context.Context, conn *pgx.Conn, schema, direction, target string) (heads []string, err error) {
	if schema == "" {
		return nil, fmt.Errorf("schema is required")
	}
	g, err := History()
	if err != nil {
		return nil, err
	}
	lockID := advisoryLockID(schema)
	if _, err = conn.Exec(ctx, "SELECT pg_advisory_lock($1)", lockID); err != nil {
		return nil, err
	}
	defer func() {
		_, e := conn.Exec(context.Background(), "SELECT pg_advisory_unlock($1)", lockID)
		if err == nil {
			err = e
		}
	}()
	var exists bool
	if err = conn.QueryRow(ctx, "SELECT EXISTS(SELECT 1 FROM pg_namespace WHERE nspname=$1)", schema).Scan(&exists); err != nil {
		return nil, err
	}
	if !exists {
		return nil, fmt.Errorf("schema %q does not exist", schema)
	}
	// Exclude public and temporary schemas from object resolution.
	path := pgx.Identifier{schema}.Sanitize() + ", pg_catalog"
	read, err := conn.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer read.Rollback(context.Background())
	if _, err = read.Exec(ctx, "SELECT set_config('search_path',$1,true)", path); err != nil {
		return nil, err
	}
	var table bool
	if err = read.QueryRow(ctx, "SELECT EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=$1 AND c.relname='alembic_version')", schema).Scan(&table); err != nil {
		return nil, err
	}
	if table {
		rows, e := read.Query(ctx, "SELECT version_num FROM alembic_version ORDER BY version_num")
		if e != nil {
			return nil, e
		}
		for rows.Next() {
			var h string
			if e = rows.Scan(&h); e != nil {
				rows.Close()
				return nil, e
			}
			heads = append(heads, h)
		}
		e = rows.Err()
		rows.Close()
		if e != nil {
			return nil, e
		}
	}
	if _, err = g.closure(heads); err != nil {
		return nil, err
	}
	if err = read.Commit(ctx); err != nil {
		return nil, err
	}
	if direction == "status" {
		return heads, nil
	}
	plan, err := g.Plan(heads, target, direction)
	if err != nil {
		return nil, err
	}
	applied, _ := g.closure(heads)
	for _, id := range plan {
		if err = func() error {
			tx, e := conn.Begin(ctx)
			if e != nil {
				return e
			}
			defer tx.Rollback(context.Background())
			if _, e = tx.Exec(ctx, "SELECT set_config('search_path',$1,true)", path); e != nil {
				return e
			}
			if _, e = tx.Exec(ctx, "CREATE TABLE IF NOT EXISTS alembic_version (version_num varchar(32) NOT NULL, CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num))"); e != nil {
				return e
			}
			if e = steps[id](ctx, tx, direction == "up"); e != nil {
				return fmt.Errorf("%s %s: %w", direction, id, e)
			}
			if direction == "up" {
				applied[id] = true
			} else {
				delete(applied, id)
			}
			next := g.heads(applied)
			if _, e = tx.Exec(ctx, "DELETE FROM alembic_version"); e != nil {
				return e
			}
			for _, h := range next {
				if _, e = tx.Exec(ctx, "INSERT INTO alembic_version(version_num) VALUES ($1)", h); e != nil {
					return e
				}
			}
			return tx.Commit(ctx)
		}(); err != nil {
			return nil, err
		}
	}
	return g.heads(applied), nil
}
