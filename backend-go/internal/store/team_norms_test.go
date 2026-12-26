package store

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

func TestTeamNormsStorePG(t *testing.T) {
	s, pool := openFreshStore(t)
	ctx := context.Background()
	var userID, projectID, teamID, itemID string
	if err := pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role) VALUES(gen_random_uuid(),'norms-user','norms-user@example.test',true,'member') RETURNING id::text`).Scan(&userID); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `INSERT INTO projects(id,key,name,status,owner_id) VALUES(gen_random_uuid(),'NRM','Norms','active',$1::uuid) RETURNING id::text`, userID).Scan(&projectID); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `INSERT INTO teams(id,name,key,status) VALUES(gen_random_uuid(),'规范团队','NRT','active') RETURNING id::text`).Scan(&teamID); err != nil {
		t.Fatal(err)
	}
	if err := pool.QueryRow(ctx, `INSERT INTO work_items(id,title,type,status,priority,clarification_questions,project_id,reporter_id,team_id) VALUES(gen_random_uuid(),'规范事项','task','in_progress','medium','[]'::json,$1::uuid,$2::uuid,$3::uuid) RETURNING id::text`, projectID, userID, teamID).Scan(&itemID); err != nil {
		t.Fatal(err)
	}
	viewer := authz.Principal{UserID: userID}
	placeholder, err := s.GetTeamNorms(ctx, viewer, teamID, nil)
	if err != nil {
		t.Fatal(err)
	}
	if placeholder["inherited_from"] != "project_dod" || placeholder["id"] != nil {
		t.Fatalf("placeholder=%v", placeholder)
	}
	if _, err := s.GetTeamNorms(ctx, viewer, "00000000-0000-0000-0000-000000000000", nil); err == nil {
		t.Fatal("missing team should fail")
	} else {
		var rule RuleError
		if !errors.As(err, &rule) || rule.Status != 404 {
			t.Fatalf("missing team error=%v", err)
		}
	}
	// A plain member who is not a team owner/admin is denied.
	if _, err := s.PutTeamNorms(ctx, authz.Principal{UserID: userID}, teamID, nil, map[string]any{"enforce_on_done": false}, nil); err == nil {
		t.Fatal("non-member put should fail")
	} else {
		var rule RuleError
		if !errors.As(err, &rule) || rule.Status != 403 {
			t.Fatalf("non-member put error=%v", err)
		}
	}
	// A platform administrator may write.
	admin := authz.Principal{UserID: userID, IsAdmin: true}
	zero := 0
	written, err := s.PutTeamNorms(ctx, admin, teamID, nil, map[string]any{"enforce_on_done": false, "max_pending_reviews_warn": 2}, &zero)
	if err != nil {
		t.Fatal(err)
	}
	if written["version"] != 1 {
		t.Fatalf("written=%v", written)
	}
	if _, err := s.PutTeamNorms(ctx, admin, teamID, nil, map[string]any{"enforce_on_done": false}, &zero); err == nil {
		t.Fatal("stale version should fail")
	} else {
		var rule RuleError
		if !errors.As(err, &rule) || rule.Status != 409 {
			t.Fatalf("stale version error=%v", err)
		}
	}
	var audits int
	if err := pool.QueryRow(ctx, `SELECT count(*) FROM activity_logs WHERE entity_type='team_norm' AND action='team.norms_updated'`).Scan(&audits); err != nil {
		t.Fatal(err)
	}
	if audits != 1 {
		t.Fatalf("audit rows=%d want 1", audits)
	}
	resolved, err := s.ResolveEffectiveNorm(ctx, projectID, &teamID)
	if err != nil {
		t.Fatal(err)
	}
	if resolved.Source != "team" || resolved.Version != 1 {
		t.Fatalf("resolved=%+v", resolved)
	}
	// Gate evaluation uses the team norm and records its source.
	result, err := s.EvaluateWorkItemDoDGate(ctx, itemID, "done", userID, "", true)
	if err != nil {
		t.Fatal(err)
	}
	if result.Event == nil || result.Event.Source != "team" {
		t.Fatalf("gate result=%+v", result)
	}
	// Team+project scope wins over the team scope once the team is linked to the project.
	if _, err := pool.Exec(ctx, `INSERT INTO project_teams(id,project_id,team_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'member')`, projectID, teamID); err != nil {
		t.Fatal(err)
	}
	one := 0
	if _, err := s.PutTeamNorms(ctx, admin, teamID, &projectID, map[string]any{"enforce_on_done": true}, &one); err != nil {
		t.Fatal(err)
	}
	resolved, err = s.ResolveEffectiveNorm(ctx, projectID, &teamID)
	if err != nil {
		t.Fatal(err)
	}
	if resolved.Source != "team_project" || resolved.Norms["enforce_on_done"] != true {
		t.Fatalf("team_project resolved=%+v", resolved)
	}
}

func TestTeamNormsOrgBoundaryStorePG(t *testing.T) {
	s, pool := openFreshStore(t)
	ctx := context.Background()
	suffix := harnessSuffixForStore(t)
	var orgA, orgB, portfolioA, portfolioB, teamA, teamB, projectA, projectB, userID string
	mustQuery := func(sql string, args []any, dest ...any) {
		t.Helper()
		if err := pool.QueryRow(ctx, sql, args...).Scan(dest...); err != nil {
			t.Fatal(err)
		}
	}
	mustQuery("INSERT INTO organizations(id,slug,name,isolation_mode) VALUES(gen_random_uuid(),$1,$2,'strict') RETURNING id::text", []any{"soa" + suffix, "Org A " + suffix}, &orgA)
	mustQuery("INSERT INTO organizations(id,slug,name,isolation_mode) VALUES(gen_random_uuid(),$1,$2,'strict') RETURNING id::text", []any{"sob" + suffix, "Org B " + suffix}, &orgB)
	mustQuery("INSERT INTO portfolios(id,name,key,status) VALUES(gen_random_uuid(),$1,$2,'active') RETURNING id::text", []any{"Portfolio A", "SA" + suffix}, &portfolioA)
	mustQuery("INSERT INTO portfolios(id,name,key,status) VALUES(gen_random_uuid(),$1,$2,'active') RETURNING id::text", []any{"Portfolio B", "SB" + suffix}, &portfolioB)
	for _, pair := range [][2]string{{orgA, portfolioA}, {orgB, portfolioB}} {
		if _, err := pool.Exec(ctx, "INSERT INTO organization_portfolios(organization_id,portfolio_id) VALUES($1::uuid,$2::uuid)", pair[0], pair[1]); err != nil {
			t.Fatal(err)
		}
	}
	mustQuery("INSERT INTO users(id,username,email,is_active,role,organization_id) VALUES(gen_random_uuid(),$1,$2,true,'member',$3::uuid) RETURNING id::text", []any{"so-user-" + suffix, "so-user-" + suffix + "@example.test", orgA}, &userID)
	mustQuery("INSERT INTO teams(id,name,key,status,portfolio_id) VALUES(gen_random_uuid(),'Team A',$1,'active',$2::uuid) RETURNING id::text", []any{"STA" + suffix, portfolioA}, &teamA)
	mustQuery("INSERT INTO teams(id,name,key,status,portfolio_id) VALUES(gen_random_uuid(),'Team B',$1,'active',$2::uuid) RETURNING id::text", []any{"STB" + suffix, portfolioB}, &teamB)
	mustQuery("INSERT INTO projects(id,name,key,status,owner_id,organization_id,portfolio_id) VALUES(gen_random_uuid(),'Project A',$1,'active',$2::uuid,$3::uuid,$4::uuid) RETURNING id::text", []any{"SPA" + suffix, userID, orgA, portfolioA}, &projectA)
	mustQuery("INSERT INTO projects(id,name,key,status,owner_id,organization_id,portfolio_id) VALUES(gen_random_uuid(),'Project B',$1,'active',$2::uuid,$3::uuid,$4::uuid) RETURNING id::text", []any{"SPB" + suffix, userID, orgB, portfolioB}, &projectB)
	if _, err := pool.Exec(ctx, "INSERT INTO project_teams(id,project_id,team_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'member'),(gen_random_uuid(),$3::uuid,$4::uuid,'member')", projectA, teamA, projectB, teamB); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, "INSERT INTO team_members(id,team_id,user_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'owner'),(gen_random_uuid(),$3::uuid,$2::uuid,'owner')", teamA, userID, teamB); err != nil {
		t.Fatal(err)
	}
	viewer := authz.Principal{UserID: userID}
	assertRule := func(label string, err error, status int) {
		t.Helper()
		var rule RuleError
		if !errors.As(err, &rule) || rule.Status != status {
			t.Fatalf("%s error=%v want status %d", label, err, status)
		}
	}
	if _, err := s.GetTeamNorms(ctx, viewer, teamB, nil); err == nil {
		t.Fatal("cross-org read should fail")
	} else {
		assertRule("cross-org read", err, 404)
	}
	if _, err := s.PutTeamNorms(ctx, viewer, teamB, nil, map[string]any{"enforce_on_done": false}, nil); err == nil {
		t.Fatal("cross-org write should fail")
	} else {
		assertRule("cross-org write", err, 404)
	}
	if _, err := s.PutTeamNorms(ctx, viewer, teamA, &projectB, map[string]any{"enforce_on_done": false}, nil); err == nil {
		t.Fatal("cross-org project write should fail")
	} else {
		assertRule("cross-org project write", err, 404)
	}
	// A stored norm from another organization never resolves for this project.
	if _, err := pool.Exec(ctx, "INSERT INTO team_norms(id,team_id,project_id,norms,version,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,NULL,$3::jsonb,1,now(),now()),(gen_random_uuid(),$1::uuid,$2::uuid,$3::jsonb,1,now(),now())", teamB, projectA, "{\"enforce_on_done\":false}"); err != nil {
		t.Fatal(err)
	}
	resolved, err := s.ResolveEffectiveNorm(ctx, projectA, &teamB)
	if err != nil {
		t.Fatal(err)
	}
	if resolved.Source == "team" || resolved.Source == "team_project" || resolved.Norms["enforce_on_done"] != true {
		t.Fatalf("cross-org resolution leaked: %+v", resolved)
	}
	// The same caller's own team norm still writes and resolves.
	if _, err := s.PutTeamNorms(ctx, viewer, teamA, nil, map[string]any{"enforce_on_done": false}, nil); err != nil {
		t.Fatal(err)
	}
	resolved, err = s.ResolveEffectiveNorm(ctx, projectA, &teamA)
	if err != nil {
		t.Fatal(err)
	}
	if resolved.Source != "team" || resolved.Norms["enforce_on_done"] != false {
		t.Fatalf("own team resolution=%+v", resolved)
	}
}

func harnessSuffixForStore(t *testing.T) string {
	t.Helper()
	buffer := make([]byte, 6)
	if _, err := rand.Read(buffer); err != nil {
		t.Fatal(err)
	}
	return hex.EncodeToString(buffer)
}
