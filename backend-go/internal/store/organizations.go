package store

import (
	"context"
	"errors"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
)

// Organization represents a logical tenant boundary grouping portfolios and SCIM provisioning settings.
type Organization struct {
	ID            string    `json:"id"`
	Slug          string    `json:"slug"`
	Name          string    `json:"name"`
	IsolationMode string    `json:"isolation_mode"`
	SCIMEnabled   bool      `json:"scim_enabled"`
	CreatedAt     time.Time `json:"created_at"`
}

// Isolation modes an organization may select. Row-level filtering only starts
// after an organization is switched to "strict"; the default keeps every
// organization visible to every caller.
const (
	IsolationStrict           = "strict"
	IsolationPortfolioLogical = "portfolio_logical"
)

// ValidIsolationMode reports whether value names a supported isolation mode.
func ValidIsolationMode(value string) bool {
	return value == IsolationStrict || value == IsolationPortfolioLogical
}

// CreateOrganization registers a logical tenant organization.
func (s *Store) CreateOrganization(ctx context.Context, org Organization) (Organization, error) {
	slug := strings.ToLower(strings.TrimSpace(org.Slug))
	name := strings.TrimSpace(org.Name)
	if slug == "" || name == "" {
		return Organization{}, RuleError{Status: 422, Detail: "slug 与 name 必填"}
	}
	mode := strings.TrimSpace(org.IsolationMode)
	if mode == "" {
		mode = IsolationPortfolioLogical
	}
	if !ValidIsolationMode(mode) {
		return Organization{}, RuleError{Status: 422, Detail: "isolation_mode 必须为 strict 或 portfolio_logical"}
	}
	org.Slug, org.Name, org.IsolationMode = slug, name, mode
	err := s.pool.QueryRow(ctx, `
INSERT INTO organizations (id, slug, name, isolation_mode, scim_enabled)
VALUES (gen_random_uuid(), $1, $2, $3, $4)
RETURNING id::text, created_at
`, slug, name, mode, org.SCIMEnabled).Scan(&org.ID, &org.CreatedAt)
	if err != nil {
		var pgErr *pgconn.PgError
		if errors.As(err, &pgErr) && pgErr.Code == "23505" {
			return Organization{}, RuleError{Status: 409, Detail: "组织 slug 已存在"}
		}
		return Organization{}, err
	}
	return org, nil
}

// ListOrganizations returns all logical tenant organizations.
func (s *Store) ListOrganizations(ctx context.Context) ([]Organization, error) {
	rows, err := s.pool.Query(ctx, `SELECT id::text, slug, name, isolation_mode, scim_enabled, created_at FROM organizations ORDER BY created_at DESC`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []Organization{}
	for rows.Next() {
		var o Organization
		if err := rows.Scan(&o.ID, &o.Slug, &o.Name, &o.IsolationMode, &o.SCIMEnabled, &o.CreatedAt); err != nil {
			return nil, err
		}
		out = append(out, o)
	}
	return out, rows.Err()
}

// GetOrganization loads one organization by id.
func (s *Store) GetOrganization(ctx context.Context, id string) (Organization, error) {
	var o Organization
	err := s.pool.QueryRow(ctx, `SELECT id::text, slug, name, isolation_mode, scim_enabled, created_at FROM organizations WHERE id=$1::uuid`, id).
		Scan(&o.ID, &o.Slug, &o.Name, &o.IsolationMode, &o.SCIMEnabled, &o.CreatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return Organization{}, ErrNotFound
	}
	return o, err
}

// BindPortfolioToOrganization attaches a portfolio to an organization isolation boundary.
func (s *Store) BindPortfolioToOrganization(ctx context.Context, orgID, portfolioID string) error {
	_, err := s.pool.Exec(ctx, `INSERT INTO organization_portfolios (organization_id, portfolio_id) VALUES ($1::uuid, $2::uuid) ON CONFLICT DO NOTHING`, orgID, portfolioID)
	if err != nil {
		var pgErr *pgconn.PgError
		if errors.As(err, &pgErr) && pgErr.Code == "23503" {
			return RuleError{Status: 404, Detail: "组织或项目组合不存在"}
		}
		return err
	}
	return nil
}

// SetOrganizationIsolation switches an organization's isolation mode and
// returns the updated row. Isolation only takes effect once the mode is strict.
func (s *Store) SetOrganizationIsolation(ctx context.Context, orgID, mode string) (Organization, error) {
	mode = strings.TrimSpace(mode)
	if !ValidIsolationMode(mode) {
		return Organization{}, RuleError{Status: 422, Detail: "isolation_mode 必须为 strict 或 portfolio_logical"}
	}
	var o Organization
	err := s.pool.QueryRow(ctx, `UPDATE organizations SET isolation_mode=$2, updated_at=now() WHERE id=$1::uuid
		RETURNING id::text, slug, name, isolation_mode, scim_enabled, created_at`, orgID, mode).
		Scan(&o.ID, &o.Slug, &o.Name, &o.IsolationMode, &o.SCIMEnabled, &o.CreatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return Organization{}, ErrNotFound
	}
	return o, err
}
