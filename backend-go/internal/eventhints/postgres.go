package eventhints

import (
	"context"
	"log"
	"sync"
	"time"

	"github.com/jackc/pgx/v5"
)

// ProjectEventsChannel carries the id of the project of every committed event.
const ProjectEventsChannel = "rdtools_project_events"

// PostgresBus wakes project event streams from the notifications PostgreSQL
// delivers when the transaction of an event commits. A rolled back transaction
// notifies nobody. A notification lost while the listener reconnects is covered
// by the polling fallback of the stream.
type PostgresBus struct {
	databaseURL string
	cancel      context.CancelFunc
	done        chan struct{}

	mu       sync.Mutex
	watchers map[string]map[chan struct{}]struct{}
}

// ListenPostgres starts listening on databaseURL and returns the bus. The first
// connection is bounded by connectTimeout; when it fails, the error is returned
// and the caller can fall back to polling. A connection lost later is reopened.
func ListenPostgres(ctx context.Context, databaseURL string) (*PostgresBus, error) {
	ctx, cancel := context.WithCancel(ctx)
	bus := &PostgresBus{databaseURL: databaseURL, cancel: cancel, done: make(chan struct{}), watchers: map[string]map[chan struct{}]struct{}{}}
	first := make(chan error, 1)
	go bus.run(ctx, first)
	if err := <-first; err != nil {
		cancel()
		<-bus.done
		return nil, err
	}
	return bus, nil
}

// connectTimeout bounds connecting and starting to listen, so an unreachable
// database never delays the startup of the API.
const connectTimeout = 5 * time.Second

// Close stops listening. Its subscribers receive nothing afterwards.
func (b *PostgresBus) Close() {
	b.cancel()
	<-b.done
}

// Subscribe returns a channel that receives one wake-up per committed event of
// the project until the returned function is called.
func (b *PostgresBus) Subscribe(projectID string) (<-chan struct{}, func()) {
	wakeups := make(chan struct{}, 1)
	b.mu.Lock()
	if b.watchers[projectID] == nil {
		b.watchers[projectID] = map[chan struct{}]struct{}{}
	}
	b.watchers[projectID][wakeups] = struct{}{}
	b.mu.Unlock()
	return wakeups, func() {
		b.mu.Lock()
		delete(b.watchers[projectID], wakeups)
		if len(b.watchers[projectID]) == 0 {
			delete(b.watchers, projectID)
		}
		b.mu.Unlock()
	}
}

// run keeps a listener until ctx ends. The outcome of the first connection is
// sent to first exactly once.
func (b *PostgresBus) run(ctx context.Context, first chan<- error) {
	defer close(b.done)
	delay := time.Second
	reported := false
	report := func(err error) {
		if !reported {
			reported = true
			first <- err
		}
	}
	for {
		err := b.listen(ctx, func() { report(nil) })
		report(err)
		if ctx.Err() != nil {
			return
		}
		log.Printf("project event notifications lost (%v); retrying in %s", err, delay)
		select {
		case <-ctx.Done():
			return
		case <-time.After(delay):
		}
		delay = min(2*delay, 10*time.Second)
	}
}

// listen holds a dedicated connection on the channel until it fails, and calls
// ready once the connection listens.
func (b *PostgresBus) listen(ctx context.Context, ready func()) error {
	connectCtx, cancelConnect := context.WithTimeout(ctx, connectTimeout)
	conn, err := pgx.Connect(connectCtx, b.databaseURL)
	if err != nil {
		cancelConnect()
		return err
	}
	closeCtx, cancelClose := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancelClose()
	defer conn.Close(closeCtx)
	_, listenErr := conn.Exec(connectCtx, "LISTEN "+ProjectEventsChannel)
	cancelConnect()
	if listenErr != nil {
		return listenErr
	}
	ready()
	for {
		notification, err := conn.WaitForNotification(ctx)
		if err != nil {
			return err
		}
		b.wake(notification.Payload)
	}
}

func (b *PostgresBus) wake(projectID string) {
	b.mu.Lock()
	defer b.mu.Unlock()
	for wakeups := range b.watchers[projectID] {
		select {
		case wakeups <- struct{}{}:
		default:
		}
	}
}
