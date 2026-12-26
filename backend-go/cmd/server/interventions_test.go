package main

import (
	"context"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"testing"
	"time"
)

type scanProbe struct {
	calls  int
	cancel context.CancelFunc
}

func (p *scanProbe) RunScheduledRiskInterventions(context.Context, time.Time) (store.RiskInterventionScheduleResult, error) {
	p.calls++
	if p.calls == 2 {
		p.cancel()
	}
	return store.RiskInterventionScheduleResult{}, nil
}
func TestInterventionSchedulerStops(t *testing.T) {
	ctx, cancel := context.WithTimeout(context.Background(), time.Second)
	defer cancel()
	p := &scanProbe{cancel: cancel}
	runInterventionScheduler(ctx, p, time.Millisecond)
	if p.calls != 2 {
		t.Fatalf("scans=%d", p.calls)
	}
}
