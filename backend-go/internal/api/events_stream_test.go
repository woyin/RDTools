package api

import (
	"bufio"
	"context"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// fakeEventSource counts the event queries of one stream and hands out its wake-up channels.
type fakeEventSource struct {
	mu            sync.Mutex
	polls         int
	pending       []store.ProjectEvent
	hints         chan struct{}
	notifications chan struct{}
}

func (f *fakeEventSource) ProjectEvents(context.Context, string, *string, int, bool) ([]store.ProjectEvent, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.polls++
	events := f.pending
	f.pending = nil
	return events, nil
}

func (f *fakeEventSource) SubscribeProjectHints(context.Context, string) (<-chan struct{}, func()) {
	return f.hints, func() {}
}

func (f *fakeEventSource) SubscribeProjectNotifications(string) (<-chan struct{}, func()) {
	return f.notifications, func() {}
}

func (f *fakeEventSource) pollCount() int {
	f.mu.Lock()
	defer f.mu.Unlock()
	return f.polls
}

// commit queues one event for the next query.
func (f *fakeEventSource) commit(sequence int64) {
	event := store.ProjectEvent{Sequence: &sequence}
	event.EntityType = "work_item"
	f.mu.Lock()
	f.pending = append(f.pending, event)
	f.mu.Unlock()
}

// shortenEventStreamTimings makes the stream timings observable in a unit test.
func shortenEventStreamTimings(t *testing.T) {
	t.Helper()
	poll, fallback, delay := eventPollInterval, eventFallbackInterval, eventWakeDelay
	eventPollInterval, eventFallbackInterval, eventWakeDelay = 40*time.Millisecond, time.Hour, 10*time.Millisecond
	t.Cleanup(func() { eventPollInterval, eventFallbackInterval, eventWakeDelay = poll, fallback, delay })
}

// openEventStream streams from source and returns a reader of its events.
func openEventStream(t *testing.T, source eventSource) (*bufio.Reader, func()) {
	t.Helper()
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		streamProjectEventsFrom(w, r, "project", source)
	}))
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	request, err := http.NewRequestWithContext(ctx, "GET", server.URL+"/stream?after=0", nil)
	if err != nil {
		t.Fatal(err)
	}
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	if response.StatusCode != 200 || !strings.HasPrefix(response.Header.Get("Content-Type"), "text/event-stream") {
		t.Fatalf("stream headers: %d %v", response.StatusCode, response.Header)
	}
	return bufio.NewReader(response.Body), func() {
		cancel()
		response.Body.Close()
		server.Close()
	}
}

// nextEventID reads the stream until the id of the next event.
func nextEventID(t *testing.T, reader *bufio.Reader) string {
	t.Helper()
	for {
		line, err := reader.ReadString('\n')
		if err != nil {
			t.Fatal(err)
		}
		if strings.HasPrefix(line, "id: ") {
			return strings.TrimSpace(strings.TrimPrefix(line, "id: "))
		}
	}
}

// waitForPolls waits until the stream has run at least want event queries.
func waitForPolls(t *testing.T, source *fakeEventSource, want int) {
	t.Helper()
	deadline := time.Now().Add(3 * time.Second)
	for source.pollCount() < want {
		if time.Now().After(deadline) {
			t.Fatalf("%d event queries, want at least %d", source.pollCount(), want)
		}
		time.Sleep(5 * time.Millisecond)
	}
}

func TestProjectEventStreamPollsWithoutWakeSource(t *testing.T) {
	shortenEventStreamTimings(t)
	source := &fakeEventSource{}
	_, closeStream := openEventStream(t, source)
	defer closeStream()
	waitForPolls(t, source, 4)
}

func TestProjectEventStreamWakesOnCommit(t *testing.T) {
	for _, tc := range []struct {
		name                    string
		viaNotifications, hints bool
	}{
		{"postgres notification", true, false},
		{"redis hint", false, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			shortenEventStreamTimings(t)
			source := &fakeEventSource{}
			wakeups := make(chan struct{}, 1)
			if tc.viaNotifications {
				source.notifications = wakeups
			} else {
				source.hints = wakeups
			}
			reader, closeStream := openEventStream(t, source)
			defer closeStream()
			// While nothing is committed only the first query runs; the
			// fallback is an hour away.
			time.Sleep(150 * time.Millisecond)
			if source.pollCount() != 1 {
				t.Fatalf("%d event queries while idle, want 1", source.pollCount())
			}
			// A committed event is delivered without waiting for the fallback.
			source.commit(7)
			wakeups <- struct{}{}
			if id := nextEventID(t, reader); id != "7" {
				t.Fatalf("event id %q, want 7", id)
			}
			// Losing the wake-up source restores polling at the poll interval,
			// not a query loop without waiting.
			before := source.pollCount()
			close(wakeups)
			waitForPolls(t, source, before+3)
			if polled := source.pollCount() - before; polled > 8 {
				t.Fatalf("%d queries right after the wake-up source closed; polling must resume at its interval", polled)
			}
		})
	}
}
