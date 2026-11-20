package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

func TestTimeLogBodyValidation(t *testing.T) {
	for _, tc := range []struct {
		body   string
		create bool
		valid  bool
	}{
		{`{"work_item_id":"11111111-1111-4111-8111-111111111111","hours":1.5,"logged_date":"2026-01-02"}`, true, true},
		{`{"hours":"2.5"}`, false, true},
		{`{"description":null}`, false, true},
		{`{}`, false, true},
		{`{}`, true, false},
		{`null`, true, false},
		{`[]`, true, false},
		{`{"hours":0}`, false, false},
		{`{"hours":-1}`, false, false},
		{`{"hours":"NaN"}`, false, false},
		{`{"hours":"Infinity"}`, false, false},
		{`{"hours":{}}`, false, false},
		{`{"logged_date":"2026-02-30"}`, false, false},
		{`{"activity_type":"coding"}`, false, false},
		{`{"description":123}`, false, false},
	} {
		t.Run(tc.body, func(t *testing.T) {
			w := httptest.NewRecorder()
			r := httptest.NewRequest(http.MethodPost, "/", strings.NewReader(tc.body))
			_, ok := decodeTimeLogBody(w, r, tc.create)
			if ok != tc.valid {
				t.Fatalf("valid=%v want %v: %s", ok, tc.valid, w.Body.String())
			}
			if !ok && (w.Code != 422 || !strings.Contains(w.Body.String(), `"loc"`)) {
				t.Fatalf("invalid field envelope: %d %s", w.Code, w.Body.String())
			}
		})
	}
}

func TestTimeLogsPG(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	mux := http.NewServeMux()
	h.Server.RegisterTimeLogRoutes(mux)
	h.Handler = mux
	ctx := context.Background()
	do := func(method, target, body string) *httptest.ResponseRecorder {
		r := httptest.NewRequest(method, target, strings.NewReader(body))
		r.Header.Set("Authorization", "Bearer "+h.Token)
		w := httptest.NewRecorder()
		h.Handler.ServeHTTP(w, r)
		return w
	}
	expect := func(w *httptest.ResponseRecorder, status int) {
		t.Helper()
		if w.Code != status {
			t.Fatalf("status %d want %d: %s", w.Code, status, w.Body.String())
		}
	}
	create := func(hours, day, activity string) timeLogResponse {
		t.Helper()
		w := do("POST", "/api/v1/time-logs/", `{"work_item_id":"`+h.ItemID+`","hours":`+hours+`,"logged_date":"`+day+`","activity_type":"`+activity+`"}`)
		expect(w, 201)
		var row timeLogResponse
		if err := json.Unmarshal(w.Body.Bytes(), &row); err != nil {
			t.Fatal(err)
		}
		if row.UserID != h.UserID || row.WorkItemID != h.ItemID {
			t.Fatalf("identity: %+v", row)
		}
		return row
	}
	first := create("2", "2026-01-01", "development")
	second := create("1.5", "2026-01-02", "testing")
	w := do("GET", "/api/v1/time-logs/?project_id="+h.ProjectID+"&user_id="+h.UserID, "")
	expect(w, 200)
	var rows []timeLogResponse
	if err := json.Unmarshal(w.Body.Bytes(), &rows); err != nil {
		t.Fatal(err)
	}
	if len(rows) != 2 || rows[0].ID != second.ID {
		t.Fatalf("list order: %s", w.Body.String())
	}
	w = do("GET", "/api/v1/time-logs/?work_item_id="+h.ItemID+"&date_from=2026-01-02&date_to=2026-01-02&limit=1", "")
	expect(w, 200)
	if !strings.Contains(w.Body.String(), second.ID) || strings.Contains(w.Body.String(), first.ID) {
		t.Fatalf("date filter: %s", w.Body.String())
	}
	w = do("GET", "/api/v1/time-logs/?work_item_id="+h.ItemID+"&offset=2", "")
	expect(w, 200)
	if strings.TrimSpace(w.Body.String()) != "[]" {
		t.Fatal(w.Body.String())
	}
	w = do("GET", "/api/v1/time-logs/summary?work_item_id="+h.ItemID, "")
	expect(w, 200)
	var summary struct {
		Total    float64            `json:"total_hours"`
		Count    int                `json:"entry_count"`
		Activity map[string]float64 `json:"by_activity"`
	}
	if err := json.Unmarshal(w.Body.Bytes(), &summary); err != nil {
		t.Fatal(err)
	}
	if summary.Total != 3.5 || summary.Count != 2 || summary.Activity["testing"] != 1.5 {
		t.Fatal(w.Body.String())
	}
	expect(do("PUT", "/api/v1/time-logs/"+first.ID, `{"hours":3,"description":"修改","activity_type":"review"}`), 200)
	expect(do("PUT", "/api/v1/time-logs/"+first.ID, `{"description":null}`), 200)
	for _, target := range []string{"?limit=0", "?limit=501", "?offset=-1", "?date_from=2026-02-01&date_to=2026-01-01", "?project_id=no", "?date_from=bad"} {
		expect(do("GET", "/api/v1/time-logs/"+target, ""), 422)
	}
	expect(do("GET", "/api/v1/time-logs/summary", ""), 422)
	expect(do("PUT", "/api/v1/time-logs/11111111-1111-4111-8111-111111111111", `{}`), 404)
	expect(do("DELETE", "/api/v1/time-logs/bad", ""), 422)
	// A project viewer can read but cannot create, update, or delete their own logs.
	otherOwner := newAIHarness(t, openAISettings("", "", ""))
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(context.Background(), `UPDATE projects SET owner_id=$2::uuid WHERE id=$1::uuid`, h.ProjectID, h.UserID); err != nil {
			t.Error(err)
		}
	})
	if _, err := h.Pool.Exec(ctx, `UPDATE projects SET owner_id=$2::uuid WHERE id=$1::uuid`, h.ProjectID, otherOwner.UserID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE project_members SET role='viewer' WHERE project_id=$1::uuid AND user_id=$2::uuid`, h.ProjectID, h.UserID); err != nil {
		t.Fatal(err)
	}
	expect(do("GET", "/api/v1/time-logs/?work_item_id="+h.ItemID, ""), 200)
	expect(do("POST", "/api/v1/time-logs/", `{"work_item_id":"`+h.ItemID+`","hours":1,"logged_date":"2026-01-01"}`), 403)
	expect(do("PUT", "/api/v1/time-logs/"+first.ID, `{"hours":4}`), 403)
	expect(do("DELETE", "/api/v1/time-logs/"+first.ID, ""), 403)
	// Nonmembers cannot use explicit project/item filters or mutate logs.
	if _, err := h.Pool.Exec(ctx, `DELETE FROM project_members WHERE project_id=$1::uuid`, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET reporter_id=NULL WHERE id=$1::uuid`, h.ItemID); err != nil {
		t.Fatal(err)
	}
	expect(do("GET", "/api/v1/time-logs/?project_id="+h.ProjectID, ""), 403)
	expect(do("GET", "/api/v1/time-logs/summary?work_item_id="+h.ItemID, ""), 403)
	w = do("GET", "/api/v1/time-logs/", "")
	expect(w, 200)
	if strings.TrimSpace(w.Body.String()) != "[]" {
		t.Fatalf("visibility leak: %s", w.Body.String())
	}
	expect(do("DELETE", "/api/v1/time-logs/"+first.ID, ""), 403)
	// Restore the owner, but make the first log belong to another identity.
	if _, err := h.Pool.Exec(ctx, `UPDATE projects SET owner_id=$2::uuid WHERE id=$1::uuid`, h.ProjectID, h.UserID); err != nil {
		t.Fatal(err)
	}
	var otherID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role) VALUES(gen_random_uuid(),$1,$2,true,'member') RETURNING id::text`, "tl-"+harnessSuffix(t), "tl-"+harnessSuffix(t)+"@example.test").Scan(&otherID); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(context.Background(), `DELETE FROM time_logs WHERE user_id=$1::uuid`, otherID); err != nil {
			t.Error(err)
		}
		if _, err := h.Pool.Exec(context.Background(), `DELETE FROM users WHERE id=$1::uuid`, otherID); err != nil {
			t.Error(err)
		}
	})
	if _, err := h.Pool.Exec(ctx, `UPDATE time_logs SET user_id=$2::uuid WHERE id=$1::uuid`, first.ID, otherID); err != nil {
		t.Fatal(err)
	}
	expect(do("PUT", "/api/v1/time-logs/"+first.ID, `{"hours":4}`), 403)
	expect(do("DELETE", "/api/v1/time-logs/"+first.ID, ""), 403)
	// Global administrators may mutate another user's log.
	if _, err := h.Server.store.MutateTimeLog(ctx, authz.Principal{UserID: h.UserID, IsAdmin: true}, first.ID, map[string]any{"hours": 4.0}, false); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Server.store.MutateTimeLog(ctx, authz.Principal{UserID: h.UserID, IsAdmin: true}, first.ID, nil, true); err != nil {
		t.Fatal(err)
	}
	expect(do("DELETE", "/api/v1/time-logs/"+second.ID, ""), 204)
	w = do("GET", "/api/v1/time-logs/summary?work_item_id="+h.ItemID, "")
	expect(w, 200)
	if !strings.Contains(w.Body.String(), `"by_activity":{}`) {
		t.Fatalf("empty summary: %s", w.Body.String())
	}
	// Projectless items allow their reporter, and reject unrelated users.
	if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET project_id=NULL,reporter_id=$2::uuid WHERE id=$1::uuid`, h.ItemID, h.UserID); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(context.Background(), `DELETE FROM work_items WHERE id=$1::uuid`, h.ItemID); err != nil {
			t.Error(err)
		}
	})
	projectless := create("1", "2026-01-03", "other")
	if _, err := h.Server.store.SummarizeTimeLogs(ctx, authz.Principal{UserID: otherID}, h.ItemID); err == nil {
		t.Fatal("unrelated user accessed projectless summary")
	}
	expect(do("DELETE", "/api/v1/time-logs/"+projectless.ID, ""), 204)
}

func TestTimeLogRoutesRequireAuthentication(t *testing.T) {
	s := &Server{}
	mux := http.NewServeMux()
	s.RegisterTimeLogRoutes(mux)
	for _, tc := range []struct{ method, path string }{
		{"POST", "/api/v1/time-logs/"}, {"GET", "/api/v1/time-logs/"},
		{"GET", "/api/v1/time-logs/summary"}, {"PUT", "/api/v1/time-logs/missing"}, {"DELETE", "/api/v1/time-logs/missing"},
	} {
		w := httptest.NewRecorder()
		mux.ServeHTTP(w, httptest.NewRequest(tc.method, tc.path, nil))
		if w.Code != http.StatusUnauthorized {
			t.Fatalf("%s %s: %d %s", tc.method, tc.path, w.Code, w.Body.String())
		}
	}
}
