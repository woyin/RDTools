package authz

import (
	"context"
	"errors"
	"fmt"
	"reflect"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5"
)

type fakeRow struct {
	values []any
	err    error
}

func (r fakeRow) Scan(dest ...any) error {
	if r.err != nil {
		return r.err
	}
	if len(dest) != len(r.values) {
		return fmt.Errorf("scan arity %d != %d", len(dest), len(r.values))
	}
	for index, target := range dest {
		if r.values[index] == nil {
			continue
		}
		pointer := reflect.ValueOf(target)
		if pointer.Kind() != reflect.Ptr {
			return errors.New("scan target is not a pointer")
		}
		element := pointer.Elem()
		value := reflect.ValueOf(r.values[index])
		if element.Kind() == reflect.Ptr {
			allocated := reflect.New(element.Type().Elem())
			allocated.Elem().Set(value)
			element.Set(allocated)
			continue
		}
		element.Set(value)
	}
	return nil
}

// fakeQuerier answers the three lookups authz issues.
type fakeQuerier struct {
	owners     map[string]string
	members    map[string]string
	overrides  map[string]bool
	noProjects bool
	// organizations maps a user id onto the organization it belongs to.
	organizations map[string]string
	// organizationModes maps a user id onto its organization's isolation mode;
	// an empty entry means strict.
	organizationModes map[string]string
	// strictOrganizations reports whether any organization uses strict mode.
	strictOrganizations bool
}

func (q fakeQuerier) QueryRow(_ context.Context, sql string, args ...any) pgx.Row {
	switch {
	case strings.Contains(sql, "owner_id::text FROM projects"):
		owner, ok := q.owners[asString(args[0])]
		if !ok || q.noProjects {
			return fakeRow{err: pgx.ErrNoRows}
		}
		return fakeRow{values: []any{owner}}
	case strings.Contains(sql, "FROM project_members"):
		role, ok := q.members[asString(args[0])+"|"+asString(args[1])]
		if !ok {
			return fakeRow{err: pgx.ErrNoRows}
		}
		return fakeRow{values: []any{role}}
	case strings.Contains(sql, "JOIN organizations o ON o.id = u.organization_id"):
		org, ok := q.organizations[asString(args[0])]
		if !ok {
			return fakeRow{err: pgx.ErrNoRows}
		}
		mode := q.organizationModes[asString(args[0])]
		if mode == "" {
			mode = "strict"
		}
		return fakeRow{values: []any{org, mode}}
	case strings.Contains(sql, "EXISTS(SELECT 1 FROM organizations"):
		return fakeRow{values: []any{q.strictOrganizations}}
	case strings.Contains(sql, "FROM role_permissions"):
		key := asString(args[1]) + "|" + asString(args[2]) + "|" + asString(args[3])
		allowed, ok := q.overrides[key]
		if !ok {
			return fakeRow{err: pgx.ErrNoRows}
		}
		return fakeRow{values: []any{allowed}}
	}
	return fakeRow{err: fmt.Errorf("unexpected query: %s", sql)}
}

func asString(value any) string {
	if pointer, ok := value.(*string); ok {
		if pointer == nil {
			return ""
		}
		return *pointer
	}
	text, _ := value.(string)
	return text
}

func TestDefaultMatrixMatchesThePythonTable(t *testing.T) {
	allowed := map[string]bool{}
	for _, role := range Roles {
		for _, resource := range Resources {
			for _, action := range Actions {
				allowed[role+"|"+resource+"|"+action] = DefaultAllowed(role, resource, action)
			}
		}
	}
	for _, resource := range Resources {
		for _, action := range Actions {
			if IsExplicitOnly(resource) {
				// Explicit-only resources grant nobody by default, owners included.
				for _, role := range Roles {
					if allowed[role+"|"+resource+"|"+action] {
						t.Fatalf("explicit-only resource granted by default: %s %s %s", role, resource, action)
					}
				}
				continue
			}
			if !allowed["owner|"+resource+"|"+action] {
				t.Fatalf("owner must always be allowed: %s %s", resource, action)
			}
		}
	}
	for _, resource := range []string{ResourceProcessTemplates, ResourceTeamNorms} {
		if !allowed["owner|"+resource+"|"+ActionDelete] || !allowed["admin|"+resource+"|"+ActionDelete] {
			t.Fatalf("owner and admin must write %s", resource)
		}
		for _, action := range []string{ActionCreate, ActionEdit, ActionDelete, ActionAdminister} {
			if allowed["member|"+resource+"|"+action] || allowed["viewer|"+resource+"|"+action] {
				t.Fatalf("member and viewer may not %s %s", action, resource)
			}
		}
		if !allowed["member|"+resource+"|"+ActionView] || !allowed["viewer|"+resource+"|"+ActionView] {
			t.Fatalf("member and viewer must read %s", resource)
		}
	}
	if allowed["admin|settings|administer"] {
		t.Fatal("an admin may not administer settings")
	}
	if !allowed["admin|work_items|delete"] {
		t.Fatal("an admin may delete work items")
	}
	for _, action := range []string{ActionView, ActionCreate, ActionEdit} {
		if !allowed["member|work_items|"+action] {
			t.Fatalf("a member may %s work items", action)
		}
	}
	for _, action := range []string{ActionDelete, ActionApprove, ActionAdminister} {
		if allowed["member|work_items|"+action] {
			t.Fatalf("a member may not %s work items", action)
		}
	}
	if allowed["member|approvals|view"] || allowed["member|settings|view"] {
		t.Fatal("a member sees neither approvals nor settings")
	}
	if !allowed["viewer|work_items|view"] || allowed["viewer|work_items|create"] {
		t.Fatal("a viewer only reads")
	}
	if allowed["viewer|settings|view"] {
		t.Fatal("settings stay hidden from viewers")
	}
}

func TestValidResourceAndAction(t *testing.T) {
	if !ValidResource(ResourceWorkItems) || ValidResource("workflows") {
		t.Fatal("resource validation must follow the enum")
	}
	if !ValidAction(ActionApprove) || ValidAction("approve_all") {
		t.Fatal("action validation must follow the enum")
	}
	if len(Resources) != 21 || len(Actions) != 6 || len(Roles) != 4 {
		t.Fatalf("matrix dimensions changed: %d/%d/%d", len(Resources), len(Actions), len(Roles))
	}
}

func TestProjectRoleResolvesEveryIdentity(t *testing.T) {
	ctx := context.Background()
	project := "p1"
	base := fakeQuerier{
		owners:  map[string]string{project: "owner"},
		members: map[string]string{project + "|member": "member", project + "|viewer": "viewer"},
	}
	cases := []struct {
		name      string
		principal Principal
		want      string
	}{
		{"global admin acts as owner", Principal{UserID: "stranger", IsAdmin: true}, RoleOwner},
		{"project owner", Principal{UserID: "owner"}, RoleOwner},
		{"project member", Principal{UserID: "member"}, RoleMember},
		{"project viewer", Principal{UserID: "viewer"}, RoleViewer},
		{"outsider", Principal{UserID: "outsider"}, ""},
	}
	for _, testCase := range cases {
		role, err := ProjectRole(ctx, base, testCase.principal, &project)
		if err != nil {
			t.Fatalf("%s: unexpected error %v", testCase.name, err)
		}
		if role != testCase.want {
			t.Fatalf("%s: role %q, want %q", testCase.name, role, testCase.want)
		}
	}
	if role, err := ProjectRole(ctx, base, Principal{UserID: "member"}, nil); err != nil || role != "" {
		t.Fatalf("a project-less scope has no role: %q %v", role, err)
	}
	if _, err := ProjectRole(ctx, fakeQuerier{}, Principal{UserID: "member"}, &project); !errors.Is(err, ErrProjectNotFound) {
		t.Fatalf("a missing project must report ErrProjectNotFound, got %v", err)
	}
}

func TestGuardsSeparateTheTwoForbiddenCases(t *testing.T) {
	ctx := context.Background()
	project := "p1"
	base := fakeQuerier{
		owners:  map[string]string{project: "owner"},
		members: map[string]string{project + "|member": "member", project + "|viewer": "viewer"},
	}
	if err := EnsureProjectPermission(ctx, base, Principal{UserID: "viewer"}, &project,
		ResourceWorkItems, ActionCreate); !errors.Is(err, ErrPermissionDenied) {
		t.Fatalf("a viewer may not create work items, got %v", err)
	}
	if err := EnsureProjectPermission(ctx, base, Principal{UserID: "outsider"}, &project,
		ResourceWorkItems, ActionView); !errors.Is(err, ErrNotProjectMember) {
		t.Fatalf("an outsider must be reported as a non-member, got %v", err)
	}
	if err := EnsureProjectPermission(ctx, base, Principal{UserID: "member"}, nil,
		ResourceWorkItems, ActionView); !errors.Is(err, ErrNotProjectMember) {
		t.Fatalf("a project-less guard must reject non-admins, got %v", err)
	}
	if err := EnsureProjectPermission(ctx, base, Principal{UserID: "member", IsAdmin: false}, &project,
		ResourceWorkItems, ActionView); err != nil {
		t.Fatalf("a member may list work items: %v", err)
	}
}

func TestOverrideRowsWinOverTheDefaultMatrix(t *testing.T) {
	ctx := context.Background()
	project := "p1"
	base := fakeQuerier{
		owners:  map[string]string{project: "owner"},
		members: map[string]string{project + "|member": "member", project + "|viewer": "viewer"},
		overrides: map[string]bool{
			"viewer|work_items|create": true,
			"member|work_items|edit":   false,
		},
	}
	if err := EnsureProjectPermission(ctx, base, Principal{UserID: "viewer"}, &project,
		ResourceWorkItems, ActionCreate); err != nil {
		t.Fatalf("a granted override must allow the cell: %v", err)
	}
	if err := EnsureProjectPermission(ctx, base, Principal{UserID: "member"}, &project,
		ResourceWorkItems, ActionEdit); !errors.Is(err, ErrPermissionDenied) {
		t.Fatalf("a revoked override must deny the cell, got %v", err)
	}
	// Owners ignore the table entirely, exactly like the reference.
	if err := EnsureProjectPermission(ctx, base, Principal{UserID: "owner"}, &project,
		ResourceSettings, ActionAdminister); err != nil {
		t.Fatalf("an owner overrides every cell: %v", err)
	}
}

func TestCanViewProjectGuardUsedByPredictionEndpoints(t *testing.T) {
	ctx := context.Background()
	project := "p1"
	base := fakeQuerier{
		owners:  map[string]string{project: "owner"},
		members: map[string]string{project + "|viewer": "viewer"},
	}
	if err := CanViewProject(ctx, base, Principal{UserID: "viewer"}, &project); err != nil {
		t.Fatalf("a viewer may read project metrics: %v", err)
	}
	if err := CanViewProject(ctx, base, Principal{UserID: "outsider"}, &project); !errors.Is(err, ErrNotProjectMember) {
		t.Fatalf("an outsider must not read project metrics, got %v", err)
	}
}

func TestFinOpsNeedsAnExplicitGrant(t *testing.T) {
	ctx := context.Background()
	project := "p1"
	base := fakeQuerier{
		owners:  map[string]string{project: "owner"},
		members: map[string]string{project + "|member": "member", project + "|finance": "viewer"},
		overrides: map[string]bool{
			"viewer|" + ResourceAIFinOps + "|" + ActionView: true,
		},
	}
	if !IsExplicitOnly(ResourceAIFinOps) {
		t.Fatal("ai_finops must be explicit-only")
	}
	// A plain project owner is denied: the owner shortcut does not apply.
	if err := CanViewFinOps(ctx, base, Principal{UserID: "owner"}, &project); !errors.Is(err, ErrPermissionDenied) {
		t.Fatalf("a project owner must need a finance grant, got %v", err)
	}
	if err := CanViewFinOps(ctx, base, Principal{UserID: "member"}, &project); !errors.Is(err, ErrPermissionDenied) {
		t.Fatalf("a member without a grant must be denied, got %v", err)
	}
	// A stored role_permissions row opens the cell for that role.
	if err := CanViewFinOps(ctx, base, Principal{UserID: "finance"}, &project); err != nil {
		t.Fatalf("an explicit finance grant must allow the read: %v", err)
	}
	// Platform administrators always pass, and never need a project row.
	if err := CanViewFinOps(ctx, base, Principal{UserID: "admin", IsAdmin: true}, &project); err != nil {
		t.Fatalf("a platform administrator must read FinOps: %v", err)
	}
	if err := CanViewFinOps(ctx, base, Principal{UserID: "admin", IsAdmin: true}, nil); err != nil {
		t.Fatalf("a platform administrator reads FinOps without a project scope: %v", err)
	}
	if err := CanViewFinOps(ctx, base, Principal{UserID: "outsider"}, &project); !errors.Is(err, ErrNotProjectMember) {
		t.Fatalf("an outsider stays a non-member, got %v", err)
	}
	if err := CanViewFinOps(ctx, base, Principal{UserID: "member"}, nil); !errors.Is(err, ErrNotProjectMember) {
		t.Fatalf("a project-less FinOps guard must reject non-admins, got %v", err)
	}
}

func TestFinOpsRevokedGrantDeniesTheRead(t *testing.T) {
	ctx := context.Background()
	project := "p1"
	base := fakeQuerier{
		owners:    map[string]string{project: "owner"},
		overrides: map[string]bool{"owner|" + ResourceAIFinOps + "|" + ActionView: false},
	}
	if err := CanViewFinOps(ctx, base, Principal{UserID: "owner"}, &project); !errors.Is(err, ErrPermissionDenied) {
		t.Fatalf("an owner with no grant stays denied, got %v", err)
	}
}

func TestCellIDMatchesThePythonUUID5(t *testing.T) {
	project := "12121212-1212-4121-8121-121212121211"
	// Values produced by uuid.uuid5(uuid.NAMESPACE_URL, name) in the reference:
	// the same cell must keep the same id in both implementations.
	got := CellID(&project, "viewer", "settings", "view")
	if got != "3ea48cd1-0ae5-5616-970b-0ebb81b9f227" {
		t.Fatalf("project cell id drifted: %s", got)
	}
	global := CellID(nil, "owner", "work_items", "create")
	if global != "0a1ddba0-ef41-5d8b-91c5-0f54b7372d9c" {
		t.Fatalf("global cell id drifted: %s", global)
	}
	if global == got {
		t.Fatal("the scope must take part in the cell identity")
	}
	if CellID(&project, "viewer", "settings", "view") != got {
		t.Fatal("cell ids must be deterministic")
	}
}

func TestOrganizationScopeOnlyAppliesWhenStrict(t *testing.T) {
	ctx := context.Background()
	base := fakeQuerier{organizations: map[string]string{"scoped": "org-1"}}
	if org, err := OrganizationScope(ctx, base, Principal{UserID: "scoped"}); err != nil || org != "org-1" {
		t.Fatalf("a strict organization must scope the caller: %q %v", org, err)
	}
	if org, err := OrganizationScope(ctx, base, Principal{UserID: "unscoped"}); err != nil || org != "" {
		t.Fatalf("a caller outside a strict organization stays unscoped when no organization is strict: %q %v", org, err)
	}
	if org, err := OrganizationScope(ctx, base, Principal{UserID: "scoped", IsAdmin: true}); err != nil || org != "" {
		t.Fatalf("a platform administrator is never scoped: %q %v", org, err)
	}
	// A portfolio_logical organization stays unscoped only while no organization
	// is strict. Once a strict tenant exists the caller is confined to its own
	// organization, so a relaxed tenant cannot read the strict tenant's rows.
	relaxedAlone := fakeQuerier{
		organizations:     map[string]string{"loose": "org-2"},
		organizationModes: map[string]string{"loose": "portfolio_logical"},
	}
	if org, err := OrganizationScope(ctx, relaxedAlone, Principal{UserID: "loose"}); err != nil || org != "" {
		t.Fatalf("a portfolio_logical organization stays unscoped without strict tenants: %q %v", org, err)
	}
	relaxed := fakeQuerier{
		organizations:       map[string]string{"loose": "org-2"},
		organizationModes:   map[string]string{"loose": "portfolio_logical"},
		strictOrganizations: true,
	}
	if org, err := OrganizationScope(ctx, relaxed, Principal{UserID: "loose"}); err != nil || org != "org-2" {
		t.Fatalf("a portfolio_logical organization must be confined to itself once a strict tenant exists: %q %v", org, err)
	}
	// Once any organization is strict, an org-less non-admin fails closed with
	// the sentinel scope instead of an empty (unfiltered) scope.
	strictWorld := fakeQuerier{strictOrganizations: true}
	if org, err := OrganizationScope(ctx, strictWorld, Principal{UserID: "unscoped"}); err != nil || org != NoOrganizationScope {
		t.Fatalf("org-less caller in a strict deployment must fail closed: %q %v", org, err)
	}
	if got := OrganizationClause("pr.organization_id", "$4"); got != "(pr.organization_id = $4::uuid)" {
		t.Fatalf("organization clause drifted: %s", got)
	}
	if got := OrganizationClause("", "$4"); got != "" {
		t.Fatalf("an empty column must not filter: %s", got)
	}
}

func TestVisibilityClauseIsSharedAndQuoted(t *testing.T) {
	clause := VisibilityClause("$2")
	for _, fragment := range []string{
		"w.reporter_id = $2::uuid",
		"pr.owner_id = $2::uuid",
		"pm.user_id = $2::uuid",
	} {
		if !strings.Contains(clause, fragment) {
			t.Fatalf("visibility clause lost %q: %s", fragment, clause)
		}
	}
	if strings.Count(clause, "$2") != 3 {
		t.Fatalf("visibility clause must bind the user id three times: %s", clause)
	}
	if strings.Contains(clause, "%!") {
		t.Fatalf("visibility clause must not leak format verbs: %s", clause)
	}
}
