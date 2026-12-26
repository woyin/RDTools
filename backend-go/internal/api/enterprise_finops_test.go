package api

import (
	"context"
	"net/http"
	"net/url"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/config"
)

// TestEnterpriseFinOpsPG covers the enterprise surface this module owns after
// the AI FinOps read path moved to its own route group: organization creation
// by a platform administrator and the SCIM service-token guard (an
// administrator JWT is no longer a SCIM credential).
func TestEnterpriseFinOpsPG(t *testing.T) {
	h := newWaveDHarness(t, nil)
	ctx := context.Background()
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET role='admin' WHERE id=$1::uuid`, h.UserID); err != nil {
		t.Fatal(err)
	}
	headers := waveDBearer(h.Token)
	suffix := harnessSuffix(t)
	slug := "org-" + suffix

	if w := waveDDo(h, "POST", "/api/v1/enterprise/organizations", map[string]any{"slug": slug, "name": "民航研发中心", "scim_enabled": true}, headers); w.Code != http.StatusCreated {
		t.Fatalf("create org: %d %s", w.Code, w.Body.String())
	}
	if w := waveDDo(h, "GET", "/api/v1/enterprise/organizations", nil, headers); w.Code != http.StatusOK {
		t.Fatalf("list orgs: %d %s", w.Code, w.Body.String())
	}

	// SCIM is disabled by default: 404 with or without a token.
	if w := waveDDo(h, "GET", "/api/v1/scim/v2/Users", nil, headers); w.Code != http.StatusNotFound {
		t.Fatalf("scim disabled: %d %s", w.Code, w.Body.String())
	}
	// Enabled: the administrator JWT is still refused (401), only the service
	// token is accepted.
	h.Server.cfg.SCIM = config.SCIMSettings{Enabled: true, Token: waveDSCIMToken}
	if w := waveDDo(h, "GET", "/api/v1/scim/v2/Users", nil, headers); w.Code != http.StatusUnauthorized {
		t.Fatalf("admin JWT on SCIM: %d %s", w.Code, w.Body.String())
	}
	if w := waveDDo(h, "POST", "/api/v1/scim/v2/Users", map[string]any{
		"externalId": "ext-" + suffix, "userName": "scim-" + suffix,
		"displayName": "SCIM 测试用户", "email": "scim-" + suffix + "@example.com", "active": true,
	}, waveDBearer(waveDSCIMToken)); w.Code != http.StatusCreated {
		t.Fatalf("scim provision: %d %s", w.Code, w.Body.String())
	}
	if w := waveDDo(h, "GET", "/api/v1/scim/v2/Users?filter="+url.QueryEscape("userName eq scim-"+suffix), nil, waveDBearer(waveDSCIMToken)); w.Code != http.StatusOK {
		t.Fatalf("scim list: %d %s", w.Code, w.Body.String())
	}
}
