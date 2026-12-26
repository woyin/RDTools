package mcp

import (
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

func TestMCPResourcesAndPrompts(t *testing.T) {
	s := New(nil, Options{})
	res := s.ListGovernanceResources()
	if len(res) != 3 {
		t.Fatalf("expected 3 governance resources, got %d", len(res))
	}
	prompts := s.ListGovernancePrompts()
	if len(prompts) != 2 {
		t.Fatalf("expected 2 governance prompts, got %d", len(prompts))
	}
}

// TestReadGovernanceResourceOrganizationIsolationPG proves R2: the governance
// resources now resolve the caller's project permission and strict organization
// before reading, so a credential cannot read another tenant's shared contexts,
// DoD policy or governance metrics by naming its project id.
func TestReadGovernanceResourceOrganizationIsolationPG(t *testing.T) {
	s := postgresServer(t)
	ctx := t.Context()
	mustExec := func(sql string, args ...any) {
		t.Helper()
		if _, err := s.db.Exec(ctx, sql, args...); err != nil {
			t.Fatalf("%s: %v", sql, err)
		}
	}
	queryID := func(sql string, args ...any) string {
		t.Helper()
		var id string
		if err := s.db.QueryRow(ctx, sql, args...).Scan(&id); err != nil {
			t.Fatalf("%s: %v", sql, err)
		}
		return id
	}
	orgA := queryID(`INSERT INTO organizations(id,slug,name,isolation_mode,scim_enabled) VALUES(gen_random_uuid(),'mcp-org-a','MCP 甲','strict',false) RETURNING id::text`)
	orgB := queryID(`INSERT INTO organizations(id,slug,name,isolation_mode,scim_enabled) VALUES(gen_random_uuid(),'mcp-org-b','MCP 乙','strict',false) RETURNING id::text`)
	adminID := queryID(`INSERT INTO users(id,username,email,is_active,role) VALUES(gen_random_uuid(),'mcp-admin','mcp-admin@example.test',true,'admin') RETURNING id::text`)
	userA := queryID(`INSERT INTO users(id,username,email,is_active,role,organization_id) VALUES(gen_random_uuid(),'mcp-a','mcp-a@example.test',true,'member',$1::uuid) RETURNING id::text`, orgA)
	userB := queryID(`INSERT INTO users(id,username,email,is_active,role,organization_id) VALUES(gen_random_uuid(),'mcp-b','mcp-b@example.test',true,'member',$1::uuid) RETURNING id::text`, orgB)
	projectA := queryID(`INSERT INTO projects(id,name,key,status,owner_id,organization_id) VALUES(gen_random_uuid(),'MCP 甲项目','MCPA','active',$1::uuid,$2::uuid) RETURNING id::text`, userA, orgA)
	projectB := queryID(`INSERT INTO projects(id,name,key,status,owner_id,organization_id) VALUES(gen_random_uuid(),'MCP 乙项目','MCPB','active',$1::uuid,$2::uuid) RETURNING id::text`, userB, orgB)
	// userA holds the owner role on the other tenant's project too, so only the
	// strict organization boundary can refuse the resource read.
	for _, pair := range [][2]string{{projectA, userA}, {projectB, userA}, {projectB, userB}} {
		mustExec(`INSERT INTO project_members(id,project_id,user_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'owner')`, pair[0], pair[1])
	}
	mustExec(`INSERT INTO shared_contexts(id,project_id,title,category,content,source_url,version,is_active,created_by,updated_by) VALUES(gen_random_uuid(),$1::uuid,'甲上下文','domain_rule','规则','',1,true,$2::uuid,$2::uuid)`, projectA, adminID)
	mustExec(`INSERT INTO shared_contexts(id,project_id,title,category,content,source_url,version,is_active,created_by,updated_by) VALUES(gen_random_uuid(),$1::uuid,'乙上下文','domain_rule','规则','',1,true,$2::uuid,$2::uuid)`, projectB, adminID)
	memberA := authz.Principal{UserID: userA}
	admin := authz.Principal{UserID: adminID, IsAdmin: true}
	uris := func(project string) []string {
		return []string{
			"rdtools://shared-contexts/" + project,
			"rdtools://governance/" + project + "/policy",
			"rdtools://governance/" + project + "/metrics",
		}
	}
	for _, uri := range uris(projectB) {
		if out, err := s.ReadGovernanceResource(ctx, memberA, uri); err == nil {
			t.Fatalf("cross-organization resource read must fail: %s -> %s", uri, out)
		}
	}
	if _, err := s.ReadGovernanceResource(ctx, authz.Principal{}, "rdtools://shared-contexts/"+projectA); err == nil {
		t.Fatal("anonymous resource read must fail")
	}
	for _, uri := range uris(projectA) {
		if _, err := s.ReadGovernanceResource(ctx, memberA, uri); err != nil {
			t.Fatalf("own organization resource read: %s: %v", uri, err)
		}
	}
	for _, uri := range uris(projectB) {
		if _, err := s.ReadGovernanceResource(ctx, admin, uri); err != nil {
			t.Fatalf("admin resource read: %s: %v", uri, err)
		}
	}
}
