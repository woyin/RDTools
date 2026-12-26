package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

func TestStageE09PG(t *testing.T) {
	h := testingIsolatedHarness(t)
	ctx := context.Background()

	handler := h.Server.Handler()

	do := func(path string) *httptest.ResponseRecorder {
		r := httptest.NewRequest(http.MethodGet, path, nil)
		r.Header.Set("Authorization", "Bearer "+h.Token)
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		return w
	}

	insertItem := func(projectID, title, status string, created time.Time) string {
		t.Helper()
		var id string
		if err := h.Pool.QueryRow(ctx, `INSERT INTO work_items
			(id, title, type, status, priority, clarification_questions, project_id, reporter_id, created_at, updated_at)
			VALUES (gen_random_uuid(), $1, 'task', $2, 'high', '[]'::json, $3::uuid, $4::uuid, $5, $5)
			RETURNING id::text`, title, status, projectID, h.UserID, created).Scan(&id); err != nil {
			t.Fatalf("seed work item %s: %v", title, err)
		}
		return id
	}
	insertAudit := func(itemID, from, to string, at time.Time) {
		t.Helper()
		changes, err := json.Marshal(map[string]any{"from_status": from, "to_status": to, "changed_fields": []string{"status"}})
		if err != nil {
			t.Fatal(err)
		}
		if _, err := h.Pool.Exec(ctx, `INSERT INTO audit_logs (id, user_id, action, entity_type, entity_id, changes, created_at)
			VALUES (gen_random_uuid(), $1::uuid, 'work_item.status_change', 'work_item', $2, $3, $4)`,
			h.UserID, itemID, string(changes), at); err != nil {
			t.Fatalf("seed audit %s: %v", itemID, err)
		}
	}

	now := time.Now().UTC()
	old := now.Add(-12 * 24 * time.Hour)

	waitingID := insertItem(h.ProjectID, "E09 等待超时事项", "in_progress", old)
	insertAudit(waitingID, "ready_for_planning", "in_progress", now.Add(-8*24*time.Hour))

	repeatedID := insertItem(h.ProjectID, "E09 反复流转事项", "in_progress", now.Add(-2*24*time.Hour))
	for i, pair := range [][2]string{
		{"needs_review", "in_progress"},
		{"in_progress", "needs_review"},
		{"needs_review", "in_progress"},
		{"in_progress", "needs_review"},
		{"needs_review", "in_progress"},
	} {
		insertAudit(repeatedID, pair[0], pair[1], now.Add(-time.Duration(i+1)*time.Hour))
	}

	reworkID := insertItem(h.ProjectID, "E09 异常返工事项", "in_progress", now.Add(-3*24*time.Hour))
	insertAudit(reworkID, "done", "in_progress", now.Add(-2*24*time.Hour))
	insertAudit(reworkID, "needs_validation", "in_progress", now.Add(-24*time.Hour))

	backlogIDs := []string{}
	for i := 0; i < 11; i++ {
		id := insertItem(h.ProjectID, "E09 积压事项", "needs_triage", old.Add(time.Duration(i)*time.Minute))
		backlogIDs = append(backlogIDs, id)
	}

	archivedID := insertItem(h.ProjectID, "E09 归档事项", "archived", old)
	insertAudit(archivedID, "done", "in_progress", now.Add(-24*time.Hour))

	// Cross-project isolation: an item in another project must never leak.
	var otherProjectID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO projects (id, name, key, status, owner_id)
		VALUES (gen_random_uuid(), $1, $2, 'active', $3::uuid) RETURNING id::text`,
		"E09 Other Project", "E09O"+strings.ToUpper(harnessSuffix(t)[:4]), h.UserID).Scan(&otherProjectID); err != nil {
		t.Fatalf("seed other project: %v", err)
	}
	t.Cleanup(func() {
		cleanup := context.Background()
		_, _ = h.Pool.Exec(cleanup, `DELETE FROM audit_logs WHERE entity_id IN (SELECT id::text FROM work_items WHERE project_id=$1::uuid)`, otherProjectID)
		_, _ = h.Pool.Exec(cleanup, `DELETE FROM work_items WHERE project_id=$1::uuid`, otherProjectID)
		_, _ = h.Pool.Exec(cleanup, `DELETE FROM project_members WHERE project_id=$1::uuid`, otherProjectID)
		_, _ = h.Pool.Exec(cleanup, `DELETE FROM projects WHERE id=$1::uuid`, otherProjectID)
	})
	otherItemID := insertItem(otherProjectID, "E09 跨项目泄漏事项", "in_progress", old)
	insertAudit(otherItemID, "done", "in_progress", now.Add(-24*time.Hour))

	w := do("/api/v1/ai-governance/projects/" + h.ProjectID + "/flow-diagnosis")
	if w.Code != http.StatusOK {
		t.Fatalf("flow-diagnosis: %d %s", w.Code, w.Body.String())
	}
	var result store.FlowDiagnosisResult
	if err := json.Unmarshal(w.Body.Bytes(), &result); err != nil {
		t.Fatalf("decode response: %v body=%s", err, w.Body.String())
	}
	if result.ProjectID != h.ProjectID {
		t.Fatalf("project_id mismatch: %s", result.ProjectID)
	}
	if result.Summary.WaitingItems < 1 || result.Summary.BacklogItems < 11 ||
		result.Summary.RepeatedTransitionItems < 1 || result.Summary.AbnormalReworkItems < 1 {
		t.Fatalf("unexpected summary: %+v", result.Summary)
	}
	if result.Thresholds.WaitingWarnDays == 0 || result.Thresholds.BacklogWarnCount == 0 {
		t.Fatalf("thresholds missing: %+v", result.Thresholds)
	}
	if len(result.Recommendations) == 0 {
		t.Fatal("expected recommendations")
	}

	byKind := map[string]store.FlowDiagnosisCategory{}
	for _, category := range result.Diagnoses {
		byKind[category.Kind] = category
		if len(category.Items) > result.Limits.MaxItemsPerDiagnosis {
			t.Fatalf("category %s exceeded item limit: %d", category.Kind, len(category.Items))
		}
	}
	findItem := func(kind, id string) (store.FlowDiagnosisItem, bool) {
		for _, item := range byKind[kind].Items {
			if item.WorkItemID == id {
				return item, true
			}
		}
		return store.FlowDiagnosisItem{}, false
	}
	if _, ok := findItem("waiting", waitingID); !ok {
		t.Fatalf("waiting item missing: %+v", byKind["waiting"])
	}
	if _, ok := findItem("repeated_transition", repeatedID); !ok {
		t.Fatalf("repeated item missing: %+v", byKind["repeated_transition"])
	}
	reworkItem, ok := findItem("abnormal_rework", reworkID)
	if !ok {
		t.Fatalf("rework item missing: %+v", byKind["abnormal_rework"])
	}
	if reworkItem.ReworkCount < 2 || reworkItem.ProjectID != h.ProjectID {
		t.Fatalf("rework evidence mismatch: %+v", reworkItem)
	}
	backlogSeen := map[string]bool{}
	for _, item := range byKind["backlog"].Items {
		backlogSeen[item.WorkItemID] = true
	}
	foundBacklog := false
	for _, id := range backlogIDs {
		if backlogSeen[id] {
			foundBacklog = true
			break
		}
	}
	if !foundBacklog {
		t.Fatalf("expected locatable backlog items, got %+v", byKind["backlog"].Items)
	}

	body := w.Body.String()
	for _, forbidden := range []string{archivedID, otherItemID, "E09 归档事项", "E09 跨项目泄漏事项"} {
		if strings.Contains(body, forbidden) {
			t.Fatalf("response leaked excluded item %q", forbidden)
		}
	}

	if denied := do("/api/v1/ai-governance/projects/not-a-uuid/flow-diagnosis"); denied.Code != http.StatusUnprocessableEntity {
		t.Fatalf("invalid project id: %d %s", denied.Code, denied.Body.String())
	}
	unauth := httptest.NewRequest(http.MethodGet, "/api/v1/ai-governance/projects/"+h.ProjectID+"/flow-diagnosis", nil)
	unauthW := httptest.NewRecorder()
	handler.ServeHTTP(unauthW, unauth)
	if unauthW.Code != http.StatusUnauthorized {
		t.Fatalf("unauthenticated: %d %s", unauthW.Code, unauthW.Body.String())
	}
}
