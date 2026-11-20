package main

import (
	"context"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"log"
	"time"
)

// runIntegrationDeliveries drains durable inbound receipts independently of
// the daily-intent scheduler. The store owns dispatch, fencing and retries.
func runIntegrationDeliveries(ctx context.Context, db *store.Store, worker string) {
	nextPurge := time.Time{}
	for ctx.Err() == nil {
		if !time.Now().Before(nextPurge) {
			if _, err := db.PurgeExpiredIntegrationPayloads(ctx); err != nil && ctx.Err() == nil {
				log.Printf("integration retention: %T", err)
			}
			nextPurge = time.Now().Add(time.Minute)
		}
		processed, err := db.ProcessOneIntegrationDelivery(ctx, worker)
		if ctx.Err() != nil {
			return
		}
		if err != nil {
			log.Printf("integration delivery: %T", err)
		}
		if processed && err == nil {
			continue
		}
		timer := time.NewTimer(time.Second)
		select {
		case <-ctx.Done():
			timer.Stop()
			return
		case <-timer.C:
		}
	}
}
