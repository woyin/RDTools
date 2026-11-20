package store

import (
	"context"
	"errors"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/ai"
)

func setProjectBudget(t *testing.T, s *Store, projectID, settings string) {
	t.Helper()
	if _, err := s.pool.Exec(context.Background(),
		`UPDATE projects SET ai_settings = $2::json WHERE id = $1::uuid`, projectID, settings); err != nil {
		t.Fatalf("set ai_settings: %v", err)
	}
}

func reserve(s *Store, projectID string, messages []ai.Message, maxTokens int) (*BudgetReservation, error) {
	return s.ReserveAIBudget(context.Background(), projectID, RefinementFeatureID, messages, maxTokens, "gpt-4o-mini")
}

// TestReserveAIBudgetSerializesConcurrentCalls proves the project row lock and
// the month-to-date totals keep two competing calls inside one ceiling: the
// first reserves, the second sees the active reservation and fails closed.
func TestReserveAIBudgetSerializesConcurrentCalls(t *testing.T) {
	s := aiTestDatabase(t)
	projectID, _, _, _ := aiFixture(t, s)
	setProjectBudget(t, s, projectID, `{"monthly_token_budget": 5000}`)
	messages := []ai.Message{{Role: "user", Content: "并发预留"}}

	type outcome struct {
		reservation *BudgetReservation
		err         error
	}
	start := make(chan struct{})
	results := make(chan outcome, 2)
	for index := 0; index < 2; index++ {
		go func() {
			<-start
			reservation, err := reserve(s, projectID, messages, 4096)
			results <- outcome{reservation: reservation, err: err}
		}()
	}
	close(start)

	reserved, rejected := 0, 0
	for index := 0; index < 2; index++ {
		result := <-results
		switch {
		case result.err == nil && result.reservation != nil:
			reserved++
		case result.err != nil:
			var aiErr *ai.Error
			if !errors.As(result.err, &aiErr) || aiErr.Code != ai.CodeBudgetExceeded {
				t.Fatalf("expected %s, got %v", ai.CodeBudgetExceeded, result.err)
			}
			rejected++
		default:
			t.Fatalf("unexpected outcome: %+v", result)
		}
	}
	if reserved != 1 || rejected != 1 {
		t.Fatalf("expected exactly one reservation and one rejection, got %d/%d", reserved, rejected)
	}
	if got := aiRowCount(t, s, "ai_budget_reservations",
		"project_id = $1::uuid AND status = 'reserved'", projectID); got != 1 {
		t.Fatalf("expected one open reservation, got %d", got)
	}
}

// TestReserveAIBudgetReleaseThenRetrySucceeds proves a released reservation
// frees the ceiling again, so a failed call can be retried.
func TestReserveAIBudgetReleaseThenRetrySucceeds(t *testing.T) {
	s := aiTestDatabase(t)
	projectID, _, _, _ := aiFixture(t, s)
	setProjectBudget(t, s, projectID, `{"monthly_token_budget": 5000}`)
	messages := []ai.Message{{Role: "user", Content: "先失败再重试"}}

	first, err := reserve(s, projectID, messages, 4096)
	if err != nil || first == nil {
		t.Fatalf("first reservation: %v %+v", err, first)
	}
	// The ceiling is now taken: a second call must fail closed.
	if _, err := reserve(s, projectID, messages, 4096); err == nil {
		t.Fatal("a taken ceiling must reject the next call")
	}
	if err := s.ReleaseAIBudget(context.Background(), first.ID); err != nil {
		t.Fatalf("release: %v", err)
	}
	if got := aiRowCount(t, s, "ai_budget_reservations",
		"id = $1::uuid AND status = 'released'", first.ID); got != 1 {
		t.Fatalf("expected the reservation to be released, got %d", got)
	}
	second, err := reserve(s, projectID, messages, 4096)
	if err != nil || second == nil {
		t.Fatalf("retry after release must reserve: %v %+v", err, second)
	}
	if second.ID == first.ID {
		t.Fatal("a retry must create its own reservation row")
	}
}

// TestSettleAIBudgetAccountsMeasuredUsage proves a settled reservation keeps
// counting against the ceiling, while the reserved row is closed.
func TestSettleAIBudgetAccountsMeasuredUsage(t *testing.T) {
	s := aiTestDatabase(t)
	projectID, _, _, _ := aiFixture(t, s)
	setProjectBudget(t, s, projectID, `{"monthly_token_budget": 5000}`)
	messages := []ai.Message{{Role: "user", Content: "结算计入用量"}}

	reservation, err := reserve(s, projectID, messages, 4096)
	if err != nil || reservation == nil {
		t.Fatalf("reservation: %v %+v", err, reservation)
	}
	measured := 4800
	cost := 0.01
	if err := s.SettleAIBudget(context.Background(), reservation.ID, &measured, &cost, false); err != nil {
		t.Fatalf("settle: %v", err)
	}
	if got := aiRowCount(t, s, "ai_budget_reservations",
		"id = $1::uuid AND status = 'settled'", reservation.ID); got != 1 {
		t.Fatalf("expected a settled reservation, got %d", got)
	}
	if got := aiRowCount(t, s, "ai_budget_reservations",
		"project_id = $1::uuid AND status = 'reserved'", projectID); got != 0 {
		t.Fatalf("expected no open reservation, got %d", got)
	}
	// 4800 settled + 4100 requested exceeds 5000, so the next call fails.
	if _, err := reserve(s, projectID, messages, 4096); err == nil {
		t.Fatal("settled usage must keep counting against the ceiling")
	}
}

// TestSettleAIBudgetReleasesUnmeasuredFailure proves a failed call that
// measured nothing releases its reservation instead of charging the ceiling.
func TestSettleAIBudgetReleasesUnmeasuredFailure(t *testing.T) {
	s := aiTestDatabase(t)
	projectID, _, _, _ := aiFixture(t, s)
	setProjectBudget(t, s, projectID, `{"monthly_token_budget": 5000}`)

	reservation, err := reserve(s, projectID, []ai.Message{{Role: "user", Content: "失败无测量"}}, 4096)
	if err != nil || reservation == nil {
		t.Fatalf("reservation: %v %+v", err, reservation)
	}
	if err := s.SettleAIBudget(context.Background(), reservation.ID, nil, nil, true); err != nil {
		t.Fatalf("settle failed call: %v", err)
	}
	if got := aiRowCount(t, s, "ai_budget_reservations",
		"id = $1::uuid AND status = 'released'", reservation.ID); got != 1 {
		t.Fatalf("expected the failed call to release its reservation, got %d", got)
	}
}
