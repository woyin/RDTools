package store

import (
	"context"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/eventhints"
	"log"
)

// ConfigureEventHints is called once before serving requests or worker jobs.
func (s *Store) ConfigureEventHints(url string) error {
	if url == "" {
		return nil
	}
	client, err := eventhints.New(url)
	if err != nil {
		return err
	}
	s.eventHints = client
	return nil
}

// NotifyProjectEvent and NotifyRunEvent are post-commit hints only. A false
// result never invalidates the committed database event.
func (s *Store) NotifyProjectEvent(ctx context.Context, id string) bool {
	return s.eventHints != nil && s.eventHints.NotifyProject(ctx, id)
}

// NotifyRunEvent signals subscribers that more persisted run events may be available.
func (s *Store) NotifyRunEvent(ctx context.Context, id string, sequence int64) bool {
	return s.eventHints != nil && s.eventHints.NotifyRun(ctx, id, sequence)
}

// SubscribeProjectHints subscribes to wake-up hints for persisted project events.
func (s *Store) SubscribeProjectHints(ctx context.Context, id string) (<-chan struct{}, func()) {
	if s.eventHints == nil {
		return nil, func() {}
	}
	hints, close, err := s.eventHints.Subscribe(ctx, "project", id)
	if err != nil {
		log.Print("Redis project hint subscription unavailable; using database polling")
		return nil, func() {}
	}
	return hints, close
}

// ConfigureEventBus routes the commit notifications of project events to the streams.
func (s *Store) ConfigureEventBus(bus *eventhints.PostgresBus) {
	s.eventBus = bus
}

// SubscribeProjectNotifications subscribes to the commit notifications of a
// project's events. It returns no channel when no listener is configured.
func (s *Store) SubscribeProjectNotifications(id string) (<-chan struct{}, func()) {
	if s.eventBus == nil {
		return nil, func() {}
	}
	return s.eventBus.Subscribe(id)
}

// notifyProjectEvent asks PostgreSQL to wake the project event streams once the
// current transaction commits. A rolled back transaction notifies nobody.
func notifyProjectEvent(ctx context.Context, tx pgx.Tx, projectID *string) error {
	if projectID == nil {
		return nil
	}
	_, err := tx.Exec(ctx, `SELECT pg_notify($1, $2::text)`, eventhints.ProjectEventsChannel, *projectID)
	return err
}

// SubscribeRunHints subscribes to wake-up hints for persisted run events.
func (s *Store) SubscribeRunHints(ctx context.Context, id string) (<-chan struct{}, func()) {
	if s.eventHints == nil {
		return nil, func() {}
	}
	hints, close, err := s.eventHints.Subscribe(ctx, "run", id)
	if err != nil {
		log.Print("Redis run hint subscription unavailable; using database polling")
		return nil, func() {}
	}
	return hints, close
}
