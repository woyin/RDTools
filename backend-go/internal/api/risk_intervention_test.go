package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strconv"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/security"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

func e15Mux(h *aiHarness) http.Handler {
	mux := h.Server.Handler()
	h.Handler = mux
	return mux
}

func e15Request(t *testing.T, h *aiHarness, token, method, path string, body any) *httptest.ResponseRecorder {
	t.Helper()
	var payload []byte
	if body != nil {
		encoded, err := json.Marshal(body)
		if err != nil {
			t.Fatal(err)
		}
		payload = encoded
	}
	r := httptest.NewRequest(method, path, strings.NewReader(string(payload)))
	if token != "" {
		r.Header.Set("Authorization", "Bearer "+token)
	}
	r.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	h.Handler.ServeHTTP(w, r)
	return w
}

func e15SeedUser(t *testing.T, h *aiHarness, projectRole string) (string, string) {
	t.Helper()
	ctx := context.Background()
	suffix := harnessSuffix(t)
	var id string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role)
		VALUES(gen_random_uuid(),$1,$2,true,'member') RETURNING id::text`,
		"e15-"+suffix, "e15-"+suffix+"@example.test").Scan(&id); err != nil {
		t.Fatal(err)
	}
	if projectRole != "" {
		if _, err := h.Pool.Exec(ctx, `INSERT INTO project_members(id,project_id,user_id,role)
			VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3)`, h.ProjectID, id, projectRole); err != nil {
			t.Fatal(err)
		}
	}
	token, err := security.IssueToken(h.Server.cfg.JWTSecret, id, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	return id, token
}

func e15SeedWaitingItem(t *testing.T, h *aiHarness, title, status string, days int, ownerID string) string {
	t.Helper()
	ctx := context.Background()
	created := time.Now().UTC().Add(-time.Duration(days) * 24 * time.Hour)
	var id string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO work_items
		(id,title,description,type,status,priority,clarification_questions,project_id,reporter_id,owner_id,created_at,updated_at)
		VALUES(gen_random_uuid(),$1,'E15 fixture','task',$2,'high','[]'::json,$3::uuid,$4::uuid,$4::uuid,$5,$5)
		RETURNING id::text`, title, status, h.ProjectID, ownerID, created).Scan(&id); err != nil {
		t.Fatal(err)
	}
	return id
}

func e15AddCleanup(t *testing.T, h *aiHarness) {
	t.Helper()
	t.Cleanup(func() {
		ctx := context.Background()
		for _, q := range []string{
			`DELETE FROM risk_alerts WHERE project_id=$1::uuid`,
			`DELETE FROM notification_preferences WHERE project_id=$1::uuid`,
			`DELETE FROM role_permissions WHERE project_id=$1::uuid`,
		} {
			_, _ = h.Pool.Exec(ctx, q, h.ProjectID)
		}
	})
}

func TestE15InterventionsScanLifecyclePG(t *testing.T) {
	h := testingIsolatedHarness(t)
	e15AddCleanup(t, h)
	ctx := context.Background()
	e15Mux(h)

	memberID, memberToken := e15SeedUser(t, h, "member")
	waitingID := e15SeedWaitingItem(t, h, "E15 等待超时严重事项", "in_progress", 10, memberID)
	base := "/api/v1/ai-governance/projects/" + h.ProjectID

	// dry_run plans work without writing any rows or config.
	w := e15Request(t, h, h.Token, http.MethodPost, base+"/interventions/scan", map[string]any{
		"dry_run": true, "auto_scan_enabled": true, "interval_minutes": 30,
	})
	customFieldsStatus(t, w, http.StatusOK)
	var dry store.RiskInterventionScanResult
	if err := json.Unmarshal(w.Body.Bytes(), &dry); err != nil {
		t.Fatal(err)
	}
	if !dry.DryRun || dry.Created < 1 {
		t.Fatalf("dry run result=%+v", dry)
	}
	var alerts, notifications int
	_ = h.Pool.QueryRow(ctx, `SELECT count(*) FROM risk_alerts WHERE project_id=$1::uuid`, h.ProjectID).Scan(&alerts)
	_ = h.Pool.QueryRow(ctx, `SELECT count(*) FROM notifications WHERE project_id=$1::uuid`, h.ProjectID).Scan(&notifications)
	var enabled string
	_ = h.Pool.QueryRow(ctx, `SELECT COALESCE(ai_settings->'risk_intervention'->>'enabled','false') FROM projects WHERE id=$1::uuid`, h.ProjectID).Scan(&enabled)
	if alerts != 0 || notifications != 0 || enabled == "true" {
		t.Fatalf("dry run wrote state: alerts=%d notifications=%d enabled=%s", alerts, notifications, enabled)
	}

	// Real scan creates the intervention and notifies responsible plus owner escalation.
	w = e15Request(t, h, h.Token, http.MethodPost, base+"/interventions/scan", map[string]any{
		"auto_scan_enabled": true, "interval_minutes": 30,
	})
	customFieldsStatus(t, w, http.StatusOK)
	var first store.RiskInterventionScanResult
	if err := json.Unmarshal(w.Body.Bytes(), &first); err != nil {
		t.Fatal(err)
	}
	if first.Created != 1 || first.Notifications < 1 || first.Escalations < 1 {
		t.Fatalf("first scan=%+v", first)
	}
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM notifications WHERE project_id=$1::uuid AND recipient_id=$2::uuid AND mention_context=$3`,
		h.ProjectID, memberID, store.RiskInterventionReminderEvent).Scan(&notifications); err != nil {
		t.Fatal(err)
	}
	if notifications != 1 {
		t.Fatalf("reminder notifications=%d", notifications)
	}
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM notifications WHERE project_id=$1::uuid AND recipient_id=$2::uuid AND mention_context=$3`,
		h.ProjectID, h.UserID, store.RiskInterventionEscalationEvent).Scan(&notifications); err != nil {
		t.Fatal(err)
	}
	if notifications != 1 {
		t.Fatalf("escalation notifications=%d", notifications)
	}
	var outbox int
	_ = h.Pool.QueryRow(ctx, `SELECT count(*) FROM email_outbox`).Scan(&outbox)
	if outbox != 0 {
		t.Fatalf("external email outbox rows=%d", outbox)
	}

	// Concurrent scans must not duplicate interventions or notifications.
	beforeAlerts, beforeNotifs := 0, 0
	_ = h.Pool.QueryRow(ctx, `SELECT count(*) FROM risk_alerts WHERE project_id=$1::uuid`, h.ProjectID).Scan(&beforeAlerts)
	_ = h.Pool.QueryRow(ctx, `SELECT count(*) FROM notifications WHERE project_id=$1::uuid`, h.ProjectID).Scan(&beforeNotifs)
	var wg sync.WaitGroup
	for i := 0; i < 2; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			_ = e15Request(t, h, h.Token, http.MethodPost, base+"/interventions/scan", map[string]any{})
		}()
	}
	wg.Wait()
	var afterAlerts, distinct int
	_ = h.Pool.QueryRow(ctx, `SELECT count(*), count(DISTINCT evidence::jsonb->>'fingerprint') FROM risk_alerts WHERE project_id=$1::uuid AND risk_type LIKE 'flow_intervention_%'`, h.ProjectID).Scan(&afterAlerts, &distinct)
	var afterNotifs int
	_ = h.Pool.QueryRow(ctx, `SELECT count(*) FROM notifications WHERE project_id=$1::uuid`, h.ProjectID).Scan(&afterNotifs)
	if afterAlerts != beforeAlerts || afterAlerts != distinct || afterNotifs != beforeNotifs {
		t.Fatalf("concurrent dedupe failed alerts=%d/%d distinct=%d notifs=%d/%d", beforeAlerts, afterAlerts, distinct, beforeNotifs, afterNotifs)
	}

	// List returns the bound intervention for the visible project only.
	w = e15Request(t, h, h.Token, http.MethodGet, base+"/interventions", nil)
	customFieldsStatus(t, w, http.StatusOK)
	var list []store.RiskIntervention
	if err := json.Unmarshal(w.Body.Bytes(), &list); err != nil {
		t.Fatal(err)
	}
	if len(list) != 1 || list[0].WorkItemID != waitingID || list[0].State != "escalated" {
		t.Fatalf("list=%+v", list)
	}
	riskID := list[0].ID
	if riskID == "" || list[0].RetrospectiveWorkItemID != nil {
		t.Fatalf("risk id=%q retrospective=%v", riskID, list[0].RetrospectiveWorkItemID)
	}

	// Recovery is tracked with an outcome and does not create new alerts.
	if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET status='done',updated_at=now() WHERE id=$1::uuid`, waitingID); err != nil {
		t.Fatal(err)
	}
	w = e15Request(t, h, h.Token, http.MethodPost, base+"/interventions/scan", map[string]any{})
	customFieldsStatus(t, w, http.StatusOK)
	var recovered store.RiskInterventionScanResult
	if err := json.Unmarshal(w.Body.Bytes(), &recovered); err != nil {
		t.Fatal(err)
	}
	if recovered.Recovered != 1 {
		t.Fatalf("recovered scan=%+v", recovered)
	}
	w = e15Request(t, h, h.Token, http.MethodGet, base+"/interventions", nil)
	customFieldsStatus(t, w, http.StatusOK)
	if err := json.Unmarshal(w.Body.Bytes(), &list); err != nil {
		t.Fatal(err)
	}
	if len(list) != 1 || list[0].State != "recovered" || list[0].Outcome == "" || list[0].RecoveredAt == nil {
		t.Fatalf("recovered list=%+v", list)
	}
	w = e15Request(t, h, h.Token, http.MethodPost, base+"/interventions/scan", map[string]any{})
	customFieldsStatus(t, w, http.StatusOK)
	if err := json.Unmarshal(w.Body.Bytes(), &recovered); err != nil {
		t.Fatal(err)
	}
	if recovered.Recovered != 0 || recovered.Created != 0 {
		t.Fatalf("repeat recovery scan=%+v", recovered)
	}

	// Retrospective work item is created once and bound.
	retroPath := base + "/interventions/" + riskID + "/retrospective"
	w = e15Request(t, h, memberToken, http.MethodPost, retroPath, map[string]any{"title": "E15 复盘事项"})
	customFieldsStatus(t, w, http.StatusCreated)
	var retro store.RiskInterventionRetrospectiveResult
	if err := json.Unmarshal(w.Body.Bytes(), &retro); err != nil {
		t.Fatal(err)
	}
	if !retro.Created || retro.WorkItemID == "" {
		t.Fatalf("retrospective=%+v", retro)
	}
	var retroProject, retroTitle string
	if err := h.Pool.QueryRow(ctx, `SELECT project_id::text,title FROM work_items WHERE id=$1::uuid`, retro.WorkItemID).Scan(&retroProject, &retroTitle); err != nil {
		t.Fatal(err)
	}
	if retroProject != h.ProjectID || retroTitle != "E15 复盘事项" {
		t.Fatalf("retro item project=%s title=%s", retroProject, retroTitle)
	}
	w = e15Request(t, h, memberToken, http.MethodPost, retroPath, map[string]any{"title": "E15 复盘事项"})
	customFieldsStatus(t, w, http.StatusOK)
	var again store.RiskInterventionRetrospectiveResult
	if err := json.Unmarshal(w.Body.Bytes(), &again); err != nil {
		t.Fatal(err)
	}
	if again.Created || again.WorkItemID != retro.WorkItemID {
		t.Fatalf("duplicate retrospective=%+v first=%+v", again, retro)
	}
	var retroCount int
	_ = h.Pool.QueryRow(ctx, `SELECT count(*) FROM work_items WHERE project_id=$1::uuid AND title=$2`, h.ProjectID, "E15 复盘事项").Scan(&retroCount)
	if retroCount != 1 {
		t.Fatalf("retrospective item count=%d", retroCount)
	}
	w = e15Request(t, h, h.Token, http.MethodGet, base+"/interventions", nil)
	customFieldsStatus(t, w, http.StatusOK)
	_ = json.Unmarshal(w.Body.Bytes(), &list)
	if len(list) != 1 || list[0].RetrospectiveWorkItemID == nil || *list[0].RetrospectiveWorkItemID != retro.WorkItemID {
		t.Fatalf("bound retrospective=%+v", list)
	}

	// Validation, permissions and project isolation.
	viewerID, viewerToken := e15SeedUser(t, h, "viewer")
	_ = viewerID
	customFieldsStatus(t, e15Request(t, h, viewerToken, http.MethodPost, base+"/interventions/scan", map[string]any{}), http.StatusForbidden)
	_, outsiderToken := e15SeedUser(t, h, "")
	customFieldsStatus(t, e15Request(t, h, outsiderToken, http.MethodGet, base+"/interventions", nil), http.StatusForbidden)
	_, member2Token := e15SeedUser(t, h, "member")
	if _, err := h.Pool.Exec(ctx, `INSERT INTO role_permissions(id,project_id,role,resource,action,allowed)
		VALUES(gen_random_uuid(),$1::uuid,'member','work_items','create',false)`, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	customFieldsStatus(t, e15Request(t, h, member2Token, http.MethodPost, base+"/interventions/"+riskID+"/retrospective", map[string]any{"title": "应拒绝"}), http.StatusForbidden)
	customFieldsStatus(t, e15Request(t, h, h.Token, http.MethodPost, base+"/interventions/not-a-uuid/retrospective", nil), http.StatusUnprocessableEntity)
	customFieldsStatus(t, e15Request(t, h, h.Token, http.MethodPost, base+"/interventions/"+waitingID+"/retrospective", nil), http.StatusNotFound)
	customFieldsStatus(t, e15Request(t, h, "", http.MethodPost, base+"/interventions/scan", map[string]any{}), http.StatusUnauthorized)

	// Other project interventions never leak into this project's list.
	var otherProject string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO projects(id,name,key,status,owner_id)
		VALUES(gen_random_uuid(),'E15 Other','E15O','active',$1::uuid) RETURNING id::text`, h.UserID).Scan(&otherProject); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		_, _ = h.Pool.Exec(context.Background(), `DELETE FROM risk_alerts WHERE project_id=$1::uuid`, otherProject)
		_, _ = h.Pool.Exec(context.Background(), `DELETE FROM project_members WHERE project_id=$1::uuid`, otherProject)
		_, _ = h.Pool.Exec(context.Background(), `DELETE FROM projects WHERE id=$1::uuid`, otherProject)
	})
	if _, err := h.Pool.Exec(ctx, `INSERT INTO risk_alerts(id,project_id,risk_type,severity,title,description,evidence,status)
		VALUES(gen_random_uuid(),$1::uuid,'flow_intervention_waiting','high','other','other','{"fingerprint":"other"}','active')`, otherProject); err != nil {
		t.Fatal(err)
	}
	w = e15Request(t, h, h.Token, http.MethodGet, base+"/interventions", nil)
	customFieldsStatus(t, w, http.StatusOK)
	if strings.Contains(w.Body.String(), "other") || strings.Contains(w.Body.String(), otherProject) {
		t.Fatalf("cross-project leak: %s", w.Body.String())
	}
}

func TestE15PreferencesAndScheduledPG(t *testing.T) {
	h := testingIsolatedHarness(t)
	e15AddCleanup(t, h)
	ctx := context.Background()
	e15Mux(h)

	memberID, _ := e15SeedUser(t, h, "member")
	_, outsiderToken := e15SeedUser(t, h, "")
	_ = outsiderToken
	outsiderID, _ := e15SeedUser(t, h, "")
	_ = e15SeedWaitingItem(t, h, "E15 偏好关闭提醒事项", "in_progress", 10, memberID)
	_ = e15SeedWaitingItem(t, h, "E15 无权限负责人事项", "in_progress", 4, outsiderID)
	if _, err := h.Pool.Exec(ctx, `INSERT INTO notification_preferences(id,user_id,event_type,channels,project_id,enabled)
		VALUES(gen_random_uuid(),$1::uuid,$2,'in_app',$3::uuid,false)`,
		memberID, store.RiskInterventionReminderEvent, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	base := "/api/v1/ai-governance/projects/" + h.ProjectID
	w := e15Request(t, h, h.Token, http.MethodPost, base+"/interventions/scan", map[string]any{
		"auto_scan_enabled": true, "interval_minutes": 30,
	})
	customFieldsStatus(t, w, http.StatusOK)
	var result store.RiskInterventionScanResult
	if err := json.Unmarshal(w.Body.Bytes(), &result); err != nil {
		t.Fatal(err)
	}
	if result.Created < 2 {
		t.Fatalf("scan=%+v", result)
	}
	var memberNotifs, outsiderNotifs, ownerNotifs int
	_ = h.Pool.QueryRow(ctx, `SELECT count(*) FROM notifications WHERE project_id=$1::uuid AND recipient_id=$2::uuid`, h.ProjectID, memberID).Scan(&memberNotifs)
	_ = h.Pool.QueryRow(ctx, `SELECT count(*) FROM notifications WHERE project_id=$1::uuid AND recipient_id=$2::uuid`, h.ProjectID, outsiderID).Scan(&outsiderNotifs)
	_ = h.Pool.QueryRow(ctx, `SELECT count(*) FROM notifications WHERE project_id=$1::uuid AND recipient_id=$2::uuid AND mention_context=$3`,
		h.ProjectID, h.UserID, store.RiskInterventionEscalationEvent).Scan(&ownerNotifs)
	if memberNotifs != 0 || outsiderNotifs != 0 || ownerNotifs != 1 {
		t.Fatalf("preference/permission notifications member=%d outsider=%d owner=%d", memberNotifs, outsiderNotifs, ownerNotifs)
	}

	// Scheduled store entry only scans explicitly enabled projects that are due.
	future := time.Now().UTC().Add(2 * time.Hour)
	sched, err := h.Server.store.RunScheduledRiskInterventions(ctx, future)
	if err != nil {
		t.Fatal(err)
	}
	if sched.ScannedProjects != 1 {
		t.Fatalf("scheduled=%+v", sched)
	}
	again, err := h.Server.store.RunScheduledRiskInterventions(ctx, future)
	if err != nil {
		t.Fatal(err)
	}
	if again.ScannedProjects != 0 || again.SkippedProjects != 1 {
		t.Fatalf("scheduled repeat=%+v", again)
	}
}
func TestE15ConfigSchedulerGuardsPG(t *testing.T) {
	h := testingIsolatedHarness(t)
	e15AddCleanup(t, h)
	ctx := context.Background()
	e15Mux(h)
	memberID, memberToken := e15SeedUser(t, h, "member")
	_, viewerToken := e15SeedUser(t, h, "viewer")
	_, outsiderToken := e15SeedUser(t, h, "")
	_ = e15SeedWaitingItem(t, h, "E15 定时权限事项", "in_progress", 10, memberID)
	base := "/api/v1/ai-governance/projects/" + h.ProjectID

	customFieldsStatus(t, e15Request(t, h, viewerToken, http.MethodPut, base+"/interventions/config", map[string]any{"enabled": true, "interval_minutes": 15}), http.StatusForbidden)
	customFieldsStatus(t, e15Request(t, h, outsiderToken, http.MethodGet, base+"/interventions/config", nil), http.StatusForbidden)

	w := e15Request(t, h, memberToken, http.MethodPut, base+"/interventions/config", map[string]any{"enabled": true, "interval_minutes": 15})
	customFieldsStatus(t, w, http.StatusOK)
	var cfg store.RiskInterventionAutoScanConfig
	if err := json.Unmarshal(w.Body.Bytes(), &cfg); err != nil {
		t.Fatal(err)
	}
	if !cfg.Enabled || cfg.IntervalMinutes != 15 || cfg.UpdatedBy == nil || *cfg.UpdatedBy != memberID || cfg.LastScanAt != nil {
		t.Fatalf("config=%+v", cfg)
	}
	settings := "/api/v1/projects/" + h.ProjectID + "/ai-settings"
	customFieldsStatus(t, e15Request(t, h, h.Token, http.MethodPut, settings, map[string]any{"enabled_features": map[string]bool{"assistant": false}}), http.StatusOK)
	cfg = store.RiskInterventionAutoScanConfig{}
	var alerts int
	_ = h.Pool.QueryRow(ctx, `SELECT count(*) FROM risk_alerts WHERE project_id=$1::uuid`, h.ProjectID).Scan(&alerts)
	if alerts != 0 {
		t.Fatalf("config write triggered scan alerts=%d", alerts)
	}
	w = e15Request(t, h, viewerToken, http.MethodGet, base+"/interventions/config", nil)
	customFieldsStatus(t, w, http.StatusOK)
	if err := json.Unmarshal(w.Body.Bytes(), &cfg); err != nil || !cfg.Enabled || cfg.IntervalMinutes != 15 {
		t.Fatalf("get config=%+v err=%v", cfg, err)
	}
	customFieldsStatus(t, e15Request(t, h, memberToken, http.MethodPut, base+"/interventions/config", map[string]any{"enabled": true, "interval_minutes": 0}), http.StatusUnprocessableEntity)

	future := time.Now().UTC().Add(2 * time.Hour)
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET is_active=false WHERE id=$1::uuid`, memberID); err != nil {
		t.Fatal(err)
	}
	sched, err := h.Server.store.RunScheduledRiskInterventions(ctx, future)
	if err != nil {
		t.Fatal(err)
	}
	if sched.ScannedProjects != 0 || sched.SkippedProjects < 1 {
		t.Fatalf("inactive enabler scheduled=%+v", sched)
	}
	_ = h.Pool.QueryRow(ctx, `SELECT count(*) FROM risk_alerts WHERE project_id=$1::uuid`, h.ProjectID).Scan(&alerts)
	if alerts != 0 {
		t.Fatalf("inactive enabler created alerts=%d", alerts)
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET is_active=true WHERE id=$1::uuid`, memberID); err != nil {
		t.Fatal(err)
	}
	sched, err = h.Server.store.RunScheduledRiskInterventions(ctx, future)
	if err != nil {
		t.Fatal(err)
	}
	if sched.ScannedProjects != 1 {
		t.Fatalf("active enabler scheduled=%+v", sched)
	}
	_ = h.Pool.QueryRow(ctx, `SELECT count(*) FROM risk_alerts WHERE project_id=$1::uuid`, h.ProjectID).Scan(&alerts)
	if alerts == 0 {
		t.Fatal("active enabler scan created no alerts")
	}

	if _, err := h.Pool.Exec(ctx, `UPDATE project_members SET role='viewer' WHERE project_id=$1::uuid AND user_id=$2::uuid`, h.ProjectID, memberID); err != nil {
		t.Fatal(err)
	}
	next := future.Add(time.Hour)
	sched, err = h.Server.store.RunScheduledRiskInterventions(ctx, next)
	if err != nil {
		t.Fatal(err)
	}
	if sched.ScannedProjects != 0 || sched.SkippedProjects < 1 {
		t.Fatalf("permission loss scheduled=%+v", sched)
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE project_members SET role='member' WHERE project_id=$1::uuid AND user_id=$2::uuid`, h.ProjectID, memberID); err != nil {
		t.Fatal(err)
	}

	beforeAlerts := 0
	_ = h.Pool.QueryRow(ctx, `SELECT count(*) FROM risk_alerts WHERE project_id=$1::uuid`, h.ProjectID).Scan(&beforeAlerts)
	var wg sync.WaitGroup
	scanned := make(chan int, 2)
	for i := 0; i < 2; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			res, runErr := h.Server.store.RunScheduledRiskInterventions(ctx, next.Add(time.Hour))
			if runErr != nil {
				t.Errorf("concurrent scheduled: %v", runErr)
				return
			}
			scanned <- res.ScannedProjects
		}()
	}
	wg.Wait()
	close(scanned)
	totalScanned := 0
	for n := range scanned {
		totalScanned += n
	}
	if totalScanned != 1 {
		t.Fatalf("concurrent scheduled scanned=%d", totalScanned)
	}
	afterAlerts := 0
	_ = h.Pool.QueryRow(ctx, `SELECT count(*) FROM risk_alerts WHERE project_id=$1::uuid`, h.ProjectID).Scan(&afterAlerts)
	if afterAlerts != beforeAlerts {
		t.Fatalf("concurrent scheduled alerts=%d/%d", beforeAlerts, afterAlerts)
	}

	// Disable base project then prove >200 due projects are not starved.
	w = e15Request(t, h, memberToken, http.MethodPut, base+"/interventions/config", map[string]any{"enabled": false, "interval_minutes": 15})
	customFieldsStatus(t, w, http.StatusOK)
	const extraProjects = 205
	t.Cleanup(func() {
		_, _ = h.Pool.Exec(context.Background(), `DELETE FROM projects WHERE key LIKE 'E15S%'`)
	})
	rawCfg := `{"risk_intervention":{"enabled":true,"interval_minutes":60,"updated_by":"` + h.UserID + `"}}`
	for i := 0; i < extraProjects; i++ {
		if _, err := h.Pool.Exec(ctx, `INSERT INTO projects(id,name,key,status,owner_id,ai_settings)
			VALUES(gen_random_uuid(),$1,$2,'active',$3::uuid,$4::json)`,
			"E15 Starve "+strconv.Itoa(i), "E15S"+strconv.Itoa(i), h.UserID, rawCfg); err != nil {
			t.Fatal(err)
		}
	}
	sched, err = h.Server.store.RunScheduledRiskInterventions(ctx, time.Now().UTC().Add(3*time.Hour))
	if err != nil {
		t.Fatal(err)
	}
	if sched.ScannedProjects != extraProjects {
		t.Fatalf("starvation scheduled scanned=%d want=%d", sched.ScannedProjects, extraProjects)
	}
}

func TestE15TruncatedDiagnosisKeepsOmittedRiskPG(t *testing.T) {
	h := testingIsolatedHarness(t)
	e15AddCleanup(t, h)
	ctx := context.Background()
	e15Mux(h)
	memberID, memberToken := e15SeedUser(t, h, "member")
	ids := make([]string, 0, 22)
	for i := 0; i < 22; i++ {
		ids = append(ids, e15SeedWaitingItem(t, h, "E15 截断事项 "+strconv.Itoa(i), "in_progress", 40-i, memberID))
	}
	base := "/api/v1/ai-governance/projects/" + h.ProjectID
	w := e15Request(t, h, memberToken, http.MethodPost, base+"/interventions/scan", map[string]any{})
	customFieldsStatus(t, w, http.StatusOK)
	var first store.RiskInterventionScanResult
	if err := json.Unmarshal(w.Body.Bytes(), &first); err != nil {
		t.Fatal(err)
	}
	if len(first.Findings) != 20 {
		t.Fatalf("truncated findings=%d", len(first.Findings))
	}
	seen := map[string]bool{}
	for _, item := range first.Findings {
		seen[item.WorkItemID] = true
	}
	omitted := ""
	for _, id := range ids {
		if !seen[id] {
			omitted = id
			break
		}
	}
	if omitted == "" {
		t.Fatal("expected an omitted waiting item")
	}
	now := time.Now().UTC()
	evidence, _ := json.Marshal(map[string]any{
		"version": 1, "fingerprint": "waiting:" + omitted, "kind": "waiting",
		"work_item_id": omitted, "work_item_title": "omitted", "severity": "critical",
		"reasons": []string{"x"}, "state": "open", "detected_at": now, "last_seen_at": now,
		"notified_recipients": []string{}, "escalated_recipients": []string{}, "scan_count": 1,
	})
	var riskID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO risk_alerts(id,project_id,risk_type,severity,title,description,evidence,status)
		VALUES(gen_random_uuid(),$1::uuid,'flow_intervention_waiting','high','omitted','omitted',$2,'active')
		RETURNING id::text`, h.ProjectID, string(evidence)).Scan(&riskID); err != nil {
		t.Fatal(err)
	}
	w = e15Request(t, h, memberToken, http.MethodPost, base+"/interventions/scan", map[string]any{})
	customFieldsStatus(t, w, http.StatusOK)
	var second store.RiskInterventionScanResult
	if err := json.Unmarshal(w.Body.Bytes(), &second); err != nil {
		t.Fatal(err)
	}
	if second.Recovered != 0 {
		t.Fatalf("truncated scan recovered=%d", second.Recovered)
	}
	var status string
	if err := h.Pool.QueryRow(ctx, `SELECT status FROM risk_alerts WHERE id=$1::uuid`, riskID).Scan(&status); err != nil {
		t.Fatal(err)
	}
	if status != "active" {
		t.Fatalf("omitted risk status=%s", status)
	}
}
