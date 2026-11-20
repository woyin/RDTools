package api

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http/httptest"
	"testing"
)

func TestRegistrationPG(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	handler := h.Server.Handler()
	username := "register-" + harnessSuffix(t)
	email := username + "@example.com"
	t.Cleanup(func() {
		_, err := h.Pool.Exec(context.Background(), `DELETE FROM users WHERE username=$1`, username)
		if err != nil {
			t.Error(err)
		}
	})
	do := func(body any) *httptest.ResponseRecorder {
		data, err := json.Marshal(body)
		if err != nil {
			t.Fatal(err)
		}
		r := httptest.NewRequest("POST", "/api/v1/auth/register", bytes.NewReader(data))
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		return w
	}
	body := map[string]any{"username": username, "email": email, "password": "StrongPass1!", "role": "admin"}
	if denied := do(body); denied.Code != 403 {
		t.Fatalf("closed registration: %d %s", denied.Code, denied.Body.String())
	}
	h.Server.cfg.AllowRegistration = true
	created := do(body)
	if created.Code != 201 {
		t.Fatalf("registration: %d %s", created.Code, created.Body.String())
	}
	var user userResponse
	if err := json.Unmarshal(created.Body.Bytes(), &user); err != nil {
		t.Fatal(err)
	}
	if user.Role != "developer" || user.MustChangePassword {
		t.Fatalf("caller must not select elevated role: %+v", user)
	}
	body["password"] = "weak"
	if duplicate := do(body); duplicate.Code != 409 {
		t.Fatalf("duplicate precedes policy: %d %s", duplicate.Code, duplicate.Body.String())
	}
}
