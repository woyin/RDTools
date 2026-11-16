package store

import (
	"context"
	"errors"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

func floatPtr(value float64) *float64 { return &value }

func TestBuildSprintSnapshotAggregatesItems(t *testing.T) {
	items := []SprintItem{
		{WorkItemID: "a", Status: "in_progress", StoryPoints: floatPtr(6), RemainingEstimate: floatPtr(4)},
		{WorkItemID: "b", Status: "done", StoryPoints: floatPtr(7)},
		{WorkItemID: "c", Status: "needs_triage"},
	}
	snapshot, err := BuildSprintSnapshot("sprint", items, time.Date(2026, 1, 5, 0, 0, 0, 0, time.UTC),
		map[string]bool{"done": true, "closed": true},
		map[string]string{"in_progress": "in_progress", "done": "done", "needs_triage": "todo"})
	if err != nil {
		t.Fatalf("build snapshot: %v", err)
	}
	if snapshot.TotalItems != 3 || snapshot.CompletedItems != 1 {
		t.Fatalf("item counts: %+v", snapshot)
	}
	if snapshot.TotalPoints != 13 || snapshot.CompletedPoints != 7 {
		t.Fatalf("points: total %v completed %v", snapshot.TotalPoints, snapshot.CompletedPoints)
	}
	if snapshot.RemainingHours != 4 {
		t.Fatalf("remaining hours must ignore done items, got %v", snapshot.RemainingHours)
	}
	if string(snapshot.SnapshotItems) != `[{"work_item_id":"a","story_points":6.0,"category":"in_progress"},`+
		`{"work_item_id":"b","story_points":7.0,"category":"done"},`+
		`{"work_item_id":"c","story_points":null,"category":"todo"}]` {
		t.Fatalf("snapshot facts: %s", snapshot.SnapshotItems)
	}
}

func TestScopeChangeCountsAddedRemovedAndAdjustedPoints(t *testing.T) {
	previous := SprintSnapshot{SnapshotDate: time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC),
		SnapshotItems: []byte(`[{"work_item_id":"a","story_points":6.0,"category":"todo"},` +
			`{"work_item_id":"gone","story_points":3.0,"category":"todo"}]`)}
	current := SprintSnapshot{SnapshotDate: time.Date(2026, 1, 2, 0, 0, 0, 0, time.UTC),
		SnapshotItems: []byte(`[{"work_item_id":"a","story_points":4.0,"category":"in_progress"},` +
			`{"work_item_id":"new","story_points":2.0,"category":"todo"}]`)}
	change, ok := computeScopeChange(previous, current)
	if !ok {
		t.Fatal("both snapshots carry facts")
	}
	if change.AddedItems != 1 || change.RemovedItems != 1 {
		t.Fatalf("scope item counts: %+v", change)
	}
	if change.AddedPoints != 2 || change.RemovedPoints != 3 || change.EstimateAdjustmentPoints != -2 {
		t.Fatalf("scope points: %+v", change)
	}
	if change.NetScopePoints != -3 {
		t.Fatalf("net scope points: %+v", change)
	}
	legacy := SprintSnapshot{SnapshotDate: time.Date(2026, 1, 3, 0, 0, 0, 0, time.UTC)}
	if _, ok := computeScopeChange(current, legacy); ok {
		t.Fatal("a legacy aggregate snapshot cannot produce a scope change")
	}
}

func TestHistoryWarningsNameTheMissingHistory(t *testing.T) {
	warnings := historyWarnings(nil)
	if len(warnings) != 1 || warnings[0] != "尚无每日快照，无法生成历史趋势。" {
		t.Fatalf("empty history warning: %v", warnings)
	}
	snapshots := []SprintSnapshot{
		{SnapshotDate: time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC),
			SnapshotItems: []byte(`[{"work_item_id":"a","story_points":null,"category":"todo"}]`)},
		{SnapshotDate: time.Date(2026, 1, 4, 0, 0, 0, 0, time.UTC),
			SnapshotItems: []byte(`[{"work_item_id":"a","story_points":null,"category":"todo"}]`)},
	}
	joined := joinedWarnings(historyWarnings(snapshots))
	if joined == nil {
		t.Fatal("expected warnings for a gap and unknown estimates")
	}
	for _, fragment := range []string{"快照日期不连续", "缺少故事点估算"} {
		if !strings.Contains(*joined, fragment) {
			t.Fatalf("missing %q in %q", fragment, *joined)
		}
	}
}

// TestSprintFixturesEnforceOneActiveSprintAndRollback needs the parity fixtures.
func TestSprintFixturesEnforceOneActiveSprintAndRollback(t *testing.T) {
	databaseURL := os.Getenv("RDTOOLS_TEST_DATABASE_URL")
	if databaseURL == "" {
		t.Skip("set RDTOOLS_TEST_DATABASE_URL to run the parity fixture test")
	}
	ctx := context.Background()
	s, err := Open(ctx, databaseURL)
	if err != nil {
		t.Fatalf("open store: %v", err)
	}
	defer s.Close()

	var activeID, plannedID, userID string
	err = s.pool.QueryRow(ctx, `SELECT
		(SELECT id::text FROM sprints WHERE name = 'Parity Sprint Active'),
		(SELECT id::text FROM sprints WHERE name = 'Parity Sprint Planned'),
		(SELECT id::text FROM users WHERE username = 'parity-admin')`).Scan(&activeID, &plannedID, &userID)
	if err != nil {
		t.Skipf("parity fixtures are not present: %v", err)
	}
	principal := authz.Principal{UserID: userID, IsAdmin: true}

	if _, err := s.StartSprint(ctx, principal, plannedID); err == nil {
		t.Fatal("a second active sprint must be rejected")
	} else {
		var rule RuleError
		if !errors.As(err, &rule) || rule.Status != 409 || rule.Detail != "该项目已有进行中的迭代" {
			t.Fatalf("unexpected error: %v", err)
		}
	}

	var membersBefore int
	if err := s.pool.QueryRow(ctx, `SELECT count(*) FROM sprint_items WHERE sprint_id = $1::uuid`,
		activeID).Scan(&membersBefore); err != nil {
		t.Fatalf("count members: %v", err)
	}
	sprintCompleteHook = func() error { return errors.New("injected failure") }
	defer func() { sprintCompleteHook = nil }()
	if _, err := s.CompleteSprint(ctx, principal, activeID, "backlog", nil); err == nil {
		t.Fatal("the injected failure must abort the completion")
	}
	sprintCompleteHook = nil

	var status string
	if err := s.pool.QueryRow(ctx, `SELECT status FROM sprints WHERE id = $1::uuid`, activeID).Scan(&status); err != nil {
		t.Fatalf("reload sprint: %v", err)
	}
	if status != SprintActive {
		t.Fatalf("a failed completion must leave the sprint active, got %s", status)
	}
	var membersAfter, snapshotsAfter int
	if err := s.pool.QueryRow(ctx, `SELECT count(*) FROM sprint_items WHERE sprint_id = $1::uuid`,
		activeID).Scan(&membersAfter); err != nil {
		t.Fatalf("count members: %v", err)
	}
	if err := s.pool.QueryRow(ctx, `SELECT count(*) FROM sprint_snapshots WHERE sprint_id = $1::uuid
		AND snapshot_date = CURRENT_DATE`, activeID).Scan(&snapshotsAfter); err != nil {
		t.Fatalf("count snapshots: %v", err)
	}
	if membersAfter != membersBefore || snapshotsAfter != 0 {
		t.Fatalf("a failed completion must roll back memberships and the snapshot, got %d/%d want %d/0",
			membersAfter, snapshotsAfter, membersBefore)
	}
}
