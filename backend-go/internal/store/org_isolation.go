package store

import (
	"context"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// OrgScope resolves the strict organization a caller is confined to. It wraps
// the frozen authz.OrganizationScope primitive so store queries can ask one
// question: an empty result means row-level isolation is inactive for this
// caller (platform administrator, no organization, or a non-strict mode).
func (s *Store) OrgScope(ctx context.Context, p authz.Principal) (string, error) {
	return authz.OrganizationScope(ctx, s.pool, p)
}

// OrgClause renders the row filter for a strict organization scope. column is a
// qualified uuid column such as "p.organization_id" and ref binds the
// organization id, for example "$4". An empty organization returns "".
func OrgClause(org, column, ref string) string {
	if org == "" || column == "" {
		return ""
	}
	return authz.OrganizationClause(column, ref)
}

// ensureProjectInOrg returns ErrNotFound when projectID sits outside the
// caller's strict organization. An empty organization never filters.
func (s *Store) ensureProjectInOrg(ctx context.Context, org, projectID string) error {
	return ensureProjectInOrgQ(ctx, s.pool, org, projectID)
}

// ensureProjectInOrgQ is ensureProjectInOrg against an explicit querier so a
// transaction-scoped caller (draft review/decision, plan apply) enforces the
// same boundary as the pool-backed helpers.
func ensureProjectInOrgQ(ctx context.Context, q authz.Querier, org, projectID string) error {
	if org == "" {
		return nil
	}
	var visible bool
	err := q.QueryRow(ctx,
		`SELECT EXISTS(SELECT 1 FROM projects WHERE id=$1::uuid AND organization_id=$2::uuid)`,
		projectID, org).Scan(&visible)
	if err != nil {
		return err
	}
	if !visible {
		return ErrNotFound
	}
	return nil
}

// ensureOrgProject refuses a project that lies outside the caller's strict
// organization; callers map the error onto a 404 so a cross-organization probe
// cannot tell a missing project from a forbidden one.
func (s *Store) ensureOrgProject(ctx context.Context, p authz.Principal, projectID string) error {
	return s.ensureOrgProjectQ(ctx, s.pool, p, projectID)
}

// ensureOrgProjectQ is ensureOrgProject against an explicit querier.
func (s *Store) ensureOrgProjectQ(ctx context.Context, q Querier, p authz.Principal, projectID string) error {
	org, err := authz.OrganizationScope(ctx, q, p)
	if err != nil {
		return err
	}
	return ensureProjectInOrgQ(ctx, q, org, projectID)
}

// ensurePortfolioInOrgQ refuses a portfolio that is not attributed to the
// caller's strict organization. A portfolio counts as attributed when it is
// bound through organization_portfolios or when a project of that organization
// references it, mirroring the team-norm boundary. An empty organization never
// filters.
func ensurePortfolioInOrgQ(ctx context.Context, q authz.Querier, org, portfolioID string) error {
	if org == "" {
		return nil
	}
	var visible bool
	err := q.QueryRow(ctx, `
SELECT EXISTS(SELECT 1 FROM organization_portfolios WHERE portfolio_id=$1::uuid AND organization_id=$2::uuid)
    OR EXISTS(SELECT 1 FROM projects WHERE portfolio_id=$1::uuid AND organization_id=$2::uuid)`,
		portfolioID, org).Scan(&visible)
	if err != nil {
		return err
	}
	if !visible {
		return ErrNotFound
	}
	return nil
}

// EnsurePortfolioOrgAccess refuses a portfolio outside the caller's strict
// organization. Callers map ErrNotFound onto 404 like EnsureProjectOrgAccess.
func (s *Store) EnsurePortfolioOrgAccess(ctx context.Context, p authz.Principal, portfolioID string) error {
	org, err := s.OrgScope(ctx, p)
	if err != nil {
		return err
	}
	return ensurePortfolioInOrgQ(ctx, s.pool, org, portfolioID)
}
