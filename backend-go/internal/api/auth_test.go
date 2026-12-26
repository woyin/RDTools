package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/security"
)

// adminFor promotes the harness user to platform administrator and returns the
// bearer headers for it.
func adminFor(t *testing.T, h *aiHarness) map[string]string {
	t.Helper()
	if _, err := h.Pool.Exec(context.Background(), `UPDATE users SET role='admin' WHERE id=$1::uuid`, h.UserID); err != nil {
		t.Fatal(err)
	}
	return waveDBearer(h.Token)
}

// TestAuthLoginAuditPG proves every login outcome leaves an audit row and that
// a disabled account is refused both at login and with its old token.
func TestAuthLoginAuditPG(t *testing.T) {
	h := newWaveDHarness(t, nil)
	ctx := context.Background()
	suffix := harnessSuffix(t)
	username := "login-user-" + suffix
	email := username + "@example.test"
	const secret = "Audit-Login-Secret-1"
	hash, err := security.HashPassword(secret)
	if err != nil {
		t.Fatal(err)
	}
	user, err := h.Server.store.RegisterUser(ctx, username, email, hash, nil)
	if err != nil {
		t.Fatalf("register user: %v", err)
	}
	login := func(secret string) *httptest.ResponseRecorder {
		return waveDDo(h, "POST", "/api/v1/auth/login", map[string]any{"username": username, "password": secret}, nil)
	}

	success := login(secret)
	if success.Code != http.StatusOK {
		t.Fatalf("login: %d %s", success.Code, success.Body.String())
	}
	token, _ := waveDJSON(t, success)["access_token"].(string)
	if token == "" {
		t.Fatal("login returned no token")
	}
	if w := waveDDo(h, "GET", "/api/v1/auth/me", nil, waveDBearer(token)); w.Code != http.StatusOK {
		t.Fatalf("me: %d %s", w.Code, w.Body.String())
	}

	// Wrong secret and unknown user are 401 and audited with distinct reasons.
	if w := login("Wrong-Login-Test-1"); w.Code != http.StatusUnauthorized {
		t.Fatalf("wrong password: %d %s", w.Code, w.Body.String())
	}
	unknown := waveDDo(h, "POST", "/api/v1/auth/login", map[string]any{"username": "ghost-" + suffix, "password": "Audit-Login-Test-2"}, nil)
	if unknown.Code != http.StatusUnauthorized {
		t.Fatalf("unknown user: %d %s", unknown.Code, unknown.Body.String())
	}

	// A disabled account is refused and audited; its existing token is refused.
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET is_active=false WHERE id=$1::uuid`, user.ID); err != nil {
		t.Fatal(err)
	}
	if w := login(secret); w.Code != http.StatusForbidden {
		t.Fatalf("inactive login: %d %s", w.Code, w.Body.String())
	}
	if w := waveDDo(h, "GET", "/api/v1/auth/me", nil, waveDBearer(token)); w.Code != http.StatusForbidden {
		t.Fatalf("inactive me: %d %s", w.Code, w.Body.String())
	}

	headers := adminFor(t, h)
	successLog := waveDDo(h, "GET", "/api/v1/audit-logs/?action=auth.login&limit=50", nil, headers)
	var rows []auditLogResponse
	if err := json.Unmarshal(successLog.Body.Bytes(), &rows); err != nil {
		t.Fatal(err)
	}
	if len(rows) != 1 || rows[0].UserID == nil || *rows[0].UserID != user.ID || rows[0].Changes == nil {
		t.Fatalf("auth.login audit rows: %+v", rows)
	}
	failures := waveDDo(h, "GET", "/api/v1/audit-logs/?action=auth.login_failed&limit=50", nil, headers)
	var failed []auditLogResponse
	if err := json.Unmarshal(failures.Body.Bytes(), &failed); err != nil {
		t.Fatal(err)
	}
	reasons := map[string]int{}
	for _, row := range failed {
		var changes map[string]any
		if row.Changes != nil {
			_ = json.Unmarshal([]byte(*row.Changes), &changes)
		}
		reason, _ := changes["reason"].(string)
		reasons[reason]++
	}
	if reasons["invalid_credentials"] != 1 || reasons["unknown_user"] != 1 || reasons["inactive"] != 1 {
		t.Fatalf("failure reasons: %v (%s)", reasons, failures.Body.String())
	}
}
