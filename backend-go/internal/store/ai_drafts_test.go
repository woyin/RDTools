package store

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// pythonSnapshotHash is backend/.venv/bin/python computing
// sha256(json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
// for the snapshot built by aiStackedItem below.
const pythonSnapshotHash = "00784f5fbb8f73f5230edcac63fbebea4d93f18b162a910e63a9839629299632"

func aiStackedItem() WorkItem {
	typeName := "feature"
	priority := "high"
	acceptance := "可导出"
	return WorkItem{
		ID:                 "11111111-1111-1111-1111-111111111111",
		Title:              "导出报表为 PDF <b>&</b>",
		Type:               typeName,
		Priority:           priority,
		AcceptanceCriteria: &acceptance,
		Revision:           3,
	}
}

// TestRefinementSnapshotHashMatchesPython keeps original_values.revision and
// source_hash comparable with the Python drafts the parity corpus stores.
func TestRefinementSnapshotHashMatchesPython(t *testing.T) {
	snapshot, err := refinementSnapshot(aiStackedItem())
	if err != nil {
		t.Fatalf("snapshot: %v", err)
	}
	if got := snapshot["clarification_questions"]; got == nil {
		t.Fatal("a missing clarification list must snapshot as an empty list")
	}
	hash, err := snapshotHash(snapshot)
	if err != nil {
		t.Fatalf("hash: %v", err)
	}
	if hash != pythonSnapshotHash {
		t.Fatalf("hash drift from Python: got %s want %s", hash, pythonSnapshotHash)
	}
}

func TestRefinementPayloadKeepsOriginalValues(t *testing.T) {
	snapshot, err := refinementSnapshot(aiStackedItem())
	if err != nil {
		t.Fatalf("snapshot: %v", err)
	}
	parsed := map[string]any{
		"suggestions": map[string]any{
			"title": map[string]any{"value": "新标题", "certainty": "fact", "reason": "原文"},
		},
	}
	payload, err := refinementPayload(parsed, snapshot)
	if err != nil {
		t.Fatalf("payload: %v", err)
	}
	var stored map[string]any
	if err := json.Unmarshal(payload, &stored); err != nil {
		t.Fatalf("decode payload: %v", err)
	}
	if stored["original_values"] == nil {
		t.Fatal("the payload must carry the source snapshot")
	}
	if _, ok := stored["suggestions"].(map[string]any)["title"]; !ok {
		t.Fatalf("the payload must carry the suggestions: %v", stored)
	}
	questions, ok := stored["clarification_questions"].([]any)
	if !ok || len(questions) != 0 {
		t.Fatalf("a missing clarification list must default to [], got %v", stored["clarification_questions"])
	}
}

func TestRefinementMessagesCarrySnapshotAsJSON(t *testing.T) {
	snapshot, err := refinementSnapshot(aiStackedItem())
	if err != nil {
		t.Fatalf("snapshot: %v", err)
	}
	messages := refinementMessages(snapshot)
	if len(messages) != 2 || messages[0].Role != "system" || messages[1].Role != "user" {
		t.Fatalf("unexpected prompt shape: %+v", messages)
	}
	if !strings.Contains(messages[1].Content, "\"revision\":3") {
		t.Fatalf("the user message must carry the snapshot JSON, got %s", messages[1].Content)
	}
	for _, field := range []string{"clarification_questions", "execution_constraints", "acceptance_criteria"} {
		if !strings.Contains(messages[0].Content, field) {
			t.Fatalf("the built-in prompt must name %s", field)
		}
	}
}

func TestRefinementUsageKeepsCostUnknownForUnpricedModel(t *testing.T) {
	prompt, completion, total := 100, 20, 120
	usage := refinementUsage(ai.Completion{
		Content: "{}",
		Usage:   ai.Usage{PromptTokens: &prompt, CompletionTokens: &completion, TotalTokens: &total, RequestID: "cmpl-1"},
	}, "gpt-4o-mini", "openai")
	if usage.MeasurementStatus != "measured" || usage.TotalTokens == nil || *usage.TotalTokens != 120 {
		t.Fatalf("unexpected usage: %+v", usage)
	}
	if usage.CostUSD == nil || *usage.CostUSD <= 0 {
		t.Fatalf("a priced model must produce a cost, got %v", usage.CostUSD)
	}
	if usage.ProviderRequestID == nil || *usage.ProviderRequestID != "cmpl-1" {
		t.Fatalf("the provider request id must be kept, got %v", usage.ProviderRequestID)
	}
	unpriced := refinementUsage(ai.Completion{Usage: ai.Usage{}}, "mystery-model", "openai")
	if unpriced.CostUSD != nil {
		t.Fatalf("an unpriced model must leave cost unknown, got %v", unpriced.CostUSD)
	}
	if unpriced.MeasurementStatus != "unreported" {
		t.Fatalf("no reported tokens must be marked unreported, got %s", unpriced.MeasurementStatus)
	}
}

// aiTestDatabase skips a test until the parity database is available. The
// budget reservation, the draft row and the usage row all need PostgreSQL.
func aiTestDatabase(t *testing.T) *Store {
	t.Helper()
	databaseURL := os.Getenv("RDTOOLS_TEST_DATABASE_URL")
	if databaseURL == "" {
		t.Skip("set RDTOOLS_TEST_DATABASE_URL to run the AI store fixture tests")
	}
	ctx := context.Background()
	s, err := Open(ctx, databaseURL)
	if err != nil {
		t.Fatalf("open store: %v", err)
	}
	t.Cleanup(s.Close)
	return s
}

// aiFixture seeds one isolated project, its owner membership and one work item,
// then removes them again. The tests therefore never depend on the parity
// corpus and never read another project's budget state.
func aiFixture(t *testing.T, s *Store) (projectID, itemID, userID, model string) {
	t.Helper()
	ctx := context.Background()
	suffix := newCallID()[:8]
	err := s.pool.QueryRow(ctx, `INSERT INTO users (id, username, email, is_active, role)
		VALUES (gen_random_uuid(), $1, $2, true, 'member') RETURNING id::text`,
		"ai-owner-"+suffix, "ai-owner-"+suffix+"@example.test").Scan(&userID)
	if err != nil {
		t.Fatalf("seed user: %v", err)
	}
	var projectKey = "A" + strings.ToUpper(suffix[:6])
	err = s.pool.QueryRow(ctx, `INSERT INTO projects (id, name, key, status, owner_id)
		VALUES (gen_random_uuid(), $1, $2, 'active', $3::uuid) RETURNING id::text`,
		"AI "+suffix, projectKey, userID).Scan(&projectID)
	if err != nil {
		t.Fatalf("seed project: %v", err)
	}
	t.Cleanup(func() {
		cleanup := context.Background()
		for _, statement := range []string{
			`DELETE FROM ai_usage_records WHERE project_id = $1::uuid`,
			`DELETE FROM ai_drafts WHERE project_id = $1::uuid`,
			`DELETE FROM ai_draft_adoptions WHERE draft_id IN (SELECT id FROM ai_drafts WHERE project_id = $1::uuid)`,
			`DELETE FROM ai_decision_events WHERE project_id = $1::uuid`,
			`DELETE FROM ai_budget_reservations WHERE project_id = $1::uuid`,
			`DELETE FROM ai_schedule_adoptions WHERE suggestion_id IN
				(SELECT id FROM ai_schedule_suggestions WHERE project_id = $1::uuid)`,
			`DELETE FROM ai_schedule_suggestions WHERE project_id = $1::uuid`,
			`DELETE FROM sprint_items WHERE sprint_id IN
				(SELECT id FROM sprints WHERE project_id = $1::uuid)`,
			`DELETE FROM sprint_snapshots WHERE sprint_id IN
				(SELECT id FROM sprints WHERE project_id = $1::uuid)`,
			`DELETE FROM sprints WHERE project_id = $1::uuid`,
			`DELETE FROM work_item_links WHERE source_id IN
				(SELECT id FROM work_items WHERE project_id = $1::uuid)
				OR target_id IN (SELECT id FROM work_items WHERE project_id = $1::uuid)`,
			`DELETE FROM work_items WHERE project_id = $1::uuid`,
			`DELETE FROM project_members WHERE project_id = $1::uuid`,
			`DELETE FROM projects WHERE id = $1::uuid`,
		} {
			if _, err := s.pool.Exec(cleanup, statement, projectID); err != nil {
				t.Errorf("cleanup %q: %v", statement, err)
			}
		}
		if _, err := s.pool.Exec(cleanup, `DELETE FROM users WHERE id = $1::uuid`, userID); err != nil {
			t.Errorf("cleanup user: %v", err)
		}
	})
	_, err = s.pool.Exec(ctx, `INSERT INTO project_members (id, project_id, user_id, role)
		VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'owner')`, projectID, userID)
	if err != nil {
		t.Fatalf("seed membership: %v", err)
	}
	err = s.pool.QueryRow(ctx, `INSERT INTO work_items
		(id, title, type, status, priority, clarification_questions, project_id, reporter_id)
		VALUES (gen_random_uuid(), $1, 'feature', 'needs_triage', 'high', '[]'::json,
		 $2::uuid, $3::uuid) RETURNING id::text`,
		"AI 测试事项 "+suffix, projectID, userID).Scan(&itemID)
	if err != nil {
		t.Fatalf("seed work item: %v", err)
	}
	model = "gpt-4o-mini"
	return projectID, itemID, userID, model
}

// seedOutsider creates a user with no project role, for the authorization test.
func seedOutsider(t *testing.T, s *Store) string {
	t.Helper()
	suffix := newCallID()[:8]
	var userID string
	err := s.pool.QueryRow(context.Background(), `INSERT INTO users (id, username, email, is_active, role)
		VALUES (gen_random_uuid(), $1, $2, true, 'member') RETURNING id::text`,
		"ai-outsider-"+suffix, "ai-outsider-"+suffix+"@example.test").Scan(&userID)
	if err != nil {
		t.Fatalf("seed outsider: %v", err)
	}
	t.Cleanup(func() {
		if _, err := s.pool.Exec(context.Background(), `DELETE FROM users WHERE id = $1::uuid`, userID); err != nil {
			t.Errorf("cleanup outsider: %v", err)
		}
	})
	return userID
}

func aiRowCount(t *testing.T, s *Store, table, where string, args ...any) int {
	t.Helper()
	var count int
	query := "SELECT count(*) FROM " + table + " WHERE " + where
	if err := s.pool.QueryRow(context.Background(), query, args...).Scan(&count); err != nil {
		t.Fatalf("count %s: %v", table, err)
	}
	return count
}

// TestGenerateRefinementDraftWritesDraftUsageAndSettlement proves the ordered
// chain leaves exactly one draft, one usage row and a settled reservation.
func TestGenerateRefinementDraftWritesDraftUsageAndSettlement(t *testing.T) {
	s := aiTestDatabase(t)
	projectID, itemID, userID, model := aiFixture(t, s)
	principal := Principal(userID, false)
	draftsBefore := aiRowCount(t, s, "ai_drafts", "project_id = $1::uuid", projectID)

	answer := `{"suggestions":{"title":{"value":"新标题","certainty":"fact","reason":"原文"}},"clarification_questions":[]}`
	draft, err := s.GenerateRefinementDraft(context.Background(), principal,
		GenerateRequest{WorkItemID: itemID, MaxTokens: 512},
		func(_ context.Context, messages []ai.Message, _ int) (ai.Completion, error) {
			if len(messages) != 2 {
				t.Fatalf("expected the built-in prompt, got %d messages", len(messages))
			}
			prompt, completion, total := 90, 30, 120
			return ai.Completion{Content: answer, Usage: ai.Usage{
				PromptTokens: &prompt, CompletionTokens: &completion, TotalTokens: &total,
			}}, nil
		}, "openai", model)
	if err != nil {
		t.Fatalf("generate: %v", err)
	}
	if draft.Kind != AIDraftKindRequirementRefinement || draft.Status != "pending" {
		t.Fatalf("unexpected draft: %+v", draft)
	}
	if draft.SourceRef == nil || !strings.HasPrefix(*draft.SourceRef, "work_item:") {
		t.Fatalf("expected the work item source ref, got %v", draft.SourceRef)
	}
	if draft.PromptVersion != RefinementPromptVersion {
		t.Fatalf("expected %s, got %s", RefinementPromptVersion, draft.PromptVersion)
	}
	if got := aiRowCount(t, s, "ai_drafts", "project_id = $1::uuid", projectID); got != draftsBefore+1 {
		t.Fatalf("expected exactly one new draft, got %d", got)
	}
	if got := aiRowCount(t, s, "ai_usage_records", "draft_id = $1::uuid", draft.ID); got != 1 {
		t.Fatalf("expected one usage row for the draft, got %d", got)
	}
	if got := aiRowCount(t, s, "ai_budget_reservations",
		"project_id = $1::uuid AND status = 'reserved' AND expires_at > now()", projectID); got != 0 {
		t.Fatalf("no reservation may stay open for this project, got %d", got)
	}
}

// TestGenerateRefinementDraftBudgetGateLeavesNoRows proves a rejected budget
// writes no draft and no usage row.
func TestGenerateRefinementDraftBudgetGateLeavesNoRows(t *testing.T) {
	s := aiTestDatabase(t)
	projectID, itemID, userID, model := aiFixture(t, s)
	ctx := context.Background()
	if _, err := s.pool.Exec(ctx, `UPDATE projects SET ai_settings = '{"monthly_token_budget": 1}'::json WHERE id = $1::uuid`, projectID); err != nil {
		t.Fatalf("set budget: %v", err)
	}
	draftsBefore := aiRowCount(t, s, "ai_drafts", "project_id = $1::uuid", projectID)
	usageBefore := aiRowCount(t, s, "ai_usage_records", "project_id = $1::uuid", projectID)

	called := false
	_, err := s.GenerateRefinementDraft(ctx, Principal(userID, false),
		GenerateRequest{WorkItemID: itemID, MaxTokens: 4096},
		func(context.Context, []ai.Message, int) (ai.Completion, error) {
			called = true
			return ai.Completion{}, errors.New("must not be called")
		}, "openai", model)
	var aiErr *ai.Error
	if !errors.As(err, &aiErr) || aiErr.Code != ai.CodeBudgetExceeded {
		t.Fatalf("expected %s, got %v", ai.CodeBudgetExceeded, err)
	}
	if called {
		t.Fatal("a rejected budget must not reach the provider")
	}
	if got := aiRowCount(t, s, "ai_drafts", "project_id = $1::uuid", projectID); got != draftsBefore {
		t.Fatalf("a rejected budget must write no draft, got %d", got)
	}
	if got := aiRowCount(t, s, "ai_usage_records", "project_id = $1::uuid", projectID); got != usageBefore {
		t.Fatalf("a rejected budget must write no usage row, got %d", got)
	}
}

// TestGenerateRefinementDraftProviderFailureReleasesBudget proves a provider
// or parse failure writes no draft and releases the reservation.
func TestGenerateRefinementDraftProviderFailureReleasesBudget(t *testing.T) {
	s := aiTestDatabase(t)
	projectID, itemID, userID, model := aiFixture(t, s)
	ctx := context.Background()
	// A ceiling makes a reservation exist, so the release path is exercised.
	if _, err := s.pool.Exec(ctx, `UPDATE projects SET ai_settings = '{"monthly_token_budget": 1000000}'::json WHERE id = $1::uuid`, projectID); err != nil {
		t.Fatalf("set budget: %v", err)
	}
	principal := Principal(userID, false)
	draftsBefore := aiRowCount(t, s, "ai_drafts", "project_id = $1::uuid", projectID)

	_, err := s.GenerateRefinementDraft(ctx, principal,
		GenerateRequest{WorkItemID: itemID, MaxTokens: 512},
		func(context.Context, []ai.Message, int) (ai.Completion, error) {
			return ai.Completion{}, &ai.Error{Code: ai.CodeInvalidDraftResponse, Message: "upstream"}
		}, "openai", model)
	var aiErr *ai.Error
	if !errors.As(err, &aiErr) || aiErr.Code != ai.CodeInvalidDraftResponse {
		t.Fatalf("expected the provider failure, got %v", err)
	}
	if got := aiRowCount(t, s, "ai_drafts", "project_id = $1::uuid", projectID); got != draftsBefore {
		t.Fatalf("a provider failure must write no draft, got %d", got)
	}
	if got := aiRowCount(t, s, "ai_budget_reservations",
		"project_id = $1::uuid AND status = 'reserved' AND expires_at > now()", projectID); got != 0 {
		t.Fatalf("a provider failure must release the reservation, got %d open", got)
	}

	// An unparseable answer is rejected the same way and never reaches the DB.
	_, err = s.GenerateRefinementDraft(ctx, principal,
		GenerateRequest{WorkItemID: itemID, MaxTokens: 512},
		func(context.Context, []ai.Message, int) (ai.Completion, error) {
			return ai.Completion{Content: "not json"}, nil
		}, "openai", model)
	if !errors.As(err, &aiErr) || aiErr.Code != ai.CodeInvalidDraftResponse {
		t.Fatalf("expected the parse failure, got %v", err)
	}
	if got := aiRowCount(t, s, "ai_drafts", "project_id = $1::uuid", projectID); got != draftsBefore {
		t.Fatalf("a parse failure must write no draft, got %d", got)
	}
}

// TestGenerateRefinementDraftFeatureDisabled proves the feature switch is a
// 403 ai_feature_disabled before any reservation.
func TestGenerateRefinementDraftFeatureDisabled(t *testing.T) {
	s := aiTestDatabase(t)
	projectID, itemID, userID, model := aiFixture(t, s)
	ctx := context.Background()
	if _, err := s.pool.Exec(ctx, `UPDATE projects SET ai_settings = '{"enabled_features": {"requirement.refine": false}}'::json WHERE id = $1::uuid`, projectID); err != nil {
		t.Fatalf("disable feature: %v", err)
	}
	_, err := s.GenerateRefinementDraft(ctx, Principal(userID, false),
		GenerateRequest{WorkItemID: itemID, MaxTokens: 512},
		func(context.Context, []ai.Message, int) (ai.Completion, error) {
			t.Fatal("a disabled feature must not reach the provider")
			return ai.Completion{}, nil
		}, "openai", model)
	var aiErr *ai.Error
	if !errors.As(err, &aiErr) || aiErr.Code != ai.CodeFeatureDisabled {
		t.Fatalf("expected %s, got %v", ai.CodeFeatureDisabled, err)
	}
	if aiErr.Fields["feature_id"] != RefinementFeatureID {
		t.Fatalf("expected the feature id in the error, got %v", aiErr.Fields)
	}
}

// TestGenerateRefinementDraftRequiresCreatePermission proves an outsider is
// refused before any provider call.
func TestGenerateRefinementDraftRequiresCreatePermission(t *testing.T) {
	s := aiTestDatabase(t)
	_, itemID, _, model := aiFixture(t, s)
	ctx := context.Background()
	outsider := seedOutsider(t, s)
	_, err := s.GenerateRefinementDraft(ctx, Principal(outsider, false),
		GenerateRequest{WorkItemID: itemID, MaxTokens: 512},
		func(context.Context, []ai.Message, int) (ai.Completion, error) {
			t.Fatal("an unauthorized caller must not reach the provider")
			return ai.Completion{}, nil
		}, "openai", model)
	if err == nil {
		t.Fatal("expected a permission failure")
	}
	if !errors.Is(err, authz.ErrNotProjectMember) && !errors.Is(err, authz.ErrPermissionDenied) {
		t.Fatalf("expected an authz failure, got %v", err)
	}
}

// TestReserveAIBudgetNoCeilingWritesNoRow proves a project without a budget
// gets no reservation row.
func TestReserveAIBudgetNoCeilingWritesNoRow(t *testing.T) {
	s := aiTestDatabase(t)
	projectID, _, _, model := aiFixture(t, s)
	ctx := context.Background()
	reservation, err := s.ReserveAIBudget(ctx, projectID, RefinementFeatureID,
		[]ai.Message{{Role: "user", Content: "x"}}, 4096, model)
	if err != nil {
		t.Fatalf("reserve: %v", err)
	}
	if reservation != nil {
		t.Fatalf("a project without a ceiling must not reserve, got %+v", reservation)
	}
}
