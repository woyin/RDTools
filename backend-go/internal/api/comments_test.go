package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

func TestCommentBody(t *testing.T) {
	for _, tc := range []struct {
		body  string
		valid bool
	}{{`{"content":""}`, true}, {`{"content":"中文","parent_id":null}`, true}, {`{}`, false}, {`null`, false}, {`{"content":null}`, false}, {`{"content":12}`, false}, {`{"content":"ok","parent_id":"bad"}`, false}, {`{`, false}} {
		t.Run(tc.body, func(t *testing.T) {
			w := httptest.NewRecorder()
			_, _, ok := decodeCommentBody(w, httptest.NewRequest("POST", "/", strings.NewReader(tc.body)), true)
			if ok != tc.valid {
				t.Fatalf("valid=%v: %s", ok, w.Body.String())
			}
			if !ok && (w.Code != 422 || strings.Contains(w.Body.String(), `"input"`)) {
				t.Fatal(w.Body.String())
			}
		})
	}
}
func TestCommentAuthentication(t *testing.T) {
	s := &Server{}
	mux := http.NewServeMux()
	s.RegisterCommentRoutes(mux)
	for _, tc := range []struct{ method, path string }{{"GET", "/api/v1/comments/"}, {"POST", "/api/v1/comments/"}, {"PATCH", "/api/v1/comments/bad"}, {"DELETE", "/api/v1/comments/bad"}} {
		w := httptest.NewRecorder()
		mux.ServeHTTP(w, httptest.NewRequest(tc.method, tc.path, nil))
		if w.Code != 401 {
			t.Fatalf("%s: %d", tc.method, w.Code)
		}
	}
}
func TestCommentsPG(t *testing.T) {
	if os.Getenv("RDTOOLS_TEST_DATABASE_URL") == "" {
		t.Skip("set RDTOOLS_TEST_DATABASE_URL for comments PostgreSQL tests")
	}
	h := newAIHarness(t, openAISettings("", "", ""))
	mux := http.NewServeMux()
	h.Server.RegisterCommentRoutes(mux)
	h.Handler = mux
	ctx := context.Background()
	t.Setenv("RDTOOLS_EMAIL__SMTP_HOST", "test.invalid")
	t.Setenv("RDTOOLS_EMAIL__SMTP_FROM", "test@example.test")
	t.Setenv("RDTOOLS_EMAIL__APP_BASE_URL", "https://rdtools.test")
	ids := []string{}
	t.Cleanup(func() {
		for _, sql := range []string{`DELETE FROM email_outbox WHERE notification_id IN(SELECT id FROM notifications WHERE project_id=$1::uuid)`, `DELETE FROM notifications WHERE project_id=$1::uuid`, `DELETE FROM activity_logs WHERE project_id=$1::uuid`, `DELETE FROM comments WHERE entity_id=$1::uuid OR entity_id=$2::uuid`, `DELETE FROM watches WHERE entity_id IN ($1::uuid,$2::uuid)`, `DELETE FROM notification_preferences WHERE project_id=$1::uuid`, `DELETE FROM project_members WHERE project_id=$1::uuid AND user_id<>$2::uuid`} {
			var err error
			if strings.Contains(sql, "DELETE FROM project_members") {
				_, err = h.Pool.Exec(context.Background(), sql, h.ProjectID, h.UserID)
			} else if strings.Contains(sql, "$2") {
				_, err = h.Pool.Exec(context.Background(), sql, h.ProjectID, h.ItemID)
			} else {
				_, err = h.Pool.Exec(context.Background(), sql, h.ProjectID)
			}
			if err != nil {
				t.Error(err)
			}
		}
		for _, id := range ids {
			if _, err := h.Pool.Exec(context.Background(), `DELETE FROM users WHERE id=$1::uuid`, id); err != nil {
				t.Error(err)
			}
		}
	})
	seed := func(member bool) string {
		t.Helper()
		var id string
		suffix := harnessSuffix(t)
		if err := h.Pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role) VALUES(gen_random_uuid(),$1,$2,true,'member') RETURNING id::text`, "comment-"+suffix, suffix+"@example.test").Scan(&id); err != nil {
			t.Fatal(err)
		}
		ids = append(ids, id)
		if member {
			if _, err := h.Pool.Exec(ctx, `INSERT INTO project_members(id,project_id,user_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'member')`, h.ProjectID, id); err != nil {
				t.Fatal(err)
			}
		}
		return id
	}
	mentioned := seed(true)
	watcher := seed(true)
	outsider := seed(false)
	if _, err := h.Pool.Exec(ctx, `INSERT INTO watches(id,user_id,entity_type,entity_id) VALUES(gen_random_uuid(),$1::uuid,'work_item',$2::uuid)`, watcher, h.ItemID); err != nil {
		t.Fatal(err)
	}
	do := func(method, path, body string) *httptest.ResponseRecorder {
		r := httptest.NewRequest(method, path, strings.NewReader(body))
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
	count := func(sql string, args ...any) int {
		t.Helper()
		var n int
		if err := h.Pool.QueryRow(ctx, sql, args...).Scan(&n); err != nil {
			t.Fatal(err)
		}
		return n
	}
	target := "/api/v1/comments/?entity_type=work_item&entity_id=" + h.ItemID
	text := "你好 @[成员](user:" + mentioned + ") @[重复](user:" + mentioned + ") @[外部](user:" + outsider + ") @[自己](user:" + h.UserID + ")"
	body, _ := json.Marshal(map[string]any{"content": text})
	w := do("POST", target, string(body))
	expect(w, 201)
	var c commentResponse
	if err := json.Unmarshal(w.Body.Bytes(), &c); err != nil {
		t.Fatal(err)
	}
	if c.AuthorID != h.UserID || c.AuthorName == nil {
		t.Fatalf("actor: %+v", c)
	}
	if n := count(`SELECT count(*) FROM notifications WHERE project_id=$1::uuid`, h.ProjectID); n != 2 {
		t.Fatalf("notifications=%d", n)
	}
	if n := count(`SELECT count(*) FROM notifications WHERE project_id=$1::uuid AND recipient_id=$2::uuid AND mention_context='mention.added'`, h.ProjectID, mentioned); n != 1 {
		t.Fatalf("mentions=%d", n)
	}
	if n := count(`SELECT count(*) FROM watches WHERE entity_id=$1::uuid`, h.ItemID); n != 3 {
		t.Fatalf("watches=%d", n)
	}
	if n := count(`SELECT count(*) FROM email_outbox WHERE notification_id IN(SELECT id FROM notifications WHERE project_id=$1::uuid)`, h.ProjectID); n != 2 {
		t.Fatalf("outbox=%d", n)
	}
	if n := count(`SELECT count(*) FROM activity_logs a JOIN projects p ON p.id=a.project_id WHERE p.id=$1::uuid AND a.action='comment.added' AND a.project_sequence=p.event_sequence`, h.ProjectID); n != 1 {
		t.Fatalf("stream=%d", n)
	}
	expect(do("GET", target, ""), 200)
	expect(do("PATCH", "/api/v1/comments/"+c.ID, string(body)), 200)
	if n := count(`SELECT count(*) FROM notifications WHERE project_id=$1::uuid`, h.ProjectID); n != 2 {
		t.Fatalf("unchanged mentions repeated: %d", n)
	}
	update, _ := json.Marshal(map[string]string{"content": text + " @[关注者](user:" + watcher + ")"})
	expect(do("PATCH", "/api/v1/comments/"+c.ID, string(update)), 200)
	if n := count(`SELECT count(*) FROM notifications WHERE project_id=$1::uuid`, h.ProjectID); n != 3 {
		t.Fatalf("new mention=%d", n)
	}
	memberUser, err := h.Server.store.UserByID(ctx, mentioned)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := h.Server.store.MutateComment(ctx, memberUser, c.ID, "other", false, store.CommentEmailConfig{}); err == nil {
		t.Fatal("non-author edit allowed")
	}
	if _, err := h.Server.store.MutateComment(ctx, memberUser, c.ID, "", true, store.CommentEmailConfig{}); err == nil {
		t.Fatal("non-author delete allowed")
	}
	admin := memberUser
	admin.Role = "admin"
	if _, err := h.Server.store.MutateComment(ctx, admin, c.ID, "other", false, store.CommentEmailConfig{}); err == nil {
		t.Fatal("admin edited another author's comment")
	}
	external, err := h.Server.store.UserByID(ctx, outsider)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := h.Server.store.ListComments(ctx, external, "work_item", h.ItemID); err == nil {
		t.Fatal("outsider read allowed")
	}
	expect(do("POST", target, `{"content":"bad parent","parent_id":"`+h.ItemID+`"}`), 400)
	expect(do("GET", "/api/v1/comments/?entity_type=unsupported&entity_id="+h.ItemID, ""), 400)
	expect(do("GET", "/api/v1/comments/?entity_type=work_item&entity_id="+outsider, ""), 404)
	expect(do("GET", "/api/v1/comments/", ""), 422)
	expect(do("DELETE", "/api/v1/comments/bad", ""), 422)
	// Disabled watcher preferences suppress both watcher notification and email.
	if _, err := h.Pool.Exec(ctx, `INSERT INTO notification_preferences(id,user_id,project_id,event_type,enabled) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'comment.added',false)`, watcher, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	w = do("POST", target, `{"content":"reply","parent_id":"`+c.ID+`"}`)
	expect(w, 201)
	var reply commentResponse
	if err := json.Unmarshal(w.Body.Bytes(), &reply); err != nil {
		t.Fatal(err)
	}
	if n := count(`SELECT count(*) FROM notifications WHERE project_id=$1::uuid AND recipient_id=$2::uuid`, h.ProjectID, watcher); n != 2 {
		t.Fatalf("disabled watcher notified: %d", n)
	}
	expect(do("DELETE", "/api/v1/comments/"+reply.ID, ""), 204)
	if _, err := h.Server.store.MutateComment(ctx, admin, c.ID, "", true, store.CommentEmailConfig{}); err != nil {
		t.Fatal(err)
	}
	expect(do("PATCH", "/api/v1/comments/"+c.ID, `{"content":"missing"}`), 404)
}
