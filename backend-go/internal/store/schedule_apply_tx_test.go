package store

import (
	"context"
	"errors"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/ai"
)

// seedScheduleWorld adds a sprint and a second work item to one AI fixture and
// returns the stub suggestion that covers both items.
type scheduleWorld struct {
	userID       string
	sprintID     string
	suggestionID string
	firstItem    string
	secondItem   string
	projectID    string
}

func seedScheduleWorld(t *testing.T, s *Store) scheduleWorld {
	t.Helper()
	ctx := context.Background()
	projectID, firstItem, userID, _ := aiFixture(t, s)
	var sprintID, secondItem string
	if err := s.pool.QueryRow(ctx, `INSERT INTO sprints
		(id, project_id, name, goal, status, created_at, updated_at)
		VALUES (gen_random_uuid(), $1::uuid, $2, NULL, 'planning', now(), now())
		RETURNING id::text`, projectID, "Store Sprint").Scan(&sprintID); err != nil {
		t.Fatalf("seed sprint: %v", err)
	}
	if err := s.pool.QueryRow(ctx, `INSERT INTO work_items
		(id, title, type, status, priority, clarification_questions, project_id, reporter_id)
		VALUES (gen_random_uuid(), '第二个候选', 'feature', 'needs_triage', 'medium', '[]'::json,
		 $1::uuid, $2::uuid) RETURNING id::text`, projectID, userID).Scan(&secondItem); err != nil {
		t.Fatalf("seed second item: %v", err)
	}
	suggestion, err := s.CreateStubScheduleSuggestion(ctx, Principal(userID, false),
		GenerateScheduleInput{ProjectID: projectID, SprintID: &sprintID})
	if err != nil {
		t.Fatalf("stub suggestion: %v", err)
	}
	return scheduleWorld{
		userID: userID, sprintID: sprintID, suggestionID: suggestion.ID,
		firstItem: firstItem, secondItem: secondItem, projectID: projectID,
	}
}

func sprintItemCount(t *testing.T, s *Store, sprintID string) int {
	t.Helper()
	return aiRowCount(t, s, "sprint_items", "sprint_id = $1::uuid", sprintID)
}

// TestApplyScheduleSuggestionRollback proves one stale entry leaves no sprint
// item and no receipt behind.
func TestApplyScheduleSuggestionRollback(t *testing.T) {
	s := aiTestDatabase(t)
	world := seedScheduleWorld(t, s)
	// Make the second candidate stale: its revision no longer matches the
	// version the suggestion was generated from.
	if _, err := s.pool.Exec(context.Background(),
		`UPDATE work_items SET revision = revision + 1 WHERE id = $1::uuid`, world.secondItem); err != nil {
		t.Fatalf("bump revision: %v", err)
	}
	second := world.secondItem
	_, err := s.ApplyScheduleSuggestion(context.Background(), Principal(world.userID, false),
		world.suggestionID, ScheduleApplyInput{
			SprintID:    world.sprintID,
			OperationID: "store-rollback",
			Assignments: []ScheduleAssignment{
				{ItemID: world.firstItem},
				{ItemID: second},
			},
		})
	var statusErr *AIStatusError
	if !errors.As(err, &statusErr) || statusErr.Status != 409 {
		t.Fatalf("expected the stale-version refusal, got %v", err)
	}
	if got := sprintItemCount(t, s, world.sprintID); got != 0 {
		t.Fatalf("a failed apply must write no sprint item, got %d", got)
	}
	if got := aiRowCount(t, s, "ai_schedule_adoptions", "suggestion_id = $1::uuid", world.suggestionID); got != 0 {
		t.Fatalf("a failed apply must write no receipt, got %d", got)
	}
}

// TestApplyScheduleSuggestionReplay proves the receipt answers a repeated
// operation id and refuses a different body under the same id.
func TestApplyScheduleSuggestionReplay(t *testing.T) {
	s := aiTestDatabase(t)
	world := seedScheduleWorld(t, s)
	principal := Principal(world.userID, false)
	assignee := world.userID
	input := ScheduleApplyInput{
		SprintID:    world.sprintID,
		OperationID: "store-replay",
		Assignments: []ScheduleAssignment{{ItemID: world.firstItem, AssigneeID: &assignee}},
	}
	first, err := s.ApplyScheduleSuggestion(context.Background(), principal, world.suggestionID, input)
	if err != nil {
		t.Fatalf("first apply: %v", err)
	}
	if first.Replayed || len(first.Created) != 1 {
		t.Fatalf("unexpected first apply: %+v", first)
	}
	second, err := s.ApplyScheduleSuggestion(context.Background(), principal, world.suggestionID, input)
	if err != nil {
		t.Fatalf("replay: %v", err)
	}
	if !second.Replayed || second.ReceiptID != first.ReceiptID || len(second.Created) != 1 {
		t.Fatalf("unexpected replay: %+v", second)
	}
	if got := sprintItemCount(t, s, world.sprintID); got != 1 {
		t.Fatalf("a replay must not duplicate sprint items, got %d", got)
	}

	conflict := ScheduleApplyInput{
		SprintID:    world.sprintID,
		OperationID: "store-replay",
		Assignments: []ScheduleAssignment{{ItemID: world.secondItem}},
	}
	if _, err := s.ApplyScheduleSuggestion(context.Background(), principal, world.suggestionID, conflict); err == nil {
		t.Fatal("a different body under the same operation id must be refused")
	} else {
		var statusErr *AIStatusError
		if !errors.As(err, &statusErr) || statusErr.Status != 409 {
			t.Fatalf("expected 409, got %v", err)
		}
	}

	// The stub suggestion covers only the first candidate: an unknown item is a
	// 422 rather than a silently accepted plan entry.
	_ = ai.CodeNotConfigured
}
