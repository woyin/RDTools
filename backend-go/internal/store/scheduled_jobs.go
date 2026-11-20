package store

import (
	"context"
	"github.com/woyin/RDTools/backend-go/internal/scheduler"
	"time"
)

// ScheduleOnce persists the default bounded window (three prior UTC days,
// today, current 15-minute sweep, and due weekly AI automation intents).
func (s *Store) ScheduleOnce(ctx context.Context, now time.Time) (int, error) {
	return scheduler.Tick(ctx, s.pool, now, scheduler.DefaultCatchUpDays)
}

// RunScheduler is the role integration point. The caller owns cancellation,
// configuration and error reporting. This loop never starts an empty worker.
func (s *Store) RunScheduler(ctx context.Context, poll time.Duration, onError func(error)) error {
	return scheduler.Loop(ctx, s.pool, poll, scheduler.DefaultCatchUpDays, onError)
}
