package store

import (
	"context"
	"fmt"
	"github.com/jackc/pgx/v5"
	"time"
)

// Portfolio is one portfolios row: a product line or customer grouping of
// projects.
type Portfolio struct {
	ID          string
	Name        string
	Key         string
	Description *string
	Status      string
	CreatedAt   time.Time
	UpdatedAt   time.Time
}

const portfolioColumns = `id::text,name,key,description,status,created_at,updated_at`

func scanPortfolio(row pgx.Row) (Portfolio, error) {
	var p Portfolio
	err := row.Scan(&p.ID, &p.Name, &p.Key, &p.Description, &p.Status, &p.CreatedAt, &p.UpdatedAt)
	return p, err
}

// Portfolios lists every portfolio, newest first. It is read-only and has no
// permission check.
func (s *Store) Portfolios(ctx context.Context) ([]Portfolio, error) {
	rows, err := s.pool.Query(ctx, `SELECT `+portfolioColumns+` FROM portfolios ORDER BY created_at DESC`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := make([]Portfolio, 0)
	for rows.Next() {
		p, err := scanPortfolio(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, p)
	}
	return out, rows.Err()
}

// Portfolio loads one portfolio by id, returning ErrNotFound when it is missing.
func (s *Store) Portfolio(ctx context.Context, id string) (Portfolio, error) {
	return scanPortfolio(s.pool.QueryRow(ctx, `SELECT `+portfolioColumns+` FROM portfolios WHERE id=$1::uuid`, id))
}

// CreatePortfolio inserts a portfolio. A duplicate key returns a 409 rule error.
// The check and insert are separate statements, so a concurrent insert of the
// same key falls back to the unique constraint error.
func (s *Store) CreatePortfolio(ctx context.Context, p Portfolio) (Portfolio, error) {
	var exists bool
	if err := s.pool.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM portfolios WHERE key=$1)`, p.Key).Scan(&exists); err != nil {
		return p, err
	}
	if exists {
		return p, RuleError{Status: 409, Detail: "产品线/客户标识已存在"}
	}
	return scanPortfolio(s.pool.QueryRow(ctx, `INSERT INTO portfolios(id,name,key,description,status) VALUES(gen_random_uuid(),$1,$2,$3,$4) RETURNING `+portfolioColumns, p.Name, p.Key, p.Description, p.Status))
}

// UpdatePortfolio applies values to a portfolio and returns the result. It
// issues no UPDATE, and does not touch updated_at, when no value differs from
// the stored one. A duplicate key returns a 409 rule error.
func (s *Store) UpdatePortfolio(ctx context.Context, id string, values map[string]any) (Portfolio, error) {
	p, err := s.Portfolio(ctx, id)
	if err != nil {
		return p, err
	}
	// SQLAlchemy does not issue an UPDATE when all submitted values are unchanged.
	changes := map[string]any{}
	for name, value := range values {
		var same bool
		switch name {
		case "name":
			same = value == p.Name
		case "key":
			same = value == p.Key
		case "status":
			same = value == p.Status
		case "description":
			same = value == nil && p.Description == nil
			if text, ok := value.(string); ok && p.Description != nil {
				same = text == *p.Description
			}
		}
		if !same {
			changes[name] = value
		}
	}
	if len(changes) == 0 {
		return p, nil
	}
	statement := `UPDATE portfolios SET updated_at=now()`
	args := []any{id}
	for _, name := range []string{"name", "key", "description", "status"} {
		if value, present := changes[name]; present {
			args = append(args, value)
			statement += fmt.Sprintf(", %s=$%d", name, len(args))
		}
	}
	return scanPortfolio(s.pool.QueryRow(ctx, statement+` WHERE id=$1::uuid RETURNING `+portfolioColumns, args...))
}
