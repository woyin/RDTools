package store

import "testing"

// TestScheduleApplyHashMatchesPythonCanonicalJSON pins the replay digest to the
// text Python builds with json.dumps(sort_keys=True, ensure_ascii=False). The
// expectation below was computed by Python for the exact payload the parity
// corpus replays, so a separator or ordering change cannot pass unnoticed.
func TestScheduleApplyHashMatchesPythonCanonicalJSON(t *testing.T) {
	assignee := "11111111-1111-4111-8111-111111111111"
	input := ScheduleApplyInput{
		SprintID:    "1a1a1a1a-1a1a-4a1a-8a1a-1a1a1a1a1a02",
		OperationID: "parity-apply-replay",
		Assignments: []ScheduleAssignment{{
			ItemID:          "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeee4",
			AssigneeID:      &assignee,
			ReplaceExisting: false,
		}},
	}
	got := scheduleApplyHash("9f9f9f9f-9f9f-4f9f-8f9f-9f9f9f9f9f91", input)
	want := "e8adb33c7df53bbb52ad6cff58209f0b8858488179c7a59d98a04b19e0748b79"
	if got != want {
		t.Fatalf("scheduleApplyHash = %s, want %s", got, want)
	}

	// Sorting is part of the contract: the same pair reversed digests equal.
	reversed := ScheduleApplyInput{
		SprintID:    input.SprintID,
		OperationID: input.OperationID,
		Assignments: []ScheduleAssignment{{
			ItemID:          "dddddddd-dddd-4ddd-8ddd-ddddddddddd4",
			AssigneeID:      &assignee,
			ReplaceExisting: false,
		}, {
			ItemID:          "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeee4",
			AssigneeID:      &assignee,
			ReplaceExisting: false,
		}},
	}
	swapped := ScheduleApplyInput{
		SprintID:    reversed.SprintID,
		OperationID: reversed.OperationID,
		Assignments: []ScheduleAssignment{reversed.Assignments[1], reversed.Assignments[0]},
	}
	if scheduleApplyHash("9f9f9f9f-9f9f-4f9f-8f9f-9f9f9f9f9f91", reversed) != scheduleApplyHash("9f9f9f9f-9f9f-4f9f-8f9f-9f9f9f9f9f91", swapped) {
		t.Fatal("assignment order must not change the digest")
	}
}
