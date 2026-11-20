package api

import (
	"bytes"
	"context"
	"encoding/json"
	"github.com/woyin/RDTools/backend-go/internal/security"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func TestMFAJourneyPG(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	h.Server.cfg.JWTExpireMin = 60
	handler := h.Server.Handler()
	do := func(method, path string, body any, token string) *httptest.ResponseRecorder {
		data, err := json.Marshal(body)
		if err != nil {
			t.Fatal(err)
		}
		r := httptest.NewRequest(method, path, bytes.NewReader(data))
		if token != "" {
			r.Header.Set("Authorization", "Bearer "+token)
		}
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		return w
	}
	setup := do("POST", "/api/v1/auth/mfa/setup", nil, h.Token)
	if setup.Code != 200 {
		t.Fatalf("setup: %d %s", setup.Code, setup.Body.String())
	}
	var config map[string]string
	if err := json.Unmarshal(setup.Body.Bytes(), &config); err != nil {
		t.Fatal(err)
	}
	if len(config["secret"]) != 32 || !strings.HasPrefix(config["qr_code_data_uri"], "data:image/png;base64,") {
		t.Fatalf("setup response: %v", config)
	}
	code, err := security.TOTPCode(config["secret"], time.Now())
	if err != nil {
		t.Fatal(err)
	}
	enabled := do("POST", "/api/v1/auth/mfa/enable", map[string]any{"secret": config["secret"], "code": code}, h.Token)
	if enabled.Code != 200 {
		t.Fatalf("enable: %d %s", enabled.Code, enabled.Body.String())
	}
	user, err := h.Server.store.UserByID(context.Background(), h.UserID)
	if err != nil {
		t.Fatal(err)
	}
	hash, err := security.HashPassword("LoginPass1!")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(context.Background(), `UPDATE users SET hashed_password=$2 WHERE id=$1::uuid`, h.UserID, hash); err != nil {
		t.Fatal(err)
	}
	login := do("POST", "/api/v1/auth/login", map[string]any{"username": user.Username, "password": "LoginPass1!"}, "")
	var pending loginResponse
	if err := json.Unmarshal(login.Body.Bytes(), &pending); err != nil {
		t.Fatal(err)
	}
	if login.Code != 200 || !pending.MFARequired || pending.PendingToken == nil || pending.AccessToken != nil {
		t.Fatalf("login pending: %d %s", login.Code, login.Body.String())
	}
	if response := do("GET", "/api/v1/auth/me", nil, *pending.PendingToken); response.Code != 401 {
		t.Fatalf("pending access: %d %s", response.Code, response.Body.String())
	}
	verified := do("POST", "/api/v1/auth/mfa/verify", map[string]any{"pending_token": *pending.PendingToken, "code": code}, "")
	if verified.Code != 200 {
		t.Fatalf("verify: %d %s", verified.Code, verified.Body.String())
	}
	var result struct {
		Token    string `json:"access_token"`
		Verified bool   `json:"mfa_verified"`
	}
	if err := json.Unmarshal(verified.Body.Bytes(), &result); err != nil {
		t.Fatal(err)
	}
	if !result.Verified || result.Token == "" {
		t.Fatal("missing verified access token")
	}
	if response := do("GET", "/api/v1/auth/me", nil, result.Token); response.Code != 200 {
		t.Fatalf("verified profile: %d %s", response.Code, response.Body.String())
	}
	disabled := do("POST", "/api/v1/auth/mfa/disable", map[string]any{"code": code}, result.Token)
	if disabled.Code != 200 {
		t.Fatalf("disable: %d %s", disabled.Code, disabled.Body.String())
	}
	user, err = h.Server.store.UserByID(context.Background(), h.UserID)
	if err != nil || user.MFAEnabled || user.MFASecret != nil {
		t.Fatalf("disable persistence: enabled=%v secret=%v err=%v", user.MFAEnabled, user.MFASecret != nil, err)
	}
}
