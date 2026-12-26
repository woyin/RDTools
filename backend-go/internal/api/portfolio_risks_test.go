package api

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

func TestStageE07PG(t *testing.T) {
	h := testingIsolatedHarness(t)
	ctx := context.Background()
	pool := h.Pool
	userID := h.UserID
	visibleProject := h.ProjectID
	visibleItem := h.ItemID

	var otherID, hiddenProject, teamID, archivedProject, archivedTeam string
	var err error
	if err = pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role)
		VALUES(gen_random_uuid(),'e07-other','e07-other@example.test',true,'member') RETURNING id::text`).Scan(&otherID); err != nil {
		t.Fatal(err)
	}
	if err = pool.QueryRow(ctx, `INSERT INTO projects(id,key,name,status,owner_id)
		VALUES(gen_random_uuid(),'E07H','E07 Hidden','active',$1::uuid) RETURNING id::text`, otherID).Scan(&hiddenProject); err != nil {
		t.Fatal(err)
	}
	if err = pool.QueryRow(ctx, `INSERT INTO teams(id,key,name,status)
		VALUES(gen_random_uuid(),'E07T','E07 Team','active') RETURNING id::text`).Scan(&teamID); err != nil {
		t.Fatal(err)
	}
	if _, err = pool.Exec(ctx, `INSERT INTO team_members(id,team_id,user_id,role)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'member')`, teamID, userID); err != nil {
		t.Fatal(err)
	}
	if err = pool.QueryRow(ctx, `INSERT INTO projects(id,key,name,status,owner_id)
		VALUES(gen_random_uuid(),'E07A','E07 Archived','archived',$1::uuid) RETURNING id::text`, userID).Scan(&archivedProject); err != nil {
		t.Fatal(err)
	}
	if err = pool.QueryRow(ctx, `INSERT INTO teams(id,key,name,status)
		VALUES(gen_random_uuid(),'E07AT','E07 Archived Team','archived') RETURNING id::text`).Scan(&archivedTeam); err != nil {
		t.Fatal(err)
	}
	if _, err = pool.Exec(ctx, `INSERT INTO team_members(id,team_id,user_id,role)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'member')`, archivedTeam, userID); err != nil {
		t.Fatal(err)
	}
	if _, err = pool.Exec(ctx, `INSERT INTO risk_alerts(id,project_id,risk_type,severity,title,description,evidence,status)
		VALUES(gen_random_uuid(),$1::uuid,'schedule','critical','E07 archived risk','desc','{}','active')`, archivedProject); err != nil {
		t.Fatal(err)
	}

	var boardID, columnID, hiddenItem, teamItem string
	if err = pool.QueryRow(ctx, `INSERT INTO kanban_boards(id,project_id,name,description,board_type,is_active,
		show_cycle_time,show_lead_time,show_throughput,show_cfd)
		VALUES(gen_random_uuid(),$1::uuid,'E07 Board','','project',true,true,true,true,true) RETURNING id::text`, visibleProject).Scan(&boardID); err != nil {
		t.Fatal(err)
	}
	if err = pool.QueryRow(ctx, `INSERT INTO kanban_columns(id,board_id,name,status_key,statuses,wip_limit,sort_order,is_done_column,is_blocked_column)
		VALUES(gen_random_uuid(),$1::uuid,'In Progress','in_progress','["in_progress"]'::json,1,1,false,false) RETURNING id::text`, boardID).Scan(&columnID); err != nil {
		t.Fatal(err)
	}
	_ = columnID
	for i := 0; i < 2; i++ {
		var id string
		if err = pool.QueryRow(ctx, `INSERT INTO work_items(id,project_id,title,type,status,priority,reporter_id,clarification_questions)
			VALUES(gen_random_uuid(),$1::uuid,$2,'task','in_progress','high',$3::uuid,'[]'::json) RETURNING id::text`,
			visibleProject, "E07 visible WIP", userID).Scan(&id); err != nil {
			t.Fatal(err)
		}
		if visibleItem == "" {
			visibleItem = id
		}
	}
	if err = pool.QueryRow(ctx, `INSERT INTO work_items(id,project_id,title,type,status,priority,reporter_id,clarification_questions)
		VALUES(gen_random_uuid(),$1::uuid,'E07 hidden WIP','task','in_progress','high',$2::uuid,'[]'::json) RETURNING id::text`,
		hiddenProject, otherID).Scan(&hiddenItem); err != nil {
		t.Fatal(err)
	}
	if err = pool.QueryRow(ctx, `INSERT INTO work_items(id,team_id,title,type,status,priority,reporter_id,clarification_questions)
		VALUES(gen_random_uuid(),$1::uuid,'E07 team WIP','task','in_progress','medium',$2::uuid,'[]'::json) RETURNING id::text`,
		teamID, userID).Scan(&teamItem); err != nil {
		t.Fatal(err)
	}
	_ = hiddenItem
	_ = teamItem

	if _, err = pool.Exec(ctx, `INSERT INTO risk_alerts(id,project_id,risk_type,severity,title,description,evidence,status)
		VALUES(gen_random_uuid(),$1::uuid,'schedule','critical','E07 visible risk','desc','{}','active')`, visibleProject); err != nil {
		t.Fatal(err)
	}
	if _, err = pool.Exec(ctx, `INSERT INTO risk_alerts(id,project_id,risk_type,severity,title,description,evidence,status)
		VALUES(gen_random_uuid(),$1::uuid,'schedule','critical','E07 hidden risk','desc','{}','active')`, hiddenProject); err != nil {
		t.Fatal(err)
	}
	if _, err = pool.Exec(ctx, `INSERT INTO risk_alerts(id,project_id,risk_type,severity,title,description,evidence,status)
		VALUES(gen_random_uuid(),$1::uuid,'quality','low','E07 resolved risk','desc','{}','resolved')`, visibleProject); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		cleanup := context.Background()
		steps := []struct {
			query string
			args  []any
		}{
			{`DELETE FROM risk_alerts WHERE project_id IN ($1::uuid, $2::uuid, $3::uuid)`, []any{visibleProject, hiddenProject, archivedProject}},
			{`DELETE FROM dod_gate_events WHERE project_id IN ($1::uuid, $2::uuid)`, []any{visibleProject, hiddenProject}},
			{`DELETE FROM pr_review_metrics WHERE project_id IN ($1::uuid, $2::uuid)`, []any{visibleProject, hiddenProject}},
			{`DELETE FROM kanban_columns WHERE board_id IN (SELECT id FROM kanban_boards WHERE project_id = $1::uuid)`, []any{visibleProject}},
			{`DELETE FROM kanban_boards WHERE project_id = $1::uuid`, []any{visibleProject}},
			{`DELETE FROM work_items WHERE project_id IN ($1::uuid, $2::uuid) OR team_id = $3::uuid`, []any{visibleProject, hiddenProject, teamID}},
			{`DELETE FROM team_members WHERE team_id IN ($1::uuid, $2::uuid)`, []any{teamID, archivedTeam}},
			{`DELETE FROM teams WHERE id IN ($1::uuid, $2::uuid)`, []any{teamID, archivedTeam}},
			{`DELETE FROM projects WHERE id IN ($1::uuid, $2::uuid)`, []any{hiddenProject, archivedProject}},
			{`DELETE FROM users WHERE id = $1::uuid`, []any{otherID}},
		}
		for _, step := range steps {
			if _, e := pool.Exec(cleanup, step.query, step.args...); e != nil {
				t.Errorf("cleanup %q: %v", step.query, e)
			}
		}
	})

	now := time.Now()
	if _, err = pool.Exec(ctx, `INSERT INTO dod_gate_events(id,project_id,work_item_id,gate_type,outcome,missing_clauses,target_status,reason,created_at)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'dod_gate','blocked','["independent_code_review"]'::jsonb,'done','blocked by E07',$3)`,
		visibleProject, visibleItem, now); err != nil {
		t.Fatal(err)
	}
	if _, err = pool.Exec(ctx, `INSERT INTO dod_gate_events(id,project_id,work_item_id,gate_type,outcome,missing_clauses,target_status,reason,created_at)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'dod_gate','blocked','[]'::jsonb,'done','hidden gate',$3)`,
		hiddenProject, hiddenItem, now); err != nil {
		t.Fatal(err)
	}
	if _, err = pool.Exec(ctx, `INSERT INTO pr_review_metrics(id,project_id,repository_name,pr_number,state,opened_at,merged_at,lines_changed,rework_lines_14d,ai_assisted)
		VALUES(gen_random_uuid(),$1::uuid,'e07',1,'merged',$2,$3,200,50,true)`,
		visibleProject, now.Add(-10*time.Hour), now.Add(-2*time.Hour)); err != nil {
		t.Fatal(err)
	}
	if _, err = pool.Exec(ctx, `INSERT INTO pr_review_metrics(id,project_id,repository_name,pr_number,state,opened_at,lines_changed,ai_assisted)
		VALUES(gen_random_uuid(),$1::uuid,'e07',2,'open',$2,20,false)`, visibleProject, now.Add(-time.Hour)); err != nil {
		t.Fatal(err)
	}
	if _, err = pool.Exec(ctx, `INSERT INTO pr_review_metrics(id,project_id,repository_name,pr_number,state,opened_at,merged_at,lines_changed,rework_lines_14d,ai_assisted)
		VALUES(gen_random_uuid(),$1::uuid,'e07',3,'merged',$2,$3,999,999,true)`,
		hiddenProject, now.Add(-10*time.Hour), now.Add(-time.Hour)); err != nil {
		t.Fatal(err)
	}

	token := h.Token
	handler := h.Server.Handler()
	request := func(auth string) *httptest.ResponseRecorder {
		r := httptest.NewRequest("GET", "/api/v1/ai-governance/portfolio-risks?days=30&limit=50", nil)
		if auth != "" {
			r.Header.Set("Authorization", "Bearer "+auth)
		}
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		return w
	}
	if w := request(""); w.Code != http.StatusUnauthorized {
		t.Fatalf("expected 401 without auth, got %d %s", w.Code, w.Body.String())
	}
	w := request(token)
	if w.Code != http.StatusOK {
		t.Fatalf("portfolio-risks: %d %s", w.Code, w.Body.String())
	}
	body := w.Body.String()
	if strings.Contains(body, hiddenProject) || strings.Contains(body, archivedProject) || strings.Contains(body, archivedTeam) || strings.Contains(body, "E07 hidden") || strings.Contains(body, "hidden gate") || strings.Contains(body, "E07 archived") {
		t.Fatalf("cross-project data leaked: %s", body)
	}
	var report store.PortfolioRisksReport
	if err = json.Unmarshal([]byte(body), &report); err != nil {
		t.Fatal(err)
	}
	if len(report.Projects) != 1 || report.Projects[0].ProjectID != visibleProject {
		t.Fatalf("projects=%+v", report.Projects)
	}
	if len(report.Teams) != 1 || report.Teams[0].TeamID != teamID || report.Teams[0].WIPTotal != 1 {
		t.Fatalf("teams=%+v", report.Teams)
	}
	if report.Summary.ActiveRiskCount != 1 || report.Summary.CriticalRiskCount != 1 {
		t.Fatalf("risk summary=%+v", report.Summary)
	}
	if report.Summary.GateBlockedCount != 1 || report.Summary.DoDBlockedCount != 1 {
		t.Fatalf("gate summary=%+v", report.Summary)
	}
	if report.Summary.MergedPRCount != 1 || report.Summary.AIAssistedMergedPRCount != 1 || report.Summary.PendingReviewBacklog != 1 {
		t.Fatalf("pilot summary=%+v", report.Summary)
	}
	if report.Summary.ReworkRate14dPct != 25 || report.Summary.ReviewLeadTimeMedianHours != 8 {
		t.Fatalf("pilot ratios=%+v", report.Summary)
	}
	foundOver := false
	for _, b := range report.WIPBottlenecks {
		if b.Scope == "project" && b.Status == "in_progress" && b.OverLimit && b.Count == 2 && b.WIPLimit != nil && *b.WIPLimit == 1 {
			foundOver = true
		}
	}
	if !foundOver {
		t.Fatalf("missing WIP bottleneck: %+v", report.WIPBottlenecks)
	}
	if len(report.Risks) != 1 || report.Risks[0].Title != "E07 visible risk" {
		t.Fatalf("risks=%+v", report.Risks)
	}
	if len(report.GateBlocks) != 1 || report.GateBlocks[0].ProjectID != visibleProject {
		t.Fatalf("gate blocks=%+v", report.GateBlocks)
	}
	var buf bytes.Buffer
	_ = json.NewEncoder(&buf).Encode(report)
}
