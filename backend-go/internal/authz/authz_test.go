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
			if !allowed["owner|"+resource+"|"+action] {
				t.Fatalf("owner must always be allowed: %s %s", resource, action)
			}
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
	if len(Resources) != 18 || len(Actions) != 6 || len(Roles) != 4 {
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
