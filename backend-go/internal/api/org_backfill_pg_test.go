package api

import (
	"context"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

// newOrgBackfillHarness adds the P06 backfill route onto the shared wave-D
// harness, which already registers the organization surface used to create the
// target organizations.
func newOrgBackfillHarness(t *testing.T) *aiHarness {
	t.Helper()
	h := newWaveDHarness(t, nil)
	mux, ok := h.Handler.(*http.ServeMux)
	if !ok {
		t.Fatalf("wave-D harness handler is %T, want *http.ServeMux", h.Handler)
	}
	h.Server.RegisterOrgBackfillRoutes(mux)
	return h
}

// TestOrgBackfillPG exercises the P06 organization ownership backfill against a
// real PostgreSQL database: administrator-only access, explicit mappings only,
// dry-run by default, confirmation of the preview digest, original-value
// conflict detection with a fully rolled back transaction, transactional audit
// rows and idempotent re-apply.
func TestOrgBackfillPG(t *testing.T) {
	h := newOrgBackfillHarness(t)
	ctx := context.Background()
	suffix := harnessSuffix(t)
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET role='admin' WHERE id=$1::uuid`, h.UserID); err != nil {
		t.Fatal(err)
	}
	adminHeaders := waveDBearer(h.Token)
	_, memberToken := waveDUser(t, h, "obf-member-"+suffix, "member")

	// Organizations: A and B in the default mode, S in strict isolation.
	createOrg := func(slug, name, mode string) string {
		body := map[string]any{"slug": slug, "name": name}
		if mode != "" {
			body["isolation_mode"] = mode
		}
		w := waveDDo(h, "POST", "/api/v1/enterprise/organizations", body, adminHeaders)
		if w.Code != http.StatusCreated {
			t.Fatalf("create org %s: %d %s", slug, w.Code, w.Body.String())
		}
		return waveDJSON(t, w)["id"].(string)
	}
	orgA := createOrg("obf-a-"+suffix, "回填甲", "")
	orgB := createOrg("obf-b-"+suffix, "回填乙", "")
	orgS := createOrg("obf-s-"+suffix, "回填严格", "strict")

	seedUser := func(org string) string {
		id, _ := waveDUser(t, h, "obf-u-"+harnessSuffix(t), "member")
		if org != "" {
			if _, err := h.Pool.Exec(ctx, `UPDATE users SET organization_id=$2::uuid WHERE id=$1::uuid`, id, org); err != nil {
				t.Fatal(err)
			}
		}
		return id
	}
	projectIDs := []string{}
	t.Cleanup(func() {
		// The harness cleanup deletes its own user, which owns every project
		// seeded here, so these rows must go first.
		for _, id := range projectIDs {
			if _, err := h.Pool.Exec(context.Background(), `DELETE FROM projects WHERE id=$1::uuid`, id); err != nil {
				t.Errorf("cleanup project %s: %v", id, err)
			}
		}
	})
	seedProject := func(org string) string {
		var id string
		if err := h.Pool.QueryRow(ctx, `INSERT INTO projects (id, name, key, status, owner_id)
			VALUES (gen_random_uuid(), $1, $2, 'active', $3::uuid) RETURNING id::text`,
			"回填项目-"+suffix, "OBF"+harnessSuffix(t), h.UserID).Scan(&id); err != nil {
			t.Fatal(err)
		}
		projectIDs = append(projectIDs, id)
		if org != "" {
			if _, err := h.Pool.Exec(ctx, `UPDATE projects SET organization_id=$2::uuid WHERE id=$1::uuid`, id, org); err != nil {
				t.Fatal(err)
			}
		}
		return id
	}
	orgOf := func(table, id string) *string {
		var org *string
		if err := h.Pool.QueryRow(ctx, "SELECT organization_id::text FROM "+table+" WHERE id=$1::uuid", id).Scan(&org); err != nil {
			t.Fatalf("read %s organization: %v", table, err)
		}
		return org
	}
	auditCount := func(entityType, entityID string) int {
		var count int
		if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM audit_logs
			WHERE action='organization.backfill' AND entity_type=$1 AND entity_id=$2`, entityType, entityID).Scan(&count); err != nil {
			t.Fatal(err)
		}
		return count
	}
	backfill := func(body map[string]any, headers map[string]string) *httptest.ResponseRecorder {
		return waveDDo(h, "POST", "/api/v1/enterprise/organizations/backfill", body, headers)
	}

	userUnassigned := seedUser("")
	userInA := seedUser(orgA)
	projectUnassigned := seedProject("")

	// Only a platform administrator may use the surface.
	body := map[string]any{"items": []map[string]any{{
		"kind": "user", "id": userUnassigned, "organization_id": orgA,
	}}}
	if w := backfill(body, waveDBearer(memberToken)); w.Code != http.StatusForbidden {
		t.Fatalf("non-admin backfill: %d %s", w.Code, w.Body.String())
	}

	// Explicit mappings only: no implicit ownership, no defaulted organization.
	invalid := []map[string]any{
		{"items": []map[string]any{}},
		{"items": []map[string]any{{"kind": "user", "id": userUnassigned, "organization_id": ""}}},
		{"items": []map[string]any{{"kind": "team", "id": userUnassigned, "organization_id": orgA}}},
		{"items": []map[string]any{{"kind": "user", "id": "not-a-uuid", "organization_id": orgA}}},
		{"items": []map[string]any{{"kind": "user", "id": userUnassigned, "organization_id": orgA}, {"kind": "user", "id": userUnassigned, "organization_id": orgB}}},
	}
	for index, payload := range invalid {
		if w := backfill(payload, adminHeaders); w.Code != http.StatusUnprocessableEntity {
			t.Fatalf("invalid request %d: %d %s", index, w.Code, w.Body.String())
		}
	}

	// Dry run is the default: it reports assign/unchanged and writes nothing.
	preview := backfill(map[string]any{"items": []map[string]any{
		{"kind": "user", "id": userUnassigned, "organization_id": orgA},
		{"kind": "user", "id": userInA, "organization_id": orgA},
		{"kind": "project", "id": projectUnassigned, "organization_id": orgA},
	}}, adminHeaders)
	if preview.Code != http.StatusOK {
		t.Fatalf("dry run: %d %s", preview.Code, preview.Body.String())
	}
	previewBody := waveDJSON(t, preview)
	if previewBody["dry_run"] != true || previewBody["applied"].(float64) != 0 {
		t.Fatalf("dry run envelope: %v", previewBody)
	}
	digest, _ := previewBody["digest"].(string)
	if len(digest) != 64 {
		t.Fatalf("dry run digest: %q", digest)
	}
	counts := previewBody["counts"].(map[string]any)
	if counts["assign"].(float64) != 2 || counts["unchanged"].(float64) != 1 || counts["conflict"].(float64) != 0 {
		t.Fatalf("dry run counts: %v", counts)
	}
	if orgOf("users", userUnassigned) != nil || orgOf("projects", projectUnassigned) != nil {
		t.Fatal("dry run wrote an organization")
	}
	if auditCount("user", userUnassigned) != 0 {
		t.Fatal("dry run wrote an audit row")
	}

	// Apply requires the exact preview digest.
	items := []map[string]any{
		{"kind": "user", "id": userUnassigned, "organization_id": orgA},
		{"kind": "user", "id": userInA, "organization_id": orgA},
		{"kind": "project", "id": projectUnassigned, "organization_id": orgA},
	}
	if w := backfill(map[string]any{"apply": true, "items": items}, adminHeaders); w.Code != http.StatusUnprocessableEntity {
		t.Fatalf("apply without confirm: %d %s", w.Code, w.Body.String())
	}
	if w := backfill(map[string]any{"apply": true, "confirm": "deadbeef", "items": items}, adminHeaders); w.Code != http.StatusUnprocessableEntity {
		t.Fatalf("apply with wrong confirm: %d %s", w.Code, w.Body.String())
	}

	applied := backfill(map[string]any{"apply": true, "confirm": digest, "items": items}, adminHeaders)
	if applied.Code != http.StatusOK {
		t.Fatalf("apply: %d %s", applied.Code, applied.Body.String())
	}
	appliedBody := waveDJSON(t, applied)
	if appliedBody["dry_run"] != false || appliedBody["applied"].(float64) != 2 {
		t.Fatalf("apply envelope: %v", appliedBody)
	}
	if got := orgOf("users", userUnassigned); got == nil || *got != orgA {
		t.Fatalf("user organization after apply: %v", got)
	}
	if got := orgOf("projects", projectUnassigned); got == nil || *got != orgA {
		t.Fatalf("project organization after apply: %v", got)
	}
	if auditCount("user", userUnassigned) != 1 || auditCount("project", projectUnassigned) != 1 {
		t.Fatal("apply must write one audit row per changed record")
	}
	if auditCount("user", userInA) != 0 {
		t.Fatal("unchanged record must not get an audit row")
	}
	var summary int
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM audit_logs WHERE action='organization.backfill' AND entity_type='organization_backfill' AND user_id=$1::uuid`, h.UserID).Scan(&summary); err != nil {
		t.Fatal(err)
	}
	if summary != 1 {
		t.Fatalf("summary audit rows: %d", summary)
	}

	// Re-applying the same confirmed mapping is a no-op.
	replay := backfill(map[string]any{"apply": true, "confirm": digest, "items": items}, adminHeaders)
	if replay.Code != http.StatusOK {
		t.Fatalf("replay: %d %s", replay.Code, replay.Body.String())
	}
	replayBody := waveDJSON(t, replay)
	if replayBody["applied"].(float64) != 0 {
		t.Fatalf("replay applied: %v", replayBody)
	}
	if replayBody["counts"].(map[string]any)["unchanged"].(float64) != 3 {
		t.Fatalf("replay counts: %v", replayBody["counts"])
	}
	if auditCount("user", userUnassigned) != 1 {
		t.Fatal("replay must not add audit rows")
	}

	// Original-value conflict: a record whose current organization differs from
	// the declared original value refuses the whole apply, leaving every record
	// in the batch untouched.
	userInB := seedUser(orgB)
	userFresh := seedUser("")
	conflictItems := []map[string]any{
		{"kind": "user", "id": userFresh, "organization_id": orgA},
		{"kind": "user", "id": userInB, "organization_id": orgA},
	}
	conflictPreview := backfill(map[string]any{"items": conflictItems}, adminHeaders)
	if conflictPreview.Code != http.StatusOK {
		t.Fatalf("conflict dry run: %d %s", conflictPreview.Code, conflictPreview.Body.String())
	}
	conflictPreviewBody := waveDJSON(t, conflictPreview)
	conflictDigest := conflictPreviewBody["digest"].(string)
	if conflictPreviewBody["counts"].(map[string]any)["conflict"].(float64) != 1 {
		t.Fatalf("conflict dry run counts: %v", conflictPreviewBody["counts"])
	}
	conflictOutcome := conflictPreviewBody["items"].([]any)[1].(map[string]any)
	if conflictOutcome["action"] != "conflict" || conflictOutcome["conflict"] != "original_value_mismatch" {
		t.Fatalf("conflict outcome: %v", conflictOutcome)
	}
	refused := backfill(map[string]any{"apply": true, "confirm": conflictDigest, "items": conflictItems}, adminHeaders)
	if refused.Code != http.StatusConflict {
		t.Fatalf("conflicting apply: %d %s", refused.Code, refused.Body.String())
	}
	if refusedBody := waveDJSON(t, refused); refusedBody["applied"].(float64) != 0 {
		t.Fatalf("conflicting apply envelope: %v", refusedBody)
	}
	if orgOf("users", userFresh) != nil {
		t.Fatal("conflicting apply must roll back the whole batch")
	}
	if got := orgOf("users", userInB); got == nil || *got != orgB {
		t.Fatalf("conflicting apply overwrote the existing organization: %v", got)
	}
	if auditCount("user", userFresh) != 0 {
		t.Fatal("conflicting apply must not write audit rows")
	}

	// An explicitly declared original value allows a deliberate reassignment,
	// and the audit row records the previous organization.
	reassignItems := []map[string]any{{
		"kind": "user", "id": userInB, "organization_id": orgA, "expected_organization_id": orgB,
	}}
	reassignPreview := backfill(map[string]any{"items": reassignItems}, adminHeaders)
	reassignDigest := waveDJSON(t, reassignPreview)["digest"].(string)
	if got := waveDJSON(t, reassignPreview)["counts"].(map[string]any)["reassign"].(float64); got != 1 {
		t.Fatalf("reassign preview: %v", waveDJSON(t, reassignPreview))
	}
	reassign := backfill(map[string]any{"apply": true, "confirm": reassignDigest, "items": reassignItems}, adminHeaders)
	if reassign.Code != http.StatusOK {
		t.Fatalf("reassign: %d %s", reassign.Code, reassign.Body.String())
	}
	if got := orgOf("users", userInB); got == nil || *got != orgA {
		t.Fatalf("user organization after reassign: %v", got)
	}
	var previous string
	if err := h.Pool.QueryRow(ctx, `SELECT changes FROM audit_logs
		WHERE action='organization.backfill' AND entity_type='user' AND entity_id=$1
		ORDER BY created_at DESC LIMIT 1`, userInB).Scan(&previous); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(previous, orgB) || !strings.Contains(previous, `"action":"reassign"`) {
		t.Fatalf("reassign audit changes: %s", previous)
	}

	// Strict isolation targets require an explicit acknowledgement.
	projectInB := seedProject(orgB)
	strictItems := []map[string]any{{
		"kind": "project", "id": projectInB, "organization_id": orgS, "expected_organization_id": orgB,
	}}
	strictPreview := backfill(map[string]any{"items": strictItems}, adminHeaders)
	strictPreviewBody := waveDJSON(t, strictPreview)
	if strictOrgs := strictPreviewBody["strict_organizations"].([]any); len(strictOrgs) != 1 || strictOrgs[0] != orgS {
		t.Fatalf("strict organizations: %v", strictPreviewBody["strict_organizations"])
	}
	if w := backfill(map[string]any{"apply": true, "confirm": strictPreviewBody["digest"], "items": strictItems}, adminHeaders); w.Code != http.StatusUnprocessableEntity {
		t.Fatalf("strict apply without acknowledgement: %d %s", w.Code, w.Body.String())
	}
	if got := orgOf("projects", projectInB); got == nil || *got != orgB {
		t.Fatalf("unacknowledged strict apply changed the project: %v", got)
	}
	ackedPreview := backfill(map[string]any{"acknowledge_strict": true, "items": strictItems}, adminHeaders)
	ackedDigest := waveDJSON(t, ackedPreview)["digest"].(string)
	acked := backfill(map[string]any{"apply": true, "acknowledge_strict": true, "confirm": ackedDigest, "items": strictItems}, adminHeaders)
	if acked.Code != http.StatusOK {
		t.Fatalf("acknowledged strict apply: %d %s", acked.Code, acked.Body.String())
	}
	if got := orgOf("projects", projectInB); got == nil || *got != orgS {
		t.Fatalf("project organization after strict apply: %v", got)
	}

	// A missing record or organization is reported as a conflict, never guessed.
	missing := backfill(map[string]any{"items": []map[string]any{
		{"kind": "user", "id": "11111111-1111-4111-8111-111111111111", "organization_id": orgA},
		{"kind": "project", "id": projectUnassigned, "organization_id": "22222222-2222-4222-8222-222222222222"},
	}}, adminHeaders)
	missingBody := waveDJSON(t, missing)
	missingItems := missingBody["items"].([]any)
	if missingItems[0].(map[string]any)["conflict"] != "record_not_found" || missingItems[1].(map[string]any)["conflict"] != "organization_not_found" {
		t.Fatalf("missing outcomes: %v", missingItems)
	}
}
