package store

import (
	"context"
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
