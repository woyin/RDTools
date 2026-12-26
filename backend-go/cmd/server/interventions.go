package main

import (
	"context"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"log"
	"time"
)

type interventionScanner interface {
	RunScheduledRiskInterventions(context.Context, time.Time) (store.RiskInterventionScheduleResult, error)
}

// Each project applies its own opt-in and interval inside the store transaction.
func runInterventionScheduler(ctx context.Context, scanner interventionScanner, interval time.Duration) {
	ticker := time.NewTicker(interval)
	defer ticker.Stop()
	for ctx.Err() == nil {
		if _, err := scanner.RunScheduledRiskInterventions(ctx, time.Now().UTC()); err != nil && ctx.Err() == nil {
			log.Printf("risk intervention scan: %v", err)
		}
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}
	}
}
