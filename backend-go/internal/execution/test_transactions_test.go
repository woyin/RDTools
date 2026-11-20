package execution

import (
	"context"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"testing"
)

func trackedBegin(t *testing.T, p *pgxpool.Pool, ctx context.Context) (pgx.Tx, error) {
	tx, e := p.Begin(ctx)
	if e == nil {
		t.Cleanup(func() { tx.Rollback(context.Background()) })
	}
	return tx, e
}
