package api

import (
	"context"
	"net/http"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/config"
)

// TestSCIMUnscopedTokenStaysOutsideStrictOrganizationsPG pins the strict half
// of the SCIM contract: a SCIM service token without
// RDTOOLS_SCIM__ORGANIZATION_ID is global for the relaxed accounts but must
// never read, disable, delete or rewrite a user of a strict organization by
// id. A token scoped to that strict organization keeps full access to it.
func TestSCIMUnscopedTokenStaysOutsideStrictOrganizationsPG(t *testing.T) {
	h := newWaveDHarness(t, nil)
	ctx := context.Background()
	suffix := harnessSuffix(t)
	seedOrg := func(slug, mode string) string {
		t.Helper()
		var id string
		if err := h.Pool.QueryRow(ctx,
			`INSERT INTO organizations (id, slug, name, isolation_mode, scim_enabled) VALUES (gen_random_uuid(), $1, 'SCIM 边界', $2, true) RETURNING id::text`,
			slug, mode).Scan(&id); err != nil {
			t.Fatal(err)
		}
		return id
	}
	orgStrict := seedOrg("scim-strict-"+suffix, "strict")
	orgLoose := seedOrg("scim-loose-"+suffix, "portfolio_logical")
	seedUser := func(name, org string) string {
		t.Helper()
		var orgArg any
		if org != "" {
			orgArg = org
		}
		var id string
		if err := h.Pool.QueryRow(ctx,
			`INSERT INTO users (id, username, email, full_name, external_id, is_active, role, organization_id) VALUES (gen_random_uuid(), $1, $2, '原始姓名', $4, true, 'member', $3::uuid) RETURNING id::text`,
			name+"-"+suffix, name+"-"+suffix+"@example.test", orgArg, "ext-"+name+"-"+suffix).Scan(&id); err != nil {
			t.Fatal(err)
		}
		return id
	}
	strictUser := seedUser("scim-strict-user", orgStrict)
	looseUser := seedUser("scim-loose-user", orgLoose)
	orglessUser := seedUser("scim-orgless-user", "")
	if _, err := h.Pool.Exec(ctx, `INSERT INTO project_members (id, project_id, user_id, role) VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'member')`, h.ProjectID, strictUser); err != nil {
		t.Fatal(err)
	}

	// Unscoped token: no RDTOOLS_SCIM__ORGANIZATION_ID.
	h.Server.cfg.SCIM = config.SCIMSettings{Enabled: true, Token: waveDSCIMToken}
	headers := waveDBearer(waveDSCIMToken)

	if w := waveDDo(h, "GET", "/api/v1/scim/v2/Users/"+strictUser, nil, headers); w.Code != http.StatusNotFound {
		t.Fatalf("unscoped SCIM token reached a strict tenant user: %d %s", w.Code, w.Body.String())
	}
	if w := waveDDo(h, "GET", "/api/v1/scim/v2/Users/"+looseUser, nil, headers); w.Code != http.StatusOK {
		t.Fatalf("unscoped SCIM token lost the relaxed tenant user: %d %s", w.Code, w.Body.String())
	}
	if w := waveDDo(h, "GET", "/api/v1/scim/v2/Users/"+orglessUser, nil, headers); w.Code != http.StatusOK {
		t.Fatalf("unscoped SCIM token lost the org-less user: %d %s", w.Code, w.Body.String())
	}

	// PATCH disable and DELETE on the strict tenant user are 404 and leave the
	// account active with its session epoch and memberships intact.
	patch := map[string]any{"Operations": []map[string]any{{"op": "replace", "path": "active", "value": false}}}
	if w := waveDDo(h, "PATCH", "/api/v1/scim/v2/Users/"+strictUser, patch, headers); w.Code != http.StatusNotFound {
		t.Fatalf("unscoped SCIM disable crossed the strict boundary: %d %s", w.Code, w.Body.String())
	}
	if w := waveDDo(h, "DELETE", "/api/v1/scim/v2/Users/"+strictUser, nil, headers); w.Code != http.StatusNotFound {
		t.Fatalf("unscoped SCIM delete crossed the strict boundary: %d %s", w.Code, w.Body.String())
	}
	var active bool
	var authEpoch, members int
	if err := h.Pool.QueryRow(ctx, `SELECT is_active, auth_epoch FROM users WHERE id=$1::uuid`, strictUser).Scan(&active, &authEpoch); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM project_members WHERE user_id=$1::uuid`, strictUser).Scan(&members); err != nil {
		t.Fatal(err)
	}
	if !active || authEpoch != 0 || members != 1 {
		t.Fatalf("unscoped SCIM mutated a strict tenant user: active=%v epoch=%d members=%d", active, authEpoch, members)
	}

	// Listing with the unscoped token never returns a strict tenant user.
	listTotal := func(filter string) float64 {
		t.Helper()
		w := waveDDo(h, "GET", "/api/v1/scim/v2/Users?filter=userName+eq+"+filter, nil, headers)
		if w.Code != http.StatusOK {
			t.Fatalf("unscoped SCIM list: %d %s", w.Code, w.Body.String())
		}
		return waveDJSON(t, w)["totalResults"].(float64)
	}
	if got := listTotal("scim-strict-user-" + suffix); got != 0 {
		t.Fatalf("unscoped SCIM list returned a strict tenant user: %v", got)
	}
	if got := listTotal("scim-loose-user-" + suffix); got != 1 {
		t.Fatalf("unscoped SCIM list lost the relaxed tenant user: %v", got)
	}

	// Upserting a same-named account of the strict tenant stays a 409 and never
	// rewrites the row.
	upsert := waveDDo(h, "POST", "/api/v1/scim/v2/Users", map[string]any{
		"userName":    "scim-strict-user-" + suffix,
		"displayName": "被改写",
		"emails":      []map[string]any{{"value": "scim-hijack-" + suffix + "@example.test", "primary": true}},
		"active":      false,
	}, headers)
	if upsert.Code != http.StatusConflict {
		t.Fatalf("unscoped SCIM upsert of a strict tenant user: %d %s", upsert.Code, upsert.Body.String())
	}
	var fullName, email string
	if err := h.Pool.QueryRow(ctx, `SELECT coalesce(full_name,''), email FROM users WHERE id=$1::uuid`, strictUser).Scan(&fullName, &email); err != nil {
		t.Fatal(err)
	}
	if fullName != "原始姓名" || email != "scim-strict-user-"+suffix+"@example.test" {
		t.Fatalf("unscoped SCIM upsert rewrote a strict tenant user: %q %q", fullName, email)
	}

	// Positive control: the unscoped token still deprovisions a relaxed tenant
	// account.
	if w := waveDDo(h, "PATCH", "/api/v1/scim/v2/Users/"+looseUser, patch, headers); w.Code != http.StatusOK {
		t.Fatalf("unscoped SCIM disable of a relaxed tenant user: %d %s", w.Code, w.Body.String())
	}

	// A token scoped to the strict organization keeps full access to its own
	// users: read, then deprovision.
	h.Server.cfg.SCIM = config.SCIMSettings{Enabled: true, Token: waveDSCIMToken, OrganizationID: orgStrict}
	if w := waveDDo(h, "GET", "/api/v1/scim/v2/Users/"+strictUser, nil, headers); w.Code != http.StatusOK {
		t.Fatalf("scoped SCIM token lost its own strict tenant user: %d %s", w.Code, w.Body.String())
	}
	if w := waveDDo(h, "PATCH", "/api/v1/scim/v2/Users/"+strictUser, patch, headers); w.Code != http.StatusOK {
		t.Fatalf("scoped SCIM token cannot disable its own strict tenant user: %d %s", w.Code, w.Body.String())
	}
	if err := h.Pool.QueryRow(ctx, `SELECT is_active, auth_epoch FROM users WHERE id=$1::uuid`, strictUser).Scan(&active, &authEpoch); err != nil {
		t.Fatal(err)
	}
	if active || authEpoch != 1 {
		t.Fatalf("scoped SCIM deprovision did not apply: active=%v epoch=%d", active, authEpoch)
	}
}
