package store

// The loader tests need real rows: candidate facts, executor capacity and the
// velocity fallback all come from the database.

import (
	"context"
	"errors"
	"net/http"
	"testing"
	"time"
)

func seedSecondItem(t *testing.T, s *Store, projectID, userID, status string, points float64) string {
	t.Helper()
	var itemID string
	err := s.pool.QueryRow(context.Background(), `INSERT INTO work_items
		(id, title, type, status, priority, story_points, clarification_questions,
		 project_id, reporter_id)
		VALUES (gen_random_uuid(), '第二候选', 'task', $1, 'urgent', $2, '[]'::json,
		 $3::uuid, $4::uuid) RETURNING id::text`, status, points, projectID, userID).Scan(&itemID)
	if err != nil {
		t.Fatalf("seed second item: %v", err)
	}
	return itemID
}

func seedCompletedSprint(t *testing.T, s *Store, projectID string, completedPoints float64) string {
	t.Helper()
	ctx := context.Background()
	var sprintID string
	err := s.pool.QueryRow(ctx, `INSERT INTO sprints
		(id, project_id, name, goal, status, start_date, end_date, created_at, updated_at)
		VALUES (gen_random_uuid(), $1::uuid, '已完成迭代', NULL, 'completed',
		 now() - interval '20 days', now() - interval '6 days', now(), now())
		RETURNING id::text`, projectID).Scan(&sprintID)
	if err != nil {
		t.Fatalf("seed completed sprint: %v", err)
	}
	if _, err := s.pool.Exec(ctx, `INSERT INTO sprint_snapshots
		(id, sprint_id, snapshot_date, total_items, completed_items, total_points,
		 completed_points, remaining_hours, snapshot_items)
		VALUES (gen_random_uuid(), $1::uuid, now() - interval '6 days', 2, 1, 9, $2, 0, NULL)`,
		sprintID, completedPoints); err != nil {
		t.Fatalf("seed snapshot: %v", err)
	}
	return sprintID
}

// TestCollectScheduleInputsBuildsCandidateFacts proves the prompt inputs carry
// the reference fields, the blocker facts and the executor list.
func TestCollectScheduleInputsBuildsCandidateFacts(t *testing.T) {
	s := aiTestDatabase(t)
	projectID, firstItem, userID, _ := aiFixture(t, s)
	secondItem := seedSecondItem(t, s, projectID, userID, "ready_for_planning", 3)
	if _, err := s.pool.Exec(context.Background(), `INSERT INTO work_item_links
		(id, source_id, target_id, link_type, created_at)
		VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'blocks', now())`,
		firstItem, secondItem); err != nil {
		t.Fatalf("seed link: %v", err)
	}

	inputs, err := s.collectScheduleInputs(context.Background(), projectID, nil, nil)
	if err != nil {
		t.Fatalf("collect: %v", err)
	}
	if len(inputs.Candidates) != 2 {
		t.Fatalf("expected both items, got %+v", inputs.Candidates)
	}
	// priority ASC keeps 'high' before 'urgent'.
	if inputs.Candidates[1].ID != secondItem {
		t.Fatalf("unexpected candidate order: %+v", inputs.Candidates)
	}
	candidate := inputs.Candidates[1]
	if candidate.Type != "task" || candidate.Priority != "urgent" || candidate.StoryPoints == nil || *candidate.StoryPoints != 3 {
		t.Fatalf("the candidate facts are incomplete: %+v", candidate)
	}
	if len(candidate.BlockedBy) != 1 || candidate.BlockedBy[0].ID != firstItem {
		t.Fatalf("the blocker facts are missing: %+v", candidate.BlockedBy)
	}
	if candidate.BlockedBy[0].Status != "needs_triage" {
		t.Fatalf("the blocker status is wrong: %+v", candidate.BlockedBy[0])
	}
	if len(inputs.Executors) != 1 || inputs.Executors[0].ID != userID {
		t.Fatalf("the executor list is wrong: %+v", inputs.Executors)
	}
	if inputs.Executors[0].Kind != "human" || inputs.Executors[0].Username == "" {
		t.Fatalf("the executor facts are incomplete: %+v", inputs.Executors[0])
	}
	if inputs.CapacityPoints != nil || inputs.CapacitySource != "unknown" {
		t.Fatalf("without history the capacity stays unknown: %v %q",
			inputs.CapacityPoints, inputs.CapacitySource)
	}
	if inputs.SprintDurationDays != scheduleDefaultDurationDays {
		t.Fatalf("unexpected default duration: %d", inputs.SprintDurationDays)
	}
}

// TestCollectScheduleInputsUsesVelocityFallback proves the capacity fallback
// reads the completed-sprint velocity average instead of reporting unknown.
func TestCollectScheduleInputsUsesVelocityFallback(t *testing.T) {
	s := aiTestDatabase(t)
	projectID, _, _, _ := aiFixture(t, s)
	seedCompletedSprint(t, s, projectID, 5)

	inputs, err := s.collectScheduleInputs(context.Background(), projectID, nil, nil)
	if err != nil {
		t.Fatalf("collect: %v", err)
	}
	if inputs.CapacityPoints == nil || *inputs.CapacityPoints != 5 {
		t.Fatalf("expected the velocity capacity, got %v", inputs.CapacityPoints)
	}
	if inputs.CapacitySource != "completed_sprint_velocity" {
		t.Fatalf("unexpected capacity source: %q", inputs.CapacitySource)
	}

	requested := 3.0
	requestedInputs, err := s.collectScheduleInputs(context.Background(), projectID, nil, &requested)
	if err != nil {
		t.Fatalf("collect requested: %v", err)
	}
	if requestedInputs.CapacityPoints == nil || *requestedInputs.CapacityPoints != 3 ||
		requestedInputs.CapacitySource != "request" {
		t.Fatalf("an explicit capacity must win: %v %q",
			requestedInputs.CapacityPoints, requestedInputs.CapacitySource)
	}
}

// TestCollectScheduleInputsRejectsForeignSprint proves a sprint of another
// project is refused before any prompt input is built.
func TestCollectScheduleInputsRejectsForeignSprint(t *testing.T) {
	s := aiTestDatabase(t)
	projectID, _, userID, _ := aiFixture(t, s)
	ctx := context.Background()
	var otherProject string
	if err := s.pool.QueryRow(ctx, `INSERT INTO projects (id, name, key, status, owner_id)
		VALUES (gen_random_uuid(), '其他项目', $1, 'active', $2::uuid) RETURNING id::text`,
		"FOREIGN"+newCallID()[:6], userID).Scan(&otherProject); err != nil {
		t.Fatalf("seed other project: %v", err)
	}
	t.Cleanup(func() {
		cleanup := context.Background()
		if _, err := s.pool.Exec(cleanup,
			`DELETE FROM sprints WHERE project_id = $1::uuid`, otherProject); err != nil {
			t.Errorf("cleanup other sprints: %v", err)
		}
		if _, err := s.pool.Exec(cleanup,
			`DELETE FROM projects WHERE id = $1::uuid`, otherProject); err != nil {
			t.Errorf("cleanup other project: %v", err)
		}
	})
	var foreignSprint string
	if err := s.pool.QueryRow(ctx, `INSERT INTO sprints
		(id, project_id, name, goal, status, start_date, end_date, created_at, updated_at)
		VALUES (gen_random_uuid(), $1::uuid, '外部迭代', NULL, 'planning',
		 $2::date, $3::date, now(), now()) RETURNING id::text`,
		otherProject, time.Now(), time.Now().AddDate(0, 0, 13)).Scan(&foreignSprint); err != nil {
		t.Fatalf("seed foreign sprint: %v", err)
	}

	_, err := s.collectScheduleInputs(ctx, projectID, &foreignSprint, nil)
	var statusErr *AIStatusError
	if !errors.As(err, &statusErr) || statusErr.Status != http.StatusUnprocessableEntity {
		t.Fatalf("expected a 422 refusal, got %v", err)
	}
}
