package store

import (
	"context"
	"errors"
	"testing"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
)

type stubRow struct{ err error }

func (r stubRow) Scan(dest ...any) error { return r.err }

type stubQuerier struct{ row pgx.Row }

func (q stubQuerier) QueryRow(ctx context.Context, sql string, args ...any) pgx.Row {
	return q.row
}

func (q stubQuerier) Query(ctx context.Context, sql string, args ...any) (pgx.Rows, error) {
	return nil, errors.New("unused")
}

func (q stubQuerier) Exec(ctx context.Context, sql string, args ...any) (pgconn.CommandTag, error) {
	return pgconn.CommandTag{}, errors.New("unused")
}

func TestFixedTransitionsMatchThePythonTable(t *testing.T) {
	allowed := [][2]string{
		{"needs_triage", "needs_review"},
		{"needs_triage", "ready_for_planning"},
		{"needs_triage", "in_progress"},
		{"needs_triage", "closed"},
		{"needs_review", "needs_triage"},
		{"ready_for_planning", "in_progress"},
		{"in_progress", "needs_validation"},
		{"needs_validation", "in_progress"},
		{"needs_validation", "done"},
		{"needs_validation", "closed"},
		{"done", "closed"},
		{"done", "done"},
	}
	for _, hop := range allowed {
		if !FixedTransitionAllowed(hop[0], hop[1]) {
			t.Fatalf("expected %s -> %s to be allowed", hop[0], hop[1])
		}
	}
	rejected := [][2]string{
		{"needs_triage", "done"},
		{"needs_triage", "needs_validation"},
		{"in_progress", "done"},
		{"done", "in_progress"},
		{"closed", "needs_triage"},
	}
	for _, hop := range rejected {
		if FixedTransitionAllowed(hop[0], hop[1]) {
			t.Fatalf("expected %s -> %s to be rejected", hop[0], hop[1])
		}
	}
}

func TestResolutionFollowsTheStatusCategory(t *testing.T) {
	missing := ""
	done := "done"
	if value, set := ResolutionFor("done", nil); !set || value != "done" {
		t.Fatalf("entering done without a resolution must default to done, got %q set=%v", value, set)
	}
	if _, set := ResolutionFor("done", &done); set {
		t.Fatal("an existing resolution must be kept")
	}
	if value, set := ResolutionFor("in_progress", &done); !set || value != "" {
		t.Fatalf("leaving the done class must clear the resolution, got %q set=%v", value, set)
	}
	if _, set := ResolutionFor("in_progress", nil); set {
		t.Fatal("a null resolution outside the done class must stay untouched")
	}
	if _, set := ResolutionFor("todo", &missing); !set {
		t.Fatal("an empty resolution must still be cleared when leaving the done class")
	}
}

func TestIncrementRankMatchesTheFractionalIndexHelper(t *testing.T) {
	cases := map[string]string{"": "0", "0": "1", "1": "2", "9": "A", "z": "z0", "az": "b", "a": "b"}
	for input, want := range cases {
		got, err := IncrementRank(input)
		if err != nil {
			t.Fatalf("IncrementRank(%q): %v", input, err)
		}
		if got != want {
			t.Fatalf("IncrementRank(%q) = %q, want %q", input, got, want)
		}
	}
	if _, err := IncrementRank("a-b"); err == nil {
		t.Fatal("expected an invalid rank to be rejected")
	}
}

func TestFieldCASReportsRevisionConflict(t *testing.T) {
	err := applyFieldsCAS(context.Background(),
		stubQuerier{row: stubRow{err: pgx.ErrNoRows}},
		"33333333-3333-4333-8333-333333333333",
		map[string]any{"title": "stale"},
		1)
	if !errors.Is(err, ErrRevisionConflict) {
		t.Fatalf("expected ErrRevisionConflict, got %v", err)
	}
}
