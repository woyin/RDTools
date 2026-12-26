package store

import (
	"context"
	"os"
	"testing"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/testdb"
)

func TestPortfolioRisksStoreVisibilityPG(t *testing.T) {
	raw := os.Getenv("RDTOOLS_TEST_DATABASE_URL")
	if raw == "" {
		t.Skip("RDTOOLS_TEST_DATABASE_URL required")
	}
	ctx := context.Background()
	dsn, cleanup, err := testdb.Fresh(ctx, raw)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if e := cleanup(ctx); e != nil {
			t.Error(e)
		}
	})
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)
	s, err := Open(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer s.Close()

	var userID, otherID, visibleID, hiddenID string
	if err = pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role)
		VALUES(gen_random_uuid(),'pf-user','pf-user@example.test',true,'member') RETURNING id::text`).Scan(&userID); err != nil {
		t.Fatal(err)
	}
	if err = pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role)
		VALUES(gen_random_uuid(),'pf-other','pf-other@example.test',true,'member') RETURNING id::text`).Scan(&otherID); err != nil {
		t.Fatal(err)
	}
	if err = pool.QueryRow(ctx, `INSERT INTO projects(id,key,name,status,owner_id)
		VALUES(gen_random_uuid(),'PFV','PF Visible','active',$1::uuid) RETURNING id::text`, userID).Scan(&visibleID); err != nil {
		t.Fatal(err)
	}
	if err = pool.QueryRow(ctx, `INSERT INTO projects(id,key,name,status,owner_id)
		VALUES(gen_random_uuid(),'PFH','PF Hidden','active',$1::uuid) RETURNING id::text`, otherID).Scan(&hiddenID); err != nil {
		t.Fatal(err)
	}
	if _, err = pool.Exec(ctx, `INSERT INTO risk_alerts(id,project_id,risk_type,severity,title,description,evidence,status)
		VALUES(gen_random_uuid(),$1::uuid,'schedule','high','visible risk','d','{}','active')`, visibleID); err != nil {
		t.Fatal(err)
	}
	if _, err = pool.Exec(ctx, `INSERT INTO risk_alerts(id,project_id,risk_type,severity,title,description,evidence,status)
		VALUES(gen_random_uuid(),$1::uuid,'schedule','critical','hidden risk','d','{}','active')`, hiddenID); err != nil {
		t.Fatal(err)
	}
	report, err := s.BuildPortfolioRisksReport(ctx, authz.Principal{UserID: userID}, 30, 100)
	if err != nil {
		t.Fatal(err)
	}
	if len(report.Projects) != 1 || report.Projects[0].ProjectID != visibleID {
		t.Fatalf("visible projects=%+v", report.Projects)
	}
	if report.Summary.ActiveRiskCount != 1 || len(report.Risks) != 1 || report.Risks[0].Title != "visible risk" {
		t.Fatalf("risks=%+v summary=%+v", report.Risks, report.Summary)
	}
	adminReport, err := s.BuildPortfolioRisksReport(ctx, authz.Principal{UserID: userID, IsAdmin: true}, 30, 100)
	if err != nil {
		t.Fatal(err)
	}
	if len(adminReport.Projects) != 2 || adminReport.Summary.ActiveRiskCount != 2 {
		t.Fatalf("admin report=%+v", adminReport.Summary)
	}
}

func TestPortfolioRisksStoreRegressionsPG(t *testing.T) {
	raw := os.Getenv("RDTOOLS_TEST_DATABASE_URL")
	if raw == "" {
		t.Skip("RDTOOLS_TEST_DATABASE_URL required")
	}
	ctx := context.Background()
	dsn, cleanup, err := testdb.Fresh(ctx, raw)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if e := cleanup(ctx); e != nil {
			t.Error(e)
		}
	})
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)
	s, err := Open(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer s.Close()

	var userID, otherID string
	if err = pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role)
		VALUES(gen_random_uuid(),'pfr-user','pfr-user@example.test',true,'member') RETURNING id::text`).Scan(&userID); err != nil {
		t.Fatal(err)
	}
	if err = pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role)
		VALUES(gen_random_uuid(),'pfr-other','pfr-other@example.test',true,'member') RETURNING id::text`).Scan(&otherID); err != nil {
		t.Fatal(err)
	}
	var visibleProject, hiddenProject, archivedProject string
	if err = pool.QueryRow(ctx, `INSERT INTO projects(id,key,name,status,owner_id)
		VALUES(gen_random_uuid(),'PFRV','PFR Visible','active',$1::uuid) RETURNING id::text`, userID).Scan(&visibleProject); err != nil {
		t.Fatal(err)
	}
	if err = pool.QueryRow(ctx, `INSERT INTO projects(id,key,name,status,owner_id)
		VALUES(gen_random_uuid(),'PFRH','PFR Hidden','active',$1::uuid) RETURNING id::text`, otherID).Scan(&hiddenProject); err != nil {
		t.Fatal(err)
	}
	if err = pool.QueryRow(ctx, `INSERT INTO projects(id,key,name,status,owner_id)
		VALUES(gen_random_uuid(),'PFRA','PFR Archived','archived',$1::uuid) RETURNING id::text`, userID).Scan(&archivedProject); err != nil {
		t.Fatal(err)
	}
	var memberTeam, hiddenTeam, archivedTeam, attachedTeam string
	if err = pool.QueryRow(ctx, `INSERT INTO teams(id,key,name,status)
		VALUES(gen_random_uuid(),'PFRT1','PFR Member Team','active') RETURNING id::text`).Scan(&memberTeam); err != nil {
		t.Fatal(err)
	}
	if err = pool.QueryRow(ctx, `INSERT INTO teams(id,key,name,status)
		VALUES(gen_random_uuid(),'PFRT2','PFR Hidden Team','active') RETURNING id::text`).Scan(&hiddenTeam); err != nil {
		t.Fatal(err)
	}
	if err = pool.QueryRow(ctx, `INSERT INTO teams(id,key,name,status)
		VALUES(gen_random_uuid(),'PFRT3','PFR Archived Team','archived') RETURNING id::text`).Scan(&archivedTeam); err != nil {
		t.Fatal(err)
	}
	if err = pool.QueryRow(ctx, `INSERT INTO teams(id,key,name,status)
		VALUES(gen_random_uuid(),'PFRT4','PFR Attached Team','active') RETURNING id::text`).Scan(&attachedTeam); err != nil {
		t.Fatal(err)
	}
	if _, err = pool.Exec(ctx, `INSERT INTO team_members(id,team_id,user_id,role)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'member'),(gen_random_uuid(),$3::uuid,$2::uuid,'member')`, memberTeam, userID, archivedTeam); err != nil {
		t.Fatal(err)
	}
	if _, err = pool.Exec(ctx, `INSERT INTO project_teams(id,project_id,team_id,role)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'owner'),(gen_random_uuid(),$3::uuid,$4::uuid,'owner')`, visibleProject, attachedTeam, hiddenProject, hiddenTeam); err != nil {
		t.Fatal(err)
	}
	var boardID string
	if err = pool.QueryRow(ctx, `INSERT INTO kanban_boards(id,project_id,name,description,board_type,is_active,
		show_cycle_time,show_lead_time,show_throughput,show_cfd)
		VALUES(gen_random_uuid(),$1::uuid,'PFR Board','','project',true,true,true,true,true) RETURNING id::text`, visibleProject).Scan(&boardID); err != nil {
		t.Fatal(err)
	}
	if _, err = pool.Exec(ctx, `INSERT INTO kanban_columns(id,board_id,name,status_key,statuses,wip_limit,sort_order,is_done_column,is_blocked_column)
		VALUES(gen_random_uuid(),$1::uuid,'Review','review','["in_progress", "needs_validation"]'::json,2,1,false,false)`, boardID); err != nil {
		t.Fatal(err)
	}
	insertItem := func(projectID any, teamID any, status string) {
		t.Helper()
		if _, err := pool.Exec(ctx, `INSERT INTO work_items(id,project_id,team_id,title,type,status,priority,reporter_id,clarification_questions)
			VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3,'task',$3,'high',$4::uuid,'[]'::json)`,
			projectID, teamID, status, userID); err != nil {
			t.Fatal(err)
		}
	}
	insertItem(visibleProject, nil, "in_progress")
	insertItem(visibleProject, nil, "needs_validation")
	insertItem(visibleProject, nil, "archived")
	insertItem(archivedProject, nil, "in_progress")
	insertItem(nil, memberTeam, "in_progress")
	insertItem(nil, archivedTeam, "in_progress")
	insertItem(hiddenProject, hiddenTeam, "in_progress")
	if _, err = pool.Exec(ctx, `INSERT INTO risk_alerts(id,project_id,risk_type,severity,title,description,evidence,status)
		VALUES(gen_random_uuid(),$1::uuid,'schedule','critical','PFR archived risk','d','{}','active')`, archivedProject); err != nil {
		t.Fatal(err)
	}

	report, err := s.BuildPortfolioRisksReport(ctx, authz.Principal{UserID: userID}, 30, 100)
	if err != nil {
		t.Fatal(err)
	}
	if len(report.Projects) != 1 || report.Projects[0].ProjectID != visibleProject {
		t.Fatalf("visible projects=%+v", report.Projects)
	}
	if len(report.Teams) != 2 {
		t.Fatalf("visible teams=%+v", report.Teams)
	}
	seenTeams := map[string]PortfolioTeamSummary{}
	for _, team := range report.Teams {
		seenTeams[team.TeamID] = team
	}
	if _, ok := seenTeams[hiddenTeam]; ok {
		t.Fatalf("hidden team leaked: %+v", report.Teams)
	}
	if _, ok := seenTeams[archivedTeam]; ok {
		t.Fatalf("archived team leaked: %+v", report.Teams)
	}
	if _, ok := seenTeams[memberTeam]; !ok {
		t.Fatalf("member team missing: %+v", report.Teams)
	}
	attached, ok := seenTeams[attachedTeam]
	if !ok || len(attached.ProjectIDs) != 1 || attached.ProjectIDs[0] != visibleProject {
		t.Fatalf("attached team visibility=%+v", report.Teams)
	}
	var projectBuckets []PortfolioWIPBottleneck
	for _, bucket := range report.WIPBottlenecks {
		if bucket.Scope == "project" {
			projectBuckets = append(projectBuckets, bucket)
		}
	}
	if len(projectBuckets) != 1 || projectBuckets[0].Status != "review" || projectBuckets[0].Count != 2 ||
		projectBuckets[0].OverLimit || projectBuckets[0].WIPLimit == nil || *projectBuckets[0].WIPLimit != 2 ||
		projectBuckets[0].LimitSource != "kanban" {
		t.Fatalf("combined column buckets=%+v", projectBuckets)
	}
	if report.Projects[0].WIPTotal != 2 || report.Projects[0].WIPInProgress != 1 {
		t.Fatalf("project wip summary=%+v", report.Projects[0])
	}
	teamBucketFound := false
	for _, bucket := range report.WIPBottlenecks {
		if bucket.Scope == "team" && bucket.TeamID != nil && *bucket.TeamID == archivedTeam {
			t.Fatalf("archived team bucket leaked: %+v", bucket)
		}
		if bucket.Scope == "team" && bucket.TeamID != nil && *bucket.TeamID == memberTeam && bucket.Status == "in_progress" && bucket.Count == 1 {
			teamBucketFound = true
		}
	}
	if !teamBucketFound {
		t.Fatalf("team wip missing: %+v", report.WIPBottlenecks)
	}
	if report.Summary.ActiveRiskCount != 0 {
		t.Fatalf("archived project risk leaked: %+v", report.Summary)
	}
}
