// Package authz is the single source of truth for project role checks.
//
// The reference is backend/app/core/permissions.py: the same role names, the
// same default matrix, the same override table and the same 403 split between
// "not a project member" and "this role may not do that". Guards in store, rql
// and api ask this package instead of re-deriving an answer locally.
package authz

import (
	"context"
	"crypto/sha1"
	"errors"
	"fmt"
	"strings"

	"github.com/jackc/pgx/v5"
)

var (
	// ErrNotProjectMember means the caller has no role on the project.
	ErrNotProjectMember = errors.New("not a project member")
	// ErrPermissionDenied means the role exists but the cell is denied.
	ErrPermissionDenied = errors.New("permission denied")
	// ErrProjectNotFound means the project row itself is missing.
	ErrProjectNotFound = errors.New("project not found")
)

// Querier is the narrow pgx surface a permission check needs.
//
// *store.Store, a transaction and the pool all satisfy it.
type Querier interface {
	QueryRow(ctx context.Context, sql string, args ...any) pgx.Row
}

// Principal is the authenticated caller.
type Principal struct {
	UserID  string
	IsAdmin bool
}

// Project roles, in the reference enum order.
const (
	RoleOwner  = "owner"
	RoleAdmin  = "admin"
	RoleMember = "member"
	RoleViewer = "viewer"
)

// Roles lists every project role in matrix order.
var Roles = []string{RoleOwner, RoleAdmin, RoleMember, RoleViewer}

// Permission resources, in the reference enum order.
const (
	ResourceProjects     = "projects"
	ResourceRequirements = "requirements"
	ResourceProcesses    = "processes"
	ResourceIssues       = "issues"
	ResourceTesting      = "testing"
	ResourceReleases     = "releases"
	ResourceApprovals    = "approvals"
	ResourceAnalytics    = "analytics"
	ResourceSettings     = "settings"
	ResourceAttachments  = "attachments"
	ResourceIntegrations = "integrations"
	ResourceWorkItems    = "work_items"
	ResourceSprints      = "sprints"
	ResourceComments     = "comments"
	ResourceInteractions = "interactions"
	ResourceDashboards   = "dashboards"
	ResourceRepositories = "repositories"
	ResourceCodeAgent    = "code_agent"
	// ResourceProcessTemplates covers enterprise process templates (E22).
	ResourceProcessTemplates = "process_templates"
	// ResourceTeamNorms covers team-level norm overrides (E22).
	ResourceTeamNorms = "team_norms"
	// ResourceAIFinOps covers cost, labor and benefit figures (E25). It is
	// explicit-only: no default cell grants it, not even to a project owner.
	ResourceAIFinOps = "ai_finops"
)

// ExplicitOnlyResources lists resources whose default matrix grants nobody.
// Access needs a platform administrator or a stored role_permissions grant.
var ExplicitOnlyResources = []string{ResourceAIFinOps}

// IsExplicitOnly reports whether a resource denies every default cell.
func IsExplicitOnly(resource string) bool { return contains(ExplicitOnlyResources, resource) }

// Resources lists every resource in matrix order.
var Resources = []string{
	ResourceProjects, ResourceRequirements, ResourceProcesses, ResourceIssues,
	ResourceTesting, ResourceReleases, ResourceApprovals, ResourceAnalytics,
	ResourceSettings, ResourceAttachments, ResourceIntegrations, ResourceWorkItems,
	ResourceSprints, ResourceComments, ResourceInteractions, ResourceDashboards,
	ResourceRepositories, ResourceCodeAgent, ResourceProcessTemplates,
	ResourceTeamNorms, ResourceAIFinOps,
}

// Permission actions, in the reference enum order.
const (
	ActionView       = "view"
	ActionCreate     = "create"
	ActionEdit       = "edit"
	ActionDelete     = "delete"
	ActionApprove    = "approve"
	ActionAdminister = "administer"
)

// Actions lists every action in matrix order.
var Actions = []string{
	ActionView, ActionCreate, ActionEdit, ActionDelete, ActionApprove, ActionAdminister,
}

// ValidResource reports whether value names a matrix resource.
func ValidResource(value string) bool { return contains(Resources, value) }

// ValidAction reports whether value names a matrix action.
func ValidAction(value string) bool { return contains(Actions, value) }

func contains(values []string, wanted string) bool {
	for _, value := range values {
		if value == wanted {
			return true
		}
	}
	return false
}

// memberRole returns the membership role only: no owner or admin shortcut.
func memberRole(ctx context.Context, q Querier, userID, projectID string) (string, error) {
	var role *string
	err := q.QueryRow(ctx,
		`SELECT role FROM project_members WHERE project_id = $1::uuid AND user_id = $2::uuid`,
		projectID, userID).Scan(&role)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", nil
	}
	if err != nil {
		return "", err
	}
	if role == nil {
		return "", nil
	}
	return *role, nil
}

// ProjectRole resolves the effective role for a caller: a global admin and a
// project owner both act as owner, otherwise the membership role decides.
// An empty role means "not a member"; a missing project reports
// ErrProjectNotFound.
func ProjectRole(ctx context.Context, q Querier, p Principal, projectID *string) (string, error) {
	if p.IsAdmin {
		return RoleOwner, nil
	}
	if projectID == nil {
		return "", nil
	}
	var ownerID string
	err := q.QueryRow(ctx,
		`SELECT owner_id::text FROM projects WHERE id = $1::uuid`, *projectID).Scan(&ownerID)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", ErrProjectNotFound
	}
	if err != nil {
		return "", err
	}
	if ownerID == p.UserID {
		return RoleOwner, nil
	}
	return memberRole(ctx, q, p.UserID, *projectID)
}

// DefaultAllowed is the built-in matrix cell used when no override row exists.
func DefaultAllowed(role, resource, action string) bool {
	if IsExplicitOnly(resource) {
		return false
	}
	switch role {
	case RoleOwner:
		return true
	case RoleAdmin:
		if (resource == ResourceProcessTemplates || resource == ResourceTeamNorms) && action == ActionAdminister {
			return false
		}
		return action != ActionAdminister || resource != ResourceSettings
	case RoleMember:
		if resource == ResourceProcessTemplates || resource == ResourceTeamNorms {
			return action == ActionView
		}
		return (action == ActionView || action == ActionCreate || action == ActionEdit) &&
			resource != ResourceSettings && resource != ResourceApprovals
	default:
		return action == ActionView && resource != ResourceSettings
	}
}

// Allowed resolves one matrix cell: an explicit override wins, otherwise the
// default table decides. A non-member returns ErrNotProjectMember instead of
// a plain false so callers can keep the two 403 messages apart.
func Allowed(
	ctx context.Context, q Querier, p Principal, projectID *string, resource, action string,
) (bool, error) {
	if IsExplicitOnly(resource) {
		return explicitAllowed(ctx, q, p, projectID, resource, action)
	}
	role, err := ProjectRole(ctx, q, p, projectID)
	if errors.Is(err, ErrProjectNotFound) {
		// A project that does not exist has no role for anyone, so the guard
		// answers "not a member" exactly like the reference implementation.
		return false, ErrNotProjectMember
	}
	if err != nil {
		return false, err
	}
	if role == "" {
		return false, ErrNotProjectMember
	}
	if role == RoleOwner {
		return true, nil
	}
	var allowed *bool
	err = q.QueryRow(ctx,
		`SELECT allowed FROM role_permissions WHERE project_id = $1::uuid AND role = $2 AND resource = $3 AND action = $4`,
		*projectID, role, resource, action).Scan(&allowed)
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		return false, err
	}
	verdict := DefaultAllowed(role, resource, action)
	if allowed != nil {
		verdict = *allowed
	}
	return verdict, nil
}

// explicitAllowed answers a resource whose default cell grants nobody: a
// platform administrator or a stored role_permissions row is the only way in,
// and the owner shortcut does not apply.
func explicitAllowed(
	ctx context.Context, q Querier, p Principal, projectID *string, resource, action string,
) (bool, error) {
	if p.IsAdmin {
		return true, nil
	}
	if projectID == nil {
		return false, ErrNotProjectMember
	}
	role, err := ProjectRole(ctx, q, p, projectID)
	if errors.Is(err, ErrProjectNotFound) {
		return false, ErrNotProjectMember
	}
	if err != nil {
		return false, err
	}
	if role == "" {
		return false, ErrNotProjectMember
	}
	var allowed *bool
	err = q.QueryRow(ctx,
		`SELECT allowed FROM role_permissions WHERE project_id = $1::uuid AND role = $2 AND resource = $3 AND action = $4`,
		*projectID, role, resource, action).Scan(&allowed)
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		return false, err
	}
	return allowed != nil && *allowed, nil
}

// CanViewFinOps is the FinOps read guard: a platform administrator or a stored
// ai_finops grant, never a plain project owner.
func CanViewFinOps(ctx context.Context, q Querier, p Principal, projectID *string) error {
	return EnsureProjectPermission(ctx, q, p, projectID, ResourceAIFinOps, ActionView)
}

// EnsureProjectPermission is the guard every project-scoped gate calls.
func EnsureProjectPermission(
	ctx context.Context, q Querier, p Principal, projectID *string, resource, action string,
) error {
	verdict, err := Allowed(ctx, q, p, projectID, resource, action)
	if err != nil {
		return err
	}
	if !verdict {
		return ErrPermissionDenied
	}
	return nil
}

// CanViewProject is the read guard prediction and metrics endpoints use:
// they only need the projects.view cell.
func CanViewProject(ctx context.Context, q Querier, p Principal, projectID *string) error {
	return EnsureProjectPermission(ctx, q, p, projectID, ResourceProjects, ActionView)
}

// urlNamespace is RFC 4122's NAMESPACE_URL, the namespace Python's
// uuid.uuid5(uuid.NAMESPACE_URL, ...) uses for matrix cell ids.
var urlNamespace = [16]byte{
	0x6b, 0xa7, 0xb8, 0x11, 0x9d, 0xad, 0x11, 0xd1,
	0x80, 0xb4, 0x00, 0xc0, 0x4f, 0xd4, 0x30, 0xc8,
}

// CellID is the stable identity of a matrix cell that has no stored row. It
// matches uuid.uuid5(NAMESPACE_URL, "rdtools-permission:<scope>:<role>:<resource>:<action>")
// byte for byte, so a client sees the same id from either implementation and
// can address the cell when it finally writes one.
func CellID(projectID *string, role, resource, action string) string {
	scope := "global"
	if projectID != nil {
		scope = *projectID
	}
	digest := sha1.New()
	digest.Write(urlNamespace[:])
	fmt.Fprintf(digest, "rdtools-permission:%s:%s:%s:%s", scope, role, resource, action)
	sum := digest.Sum(nil)[:16]
	sum[6] = (sum[6] & 0x0f) | 0x50
	sum[8] = (sum[8] & 0x3f) | 0x80
	return fmt.Sprintf("%x-%x-%x-%x-%x", sum[0:4], sum[4:6], sum[6:8], sum[8:10], sum[10:16])
}

// NoOrganizationScope is the sentinel scope a non-administrator without an
// organization receives once any organization enforces strict isolation. It is
// a valid UUID that matches no organization_id, so every row filter fails closed
// instead of silently disabling isolation for accounts with a NULL organization.
const NoOrganizationScope = "00000000-0000-0000-0000-000000000000"

// OrganizationScope resolves the organization a caller is confined to.
//
//   - "" (no filter): a platform administrator, or any caller while no
//     organization enforces strict isolation.
//   - a real organization id: the caller is confined to that organization.
//     Members of a strict organization always are; once any organization is
//     strict, a member of a portfolio_logical organization is confined to its
//     own organization too, so a "normal" tenant can never reach a strict
//     tenant's rows just because its own mode is relaxed.
//   - NoOrganizationScope: a non-admin without an organization while at least
//     one organization is strict. The sentinel matches no organization_id, so
//     every row filter fails closed.
func OrganizationScope(ctx context.Context, q Querier, p Principal) (string, error) {
	if p.IsAdmin {
		return "", nil
	}
	var orgID, mode string
	err := q.QueryRow(ctx,
		`SELECT o.id::text, o.isolation_mode FROM users u JOIN organizations o ON o.id = u.organization_id WHERE u.id = $1::uuid`,
		p.UserID).Scan(&orgID, &mode)
	switch {
	case errors.Is(err, pgx.ErrNoRows):
		// The caller belongs to no organization: decided below.
	case err != nil:
		return "", err
	case mode == "strict":
		return orgID, nil
	}
	var strict bool
	if err := q.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM organizations WHERE isolation_mode = 'strict')`).Scan(&strict); err != nil {
		return "", err
	}
	if !strict {
		return "", nil
	}
	if orgID == "" {
		return NoOrganizationScope, nil
	}
	return orgID, nil
}

// OrganizationClause renders the row filter for a strict organization scope.
// column is a qualified uuid column such as "pr.organization_id" and ref binds
// the organization id, for example "$4". An empty column means no filter.
func OrganizationClause(column, ref string) string {
	if column == "" {
		return ""
	}
	quoted := strings.ReplaceAll(ref, "%", "%%")
	return "(" + column + " = " + quoted + "::uuid)"
}

// VisibilityClause renders the row filter that limits a non-admin to items
// they reported, items of a project they own and items of a project they join.
// ref is the bound placeholder holding the user id, for example "$3".
func VisibilityClause(ref string) string {
	quoted := strings.ReplaceAll(ref, "%", "%%")
	return "(w.reporter_id = " + quoted + "::uuid OR w.project_id IN " +
		"(SELECT pr.id FROM projects pr WHERE pr.owner_id = " + quoted + "::uuid) OR " +
		"w.project_id IN (SELECT pm.project_id FROM project_members pm WHERE pm.user_id = " +
		quoted + "::uuid))"
}
