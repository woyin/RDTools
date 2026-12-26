package store

import (
	"context"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/woyin/RDTools/backend-go/internal/testdb"
)

func TestE17ManagementAssistantStorePG(t *testing.T) {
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

	var userID, projectID, otherProjectID string
	if err = pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role)
		VALUES(gen_random_uuid(),'e17-owner','e17-owner@example.test',true,'member') RETURNING id::text`).Scan(&userID); err != nil {
		t.Fatal(err)
	}
	if err = pool.QueryRow(ctx, `INSERT INTO projects(id,key,name,status,owner_id)
		VALUES(gen_random_uuid(),'E17S','E17 Store','active',$1::uuid) RETURNING id::text`, userID).Scan(&projectID); err != nil {
		t.Fatal(err)
	}
	if _, err = pool.Exec(ctx, `INSERT INTO project_members(id,project_id,user_id,role)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'owner')`, projectID, userID); err != nil {
		t.Fatal(err)
	}
	if err = pool.QueryRow(ctx, `INSERT INTO projects(id,key,name,status,owner_id)
		VALUES(gen_random_uuid(),'E17X','E17 Other','active',$1::uuid) RETURNING id::text`, userID).Scan(&otherProjectID); err != nil {
		t.Fatal(err)
	}
	now := time.Now().UTC()
	insert := func(project, title, status string, owner any, created, updated time.Time) {
		t.Helper()
		if _, err := pool.Exec(ctx, `INSERT INTO work_items
			(id,title,type,status,priority,clarification_questions,project_id,reporter_id,owner_id,created_at,updated_at)
			VALUES(gen_random_uuid(),$1,'task',$2,'high','[]'::json,$3::uuid,$4::uuid,$5::uuid,$6,$7)`,
			title, status, project, userID, owner, created, updated); err != nil {
			t.Fatalf("seed %s: %v", title, err)
		}
	}
	for i := 0; i < 6; i++ {
		insert(projectID, "E17 done", "done", userID, now.Add(-time.Duration(5+i)*24*time.Hour), now.Add(-time.Duration(1+i)*time.Hour))
	}
	for i := 0; i < 5; i++ {
		insert(projectID, "E17 active", "in_progress", userID, now.Add(-time.Duration(6+i)*24*time.Hour), now.Add(-time.Duration(2+i)*time.Hour))
	}
	insert(otherProjectID, "E17 secret other", "done", nil, now.Add(-2*24*time.Hour), now.Add(-time.Hour))

	result, err := s.ManagementAssistant(ctx, Principal(userID, false), projectID, ManagementAssistantOptions{
		Question: "项目健康度、交付预测、资源瓶颈和 AI 效能如何？",
		Days:     30,
		UseAI:    false,
	})
	if err != nil {
		t.Fatalf("management assistant: %v", err)
	}
	if result.ProjectID != projectID || result.TimeWindow.Days != 30 || result.DeliveryForecast.SampleSize != 6 {
		t.Fatalf("unexpected result: %+v", result)
	}
	if result.DeliveryForecast.EstimatedDays == nil || result.ResourceBottlenecks.OverloadedOwnerCount < 1 {
		t.Fatalf("missing forecast or bottleneck: forecast=%+v resource=%+v", result.DeliveryForecast, result.ResourceBottlenecks)
	}
	if result.AI != nil {
		t.Fatalf("use_ai=false must not attach AI output: %+v", result.AI)
	}
	if len(result.Evidence) == 0 || len(result.Limitations) == 0 {
		t.Fatalf("missing traceability: evidence=%d limitations=%d", len(result.Evidence), len(result.Limitations))
	}
	if strings.Contains(result.Answer, "E17 secret other") {
		t.Fatalf("cross-project leak in answer: %s", result.Answer)
	}
	if !strings.Contains(result.Answer, "交付预测") || !strings.Contains(result.Answer, "局限") {
		t.Fatalf("answer missing sections: %s", result.Answer)
	}
	if _, err := pool.Exec(ctx, `INSERT INTO work_items(id,title,type,status,priority,clarification_questions,project_id,reporter_id) SELECT gen_random_uuid(),'additional','task','todo','high','[]'::json,$1::uuid,$2::uuid FROM generate_series(1,501)`, projectID, userID); err != nil {
		t.Fatal(err)
	}
	large, err := s.ManagementAssistant(ctx, Principal(userID, false), projectID, ManagementAssistantOptions{Question: "交付预测", Days: 30})
	if err != nil {
		t.Fatal(err)
	}
	if large.DeliveryForecast.ActiveItems != 506 {
		t.Errorf("full backlog: got %d want 506", large.DeliveryForecast.ActiveItems)
	}
	for _, group := range large.FlowDiagnosis.Diagnoses {
		if !group.Truncated {
			t.Errorf("%s should disclose capped input", group.Kind)
		}
	}
}

func TestE17ThroughputPrecision(t *testing.T) {
	forecast := managementAssistantForecast(managementAssistantStats{completedInWindow: 5, active: 5}, 365, time.Now())
	if forecast.EstimatedDays == nil || *forecast.EstimatedDays != 365 {
		t.Errorf("rounded rate changed forecast: %+v", forecast)
	}
}
