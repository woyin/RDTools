package api

import (
	"context"
	"encoding/json"
	"net/http"
	"testing"
)

func teamNormHarness(t *testing.T) *aiHarness {
	t.Helper()
	h := wikiHarness(t)
	mux := http.NewServeMux()
	h.Server.RegisterTeamNormsRoutes(mux)
	h.Handler = mux
	return h
}

func teamNormObject(t *testing.T, h *aiHarness, method, path string, body any, status int) map[string]any {
	t.Helper()
	w := customFieldsRequest(h, h.Token, method, path, body)
	if w.Code != status {
		t.Fatalf("%s %s: status=%d want=%d body=%s", method, path, w.Code, status, w.Body.String())
	}
	var out map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &out); err != nil {
		t.Fatal(err)
	}
	return out
}

func numericValue(value any) float64 {
	switch number := value.(type) {
	case float64:
		return number
	case int:
		return float64(number)
	}
	return -1
}

func cleanupWizardExtras(t *testing.T, h *aiHarness, teamIDs ...string) {
	t.Helper()
	t.Cleanup(func() {
		ctx := context.Background()
		scope := ` IN(SELECT id FROM projects WHERE owner_id=$1::uuid)`
		for _, sql := range []string{
			`DELETE FROM dod_gate_events WHERE project_id` + scope,
			`DELETE FROM process_stages WHERE process_id IN (SELECT id FROM development_processes WHERE project_id` + scope + `)`,
			`DELETE FROM development_processes WHERE project_id` + scope,
			`DELETE FROM project_dod_policies WHERE project_id` + scope,
			`DELETE FROM kanban_card_moves WHERE board_id IN(SELECT id FROM kanban_boards WHERE project_id` + scope + `)`,
			`DELETE FROM kanban_columns WHERE board_id IN(SELECT id FROM kanban_boards WHERE project_id` + scope + `)`,
			`DELETE FROM kanban_swimlanes WHERE board_id IN(SELECT id FROM kanban_boards WHERE project_id` + scope + `)`,
			`DELETE FROM kanban_boards WHERE project_id` + scope,
			`DELETE FROM workflow_statuses WHERE project_id` + scope,
			`DELETE FROM role_permissions WHERE project_id` + scope,
			`DELETE FROM project_teams WHERE project_id` + scope,
			`DELETE FROM project_members WHERE project_id` + scope,
			`DELETE FROM activity_logs WHERE user_id=$1::uuid`,
		} {
			if _, err := h.Pool.Exec(ctx, sql, h.UserID); err != nil {
				t.Errorf("cleanup %s: %v", sql, err)
			}
		}
		// Remove projects this test created (the seeded harness project is left
		// to the shared cleanup, which owns its dependent rows).
		if _, err := h.Pool.Exec(ctx, `DELETE FROM projects WHERE owner_id=$1::uuid AND id <> $2::uuid`, h.UserID, h.ProjectID); err != nil {
			t.Errorf("cleanup extra projects: %v", err)
		}
		for _, team := range teamIDs {
			for _, sql := range []string{
				`UPDATE work_items SET team_id=NULL WHERE team_id=$1::uuid`,
				`DELETE FROM team_norms WHERE team_id=$1::uuid`,
				`DELETE FROM team_members WHERE team_id=$1::uuid`,
				`DELETE FROM teams WHERE id=$1::uuid`,
			} {
				if _, err := h.Pool.Exec(ctx, sql, team); err != nil {
					t.Errorf("cleanup team %s: %v", sql, err)
				}
			}
		}
	})
}

func TestTeamNormResolutionPG(t *testing.T) {
	h := teamNormHarness(t)
	ctx := context.Background()
	teamID := ""
	suffix := harnessSuffix(t)
	if err := h.Pool.QueryRow(ctx, `INSERT INTO teams(id,name,key,status) VALUES(gen_random_uuid(),'规范团队',$1,'active') RETURNING id::text`, "TN"+suffix).Scan(&teamID); err != nil {
		t.Fatal(err)
	}
	cleanupWizardExtras(t, h, teamID)
	base := "/api/v1/teams/" + teamID + "/norms"

	// No row yet: the placeholder reports inherited project_dod defaults.
	placeholder := teamNormObject(t, h, "GET", base, nil, 200)
	if placeholder["id"] != nil || placeholder["inherited_from"] != "project_dod" || len(placeholder["norms"].(map[string]any)) != 0 {
		t.Fatalf("placeholder=%v", placeholder)
	}
	if w := customFieldsRequest(h, h.Token, "GET", "/api/v1/teams/00000000-0000-0000-0000-000000000000/norms", nil); w.Code != 404 {
		t.Fatalf("unknown team=%d %s", w.Code, w.Body.String())
	}
	// A caller who is neither a platform admin nor a team owner/admin is denied.
	if w := customFieldsRequest(h, h.Token, "PUT", base, map[string]any{"norms": map[string]any{"enforce_on_done": false}}); w.Code != 403 {
		t.Fatalf("non-member put=%d %s", w.Code, w.Body.String())
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO team_members(id,team_id,user_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'member')`, teamID, h.UserID); err != nil {
		t.Fatal(err)
	}
	if w := customFieldsRequest(h, h.Token, "PUT", base, map[string]any{"norms": map[string]any{"enforce_on_done": false}}); w.Code != 403 {
		t.Fatalf("team member role put=%d %s", w.Code, w.Body.String())
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE team_members SET role='owner' WHERE team_id=$1::uuid AND user_id=$2::uuid`, teamID, h.UserID); err != nil {
		t.Fatal(err)
	}

	// First write creates version 1 and records an activity_logs audit row.
	written := teamNormObject(t, h, "PUT", base, map[string]any{"norms": map[string]any{"enforce_on_done": false, "max_pending_reviews_warn": 2}, "version": 0}, 200)
	if written["version"] != float64(1) || written["inherited_from"] != nil {
		t.Fatalf("written=%v", written)
	}
	normID := written["id"].(string)
	var audits int
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM activity_logs WHERE entity_type='team_norm' AND entity_id=$1::uuid AND action='team.norms_updated'`, normID).Scan(&audits); err != nil {
		t.Fatal(err)
	}
	if audits != 1 {
		t.Fatalf("activity_logs rows=%d want 1", audits)
	}
	// Stale version is a 409; a fresh version succeeds and bumps to 2.
	if w := customFieldsRequest(h, h.Token, "PUT", base, map[string]any{"norms": map[string]any{"enforce_on_done": false}, "version": 0}); w.Code != 409 {
		t.Fatalf("stale version=%d %s", w.Code, w.Body.String())
	}
	if w := customFieldsRequest(h, h.Token, "PUT", base, map[string]any{"norms": map[string]any{"enforce_on_done": false}, "version": 9}); w.Code != 409 {
		t.Fatalf("wrong version=%d %s", w.Code, w.Body.String())
	}
	updated := teamNormObject(t, h, "PUT", base, map[string]any{"norms": map[string]any{"enforce_on_done": false, "max_pending_reviews_warn": 3}, "version": 1}, 200)
	if updated["version"] != float64(2) {
		t.Fatalf("updated=%v", updated)
	}
	// The team must be linked to the project before a project-scoped norm is valid.
	if _, err := h.Pool.Exec(ctx, `INSERT INTO project_teams(id,project_id,team_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'member')`, h.ProjectID, teamID); err != nil {
		t.Fatal(err)
	}
	// A non-zero version on an empty scope is a conflict too.
	if w := customFieldsRequest(h, h.Token, "PUT", base+"?project_id="+h.ProjectID, map[string]any{"project_id": h.ProjectID, "norms": map[string]any{"enforce_on_done": false}, "version": 4}); w.Code != 409 {
		t.Fatalf("empty scope version=%d %s", w.Code, w.Body.String())
	}

	// Team-wide norm resolves with source "team".
	teamPtr := teamID
	resolved, err := h.Server.store.ResolveEffectiveNorm(ctx, h.ProjectID, &teamPtr)
	if err != nil {
		t.Fatal(err)
	}
	if resolved.Source != "team" || resolved.Version != 2 || resolved.Norms["enforce_on_done"] != false || resolved.Norms["max_pending_reviews_warn"] != float64(3) {
		t.Fatalf("team resolution=%+v", resolved)
	}

	// A team+project norm wins over the team norm.
	projectNorm := teamNormObject(t, h, "PUT", base+"?project_id="+h.ProjectID, map[string]any{"project_id": h.ProjectID, "norms": map[string]any{"enforce_on_done": false, "enabled_clauses": []string{"code_review"}}, "version": 0}, 200)
	if projectNorm["project_id"] != h.ProjectID {
		t.Fatalf("project norm=%v", projectNorm)
	}
	got := teamNormObject(t, h, "GET", base+"?project_id="+h.ProjectID, nil, 200)
	if got["project_id"] != h.ProjectID || got["inherited_from"] != nil {
		t.Fatalf("project norm get=%v", got)
	}
	resolved, err = h.Server.store.ResolveEffectiveNorm(ctx, h.ProjectID, &teamPtr)
	if err != nil {
		t.Fatal(err)
	}
	clauses, _ := resolved.Norms["enabled_clauses"].([]any)
	if resolved.Source != "team_project" || len(clauses) != 1 {
		t.Fatalf("team_project resolution=%+v", resolved)
	}

	// Removing the project-scope norm falls back to the team norm.
	if _, err := h.Pool.Exec(ctx, `DELETE FROM team_norms WHERE project_id=$1::uuid`, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	resolved, err = h.Server.store.ResolveEffectiveNorm(ctx, h.ProjectID, &teamPtr)
	if err != nil {
		t.Fatal(err)
	}
	if resolved.Source != "team" {
		t.Fatalf("fallback resolution=%+v", resolved)
	}
	// With no team the project DoD policy wins, then the system default.
	resolved, err = h.Server.store.ResolveEffectiveNorm(ctx, h.ProjectID, nil)
	if err != nil {
		t.Fatal(err)
	}
	if resolved.Source != "system" || resolved.Norms["enforce_on_done"] != true {
		t.Fatalf("system resolution=%+v", resolved)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO project_dod_policies (id,project_id,enabled_clauses,enforce_on_done,require_spec_gate_on_start,max_pending_reviews_warn,max_pending_reviews_crit,rework_rate_warn_pct,rework_rate_crit_pct,created_at,updated_at) VALUES (gen_random_uuid(),$1::uuid,'["dod_gate"]'::jsonb,true,false,4,8,15,25,now(),now())`, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	resolved, err = h.Server.store.ResolveEffectiveNorm(ctx, h.ProjectID, nil)
	if err != nil {
		t.Fatal(err)
	}
	if resolved.Source != "project_dod" || numericValue(resolved.Norms["max_pending_reviews_warn"]) != 4 {
		t.Fatalf("project_dod resolution=%+v", resolved)
	}

	// The team norm actually changes gate behaviour and records its source.
	if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET team_id=$2::uuid WHERE id=$1::uuid`, h.ItemID, teamID); err != nil {
		t.Fatal(err)
	}
	result, err := h.Server.store.EvaluateWorkItemDoDGate(ctx, h.ItemID, "done", h.UserID, "", true)
	if err != nil {
		t.Fatal(err)
	}
	if !result.Allowed || result.Event == nil || result.Event.Source != "team" {
		t.Fatalf("team norm should disable the DoD gate: %+v event=%+v", result, result.Event)
	}
	// Tightening the team norm blocks the gate and records source "team".
	teamNormObject(t, h, "PUT", base, map[string]any{"norms": map[string]any{"enforce_on_done": true, "enabled_clauses": []string{"code_review"}}, "version": 2}, 200)
	result, err = h.Server.store.EvaluateWorkItemDoDGate(ctx, h.ItemID, "done", h.UserID, "", true)
	if err != nil {
		t.Fatal(err)
	}
	if result.Allowed || result.Event == nil || result.Event.Source != "team" || len(result.MissingClauses) != 1 || result.MissingClauses[0] != "code_review" {
		t.Fatalf("team norm block=%+v event=%+v", result, result.Event)
	}
	if result.Event.Reason != "" {
		t.Fatalf("waive reason polluted: %q", result.Event.Reason)
	}
	// Removing the team norm falls back to the project DoD policy and records source project_dod.
	if _, err := h.Pool.Exec(ctx, `DELETE FROM team_norms WHERE team_id=$1::uuid`, teamID); err != nil {
		t.Fatal(err)
	}
	result, err = h.Server.store.EvaluateWorkItemDoDGate(ctx, h.ItemID, "done", h.UserID, "", true)
	if err != nil {
		t.Fatal(err)
	}
	if result.Event == nil || result.Event.Source != "project_dod" || result.Allowed || len(result.MissingClauses) != 1 || result.MissingClauses[0] != "dod_gate" {
		t.Fatalf("project_dod gate=%+v event=%+v", result, result.Event)
	}
	// Without the project policy the system default applies (enforce_on_done true).
	if _, err := h.Pool.Exec(ctx, `DELETE FROM project_dod_policies WHERE project_id=$1::uuid`, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	result, err = h.Server.store.EvaluateWorkItemDoDGate(ctx, h.ItemID, "done", h.UserID, "", true)
	if err != nil {
		t.Fatal(err)
	}
	if result.Allowed || result.Event == nil || result.Event.Source != "system" {
		t.Fatalf("system gate=%+v event=%+v", result, result.Event)
	}

	// A platform administrator may write any team norm without membership.
	otherTeam := ""
	if err := h.Pool.QueryRow(ctx, `INSERT INTO teams(id,name,key,status) VALUES(gen_random_uuid(),'管理员团队',$1,'active') RETURNING id::text`, "TA"+suffix).Scan(&otherTeam); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET role='admin' WHERE id=$1::uuid`, h.UserID); err != nil {
		t.Fatal(err)
	}
	cleanupWizardExtras(t, h, otherTeam)
	teamNormObject(t, h, "PUT", "/api/v1/teams/"+otherTeam+"/norms", map[string]any{"norms": map[string]any{"wip_limit": 4}}, 200)
}

func TestTeamNormsOrgBoundaryPG(t *testing.T) {
	h := teamNormHarness(t)
	ctx := context.Background()
	suffix := harnessSuffix(t)
	orgA := seedOrg(t, h, "orga-"+suffix, "strict")
	orgB := seedOrg(t, h, "orgb-"+suffix, "strict")
	portfolioA := seedPortfolio(t, h, "PA"+suffix)
	portfolioB := seedPortfolio(t, h, "PB"+suffix)
	bindOrgPortfolio(t, h, orgA, portfolioA)
	bindOrgPortfolio(t, h, orgB, portfolioB)
	teamA := seedTeam(t, h, "TA"+suffix, portfolioA)
	teamB := seedTeam(t, h, "TB"+suffix, portfolioB)
	projectB := seedProject(t, h, "PB"+suffix, orgB, portfolioB, h.UserID)
	projectC := seedProject(t, h, "PC"+suffix, orgA, portfolioA, h.UserID)
	if _, err := h.Pool.Exec(ctx, "UPDATE projects SET organization_id=$2::uuid, portfolio_id=$3::uuid WHERE id=$1::uuid", h.ProjectID, orgA, portfolioA); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, "UPDATE users SET organization_id=$2::uuid WHERE id=$1::uuid", h.UserID, orgA); err != nil {
		t.Fatal(err)
	}
	linkProjectTeam(t, h, h.ProjectID, teamA)
	linkProjectTeam(t, h, projectB, teamB)
	seedTeamMember(t, h, teamA, h.UserID, "owner")
	// The caller is also an owner of the other organization's team: the
	// organization boundary must still win over the team role.
	seedTeamMember(t, h, teamB, h.UserID, "owner")
	t.Cleanup(func() {
		cleanup := context.Background()
		steps := []struct {
			sql  string
			args []any
		}{
			{"DELETE FROM team_norms WHERE team_id IN ($1::uuid,$2::uuid)", []any{teamA, teamB}},
			{"DELETE FROM project_teams WHERE team_id IN ($1::uuid,$2::uuid) OR project_id IN ($3::uuid,$4::uuid)", []any{teamA, teamB, projectB, projectC}},
			{"UPDATE work_items SET team_id=NULL WHERE team_id IN ($1::uuid,$2::uuid)", []any{teamA, teamB}},
			{"DELETE FROM activity_logs WHERE user_id=$1::uuid", []any{h.UserID}},
			{"DELETE FROM work_items WHERE project_id IN ($1::uuid,$2::uuid)", []any{projectB, projectC}},
			{"DELETE FROM project_members WHERE project_id IN ($1::uuid,$2::uuid)", []any{projectB, projectC}},
			{"DELETE FROM projects WHERE id IN ($1::uuid,$2::uuid)", []any{projectB, projectC}},
			{"DELETE FROM team_members WHERE team_id IN ($1::uuid,$2::uuid)", []any{teamA, teamB}},
			{"DELETE FROM teams WHERE id IN ($1::uuid,$2::uuid)", []any{teamA, teamB}},
			{"DELETE FROM organization_portfolios WHERE organization_id IN ($1::uuid,$2::uuid)", []any{orgA, orgB}},
			{"UPDATE projects SET portfolio_id=NULL, organization_id=NULL WHERE id=$1::uuid", []any{h.ProjectID}},
			{"DELETE FROM portfolios WHERE id IN ($1::uuid,$2::uuid)", []any{portfolioA, portfolioB}},
			{"UPDATE users SET organization_id=NULL WHERE id=$1::uuid", []any{h.UserID}},
			{"DELETE FROM organizations WHERE id IN ($1::uuid,$2::uuid)", []any{orgA, orgB}},
		}
		for _, step := range steps {
			if _, err := h.Pool.Exec(cleanup, step.sql, step.args...); err != nil {
				t.Errorf("cleanup %s: %v", step.sql, err)
			}
		}
	})

	baseA := "/api/v1/teams/" + teamA + "/norms"
	baseB := "/api/v1/teams/" + teamB + "/norms"

	// Cross-organization read and write are refused with 404 even for a team owner.
	if w := customFieldsRequest(h, h.Token, "GET", baseB, nil); w.Code != 404 {
		t.Fatalf("cross-org get=%d %s", w.Code, w.Body.String())
	}
	if w := customFieldsRequest(h, h.Token, "PUT", baseB, map[string]any{"norms": map[string]any{"enforce_on_done": false}}); w.Code != 404 {
		t.Fatalf("cross-org put=%d %s", w.Code, w.Body.String())
	}
	// A project in another organization cannot be targeted by a project-scoped norm.
	if w := customFieldsRequest(h, h.Token, "PUT", baseA+"?project_id="+projectB, map[string]any{"project_id": projectB, "norms": map[string]any{"enforce_on_done": false}}); w.Code != 404 {
		t.Fatalf("cross-org project put=%d %s", w.Code, w.Body.String())
	}
	if w := customFieldsRequest(h, h.Token, "GET", baseA+"?project_id="+projectB, nil); w.Code != 404 {
		t.Fatalf("cross-org project get=%d %s", w.Code, w.Body.String())
	}
	// A same-organization project that is not linked to the team is rejected.
	if w := customFieldsRequest(h, h.Token, "PUT", baseA+"?project_id="+projectC, map[string]any{"project_id": projectC, "norms": map[string]any{"enforce_on_done": false}}); w.Code != 422 {
		t.Fatalf("unlinked project put=%d %s", w.Code, w.Body.String())
	}
	if w := customFieldsRequest(h, h.Token, "GET", baseA+"?project_id="+projectC, nil); w.Code != 422 {
		t.Fatalf("unlinked project get=%d %s", w.Code, w.Body.String())
	}
	var rows int
	if err := h.Pool.QueryRow(ctx, "SELECT count(*) FROM team_norms WHERE team_id IN ($1::uuid,$2::uuid)", teamA, teamB).Scan(&rows); err != nil {
		t.Fatal(err)
	}
	if rows != 0 {
		t.Fatalf("denied writes left %d team_norms rows", rows)
	}

	// Positive: the same caller writes and reads its own organization's norms.
	written := teamNormObject(t, h, "PUT", baseA, map[string]any{"norms": map[string]any{"enforce_on_done": false}}, 200)
	if written["version"] != float64(1) {
		t.Fatalf("written=%v", written)
	}
	read := teamNormObject(t, h, "GET", baseA, nil, 200)
	if read["inherited_from"] != nil || numericValue(read["version"]) != 1 {
		t.Fatalf("read=%v", read)
	}
	teamNormObject(t, h, "PUT", baseA+"?project_id="+h.ProjectID, map[string]any{"project_id": h.ProjectID, "norms": map[string]any{"enforce_on_done": true, "enabled_clauses": []string{"code_review"}}, "version": 0}, 200)
	projectRead := teamNormObject(t, h, "GET", baseA+"?project_id="+h.ProjectID, nil, 200)
	if projectRead["project_id"] != h.ProjectID || projectRead["inherited_from"] != nil {
		t.Fatalf("project read=%v", projectRead)
	}

	// Positive apply: the linked project norm resolves and blocks the gate.
	if _, err := h.Pool.Exec(ctx, "UPDATE work_items SET team_id=$2::uuid WHERE id=$1::uuid", h.ItemID, teamA); err != nil {
		t.Fatal(err)
	}
	teamAPtr := teamA
	resolved, err := h.Server.store.ResolveEffectiveNorm(ctx, h.ProjectID, &teamAPtr)
	if err != nil {
		t.Fatal(err)
	}
	if resolved.Source != "team_project" || resolved.Version != 1 || resolved.Norms["enforce_on_done"] != true {
		t.Fatalf("resolved=%+v", resolved)
	}
	result, err := h.Server.store.EvaluateWorkItemDoDGate(ctx, h.ItemID, "done", h.UserID, "", true)
	if err != nil {
		t.Fatal(err)
	}
	if result.Allowed || result.Event == nil || result.Event.Source != "team_project" || len(result.MissingClauses) != 1 || result.MissingClauses[0] != "code_review" {
		t.Fatalf("gate=%+v event=%+v", result, result.Event)
	}

	// Negative apply: another organization's stored norms (team-wide and even a
	// forged project-scoped row) never influence this project's gate.
	if _, err := h.Pool.Exec(ctx, "INSERT INTO team_norms(id,team_id,project_id,norms,version,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,NULL,$3::jsonb,1,now(),now()), (gen_random_uuid(),$1::uuid,$2::uuid,$3::jsonb,1,now(),now())", teamB, h.ProjectID, "{\"enforce_on_done\":false}"); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, "UPDATE work_items SET team_id=$2::uuid WHERE id=$1::uuid", h.ItemID, teamB); err != nil {
		t.Fatal(err)
	}
	teamBPtr := teamB
	resolved, err = h.Server.store.ResolveEffectiveNorm(ctx, h.ProjectID, &teamBPtr)
	if err != nil {
		t.Fatal(err)
	}
	if resolved.Source == "team" || resolved.Source == "team_project" || resolved.Norms["enforce_on_done"] != true {
		t.Fatalf("cross-org norm leaked into resolution: %+v", resolved)
	}
	result, err = h.Server.store.EvaluateWorkItemDoDGate(ctx, h.ItemID, "done", h.UserID, "", true)
	if err != nil {
		t.Fatal(err)
	}
	if result.Allowed || result.Event == nil || result.Event.Source == "team" || result.Event.Source == "team_project" {
		t.Fatalf("cross-org norm leaked into gate: %+v event=%+v", result, result.Event)
	}
}

func seedOrg(t *testing.T, h *aiHarness, slug, mode string) string {
	t.Helper()
	var id string
	if err := h.Pool.QueryRow(context.Background(), "INSERT INTO organizations(id,slug,name,isolation_mode) VALUES(gen_random_uuid(),$1,$2,$3) RETURNING id::text", slug, "Org "+slug, mode).Scan(&id); err != nil {
		t.Fatal(err)
	}
	return id
}

func seedPortfolio(t *testing.T, h *aiHarness, key string) string {
	t.Helper()
	var id string
	if err := h.Pool.QueryRow(context.Background(), "INSERT INTO portfolios(id,name,key,status) VALUES(gen_random_uuid(),$1,$2,'active') RETURNING id::text", "Portfolio "+key, key).Scan(&id); err != nil {
		t.Fatal(err)
	}
	return id
}

func bindOrgPortfolio(t *testing.T, h *aiHarness, orgID, portfolioID string) {
	t.Helper()
	if _, err := h.Pool.Exec(context.Background(), "INSERT INTO organization_portfolios(organization_id,portfolio_id) VALUES($1::uuid,$2::uuid)", orgID, portfolioID); err != nil {
		t.Fatal(err)
	}
}

func seedTeam(t *testing.T, h *aiHarness, key, portfolioID string) string {
	t.Helper()
	var id string
	if err := h.Pool.QueryRow(context.Background(), "INSERT INTO teams(id,name,key,status,portfolio_id) VALUES(gen_random_uuid(),$1,$2,'active',$3::uuid) RETURNING id::text", "Team "+key, key, portfolioID).Scan(&id); err != nil {
		t.Fatal(err)
	}
	return id
}

func seedProject(t *testing.T, h *aiHarness, key, orgID, portfolioID, ownerID string) string {
	t.Helper()
	var id string
	if err := h.Pool.QueryRow(context.Background(), "INSERT INTO projects(id,name,key,status,owner_id,organization_id,portfolio_id) VALUES(gen_random_uuid(),$1,$2,'active',$3::uuid,$4::uuid,$5::uuid) RETURNING id::text", "Project "+key, key, ownerID, orgID, portfolioID).Scan(&id); err != nil {
		t.Fatal(err)
	}
	return id
}

func linkProjectTeam(t *testing.T, h *aiHarness, projectID, teamID string) {
	t.Helper()
	if _, err := h.Pool.Exec(context.Background(), "INSERT INTO project_teams(id,project_id,team_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'member')", projectID, teamID); err != nil {
		t.Fatal(err)
	}
}

func seedTeamMember(t *testing.T, h *aiHarness, teamID, userID, role string) {
	t.Helper()
	if _, err := h.Pool.Exec(context.Background(), "INSERT INTO team_members(id,team_id,user_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3)", teamID, userID, role); err != nil {
		t.Fatal(err)
	}
}
