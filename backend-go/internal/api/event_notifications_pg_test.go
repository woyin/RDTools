package api

import (
	"bufio"
	"context"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/eventhints"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

func TestProjectEventNotificationsPG(t *testing.T) {
	h := wikiHarness(t)
	// Comments reference their author, and the harness does not remove them.
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(context.Background(), `DELETE FROM comments WHERE author_id=$1::uuid`, h.UserID); err != nil {
			t.Error(err)
		}
	})
	mux, ok := h.Handler.(*http.ServeMux)
	if !ok {
		t.Fatalf("harness handler is %T", h.Handler)
	}
	h.Server.RegisterEventRoutes(mux)
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	bus, err := eventhints.ListenPostgres(ctx, os.Getenv("RDTOOLS_TEST_DATABASE_URL"))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(bus.Close)
	h.Server.store.ConfigureEventBus(bus)
	// A delivered event can then only come from its notification, not from polling.
	fallback := eventFallbackInterval
	eventFallbackInterval = time.Hour
	t.Cleanup(func() { eventFallbackInterval = fallback })

	server := httptest.NewServer(h.Handler)
	defer server.Close()
	request, err := http.NewRequestWithContext(ctx, "GET", server.URL+"/api/v1/events/projects/"+h.ProjectID+"/stream?after=0", nil)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set("Authorization", "Bearer "+h.Token)
	response, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != 200 {
		t.Fatalf("stream status %d", response.StatusCode)
	}
	reader := bufio.NewReader(response.Body)
	user, err := h.Server.store.UserByID(ctx, h.UserID)
	if err != nil {
		t.Fatal(err)
	}
	comment := func(text string) {
		t.Helper()
		if _, err := h.Server.store.CreateComment(ctx, user, "work_item", h.ItemID, text, nil, store.CommentEmailConfig{}); err != nil {
			t.Fatal(err)
		}
	}
	listeners := func() int {
		t.Helper()
		var n int
		if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM pg_stat_activity WHERE query = 'LISTEN `+eventhints.ProjectEventsChannel+`'`).Scan(&n); err != nil {
			t.Fatal(err)
		}
		return n
	}
	waitFor := func(want int) {
		t.Helper()
		deadline := time.Now().Add(15 * time.Second)
		for listeners() != want {
			if time.Now().After(deadline) {
				t.Fatalf("%d listeners, want %d", listeners(), want)
			}
			time.Sleep(50 * time.Millisecond)
		}
	}
	delivered := func() {
		t.Helper()
		for {
			line, err := reader.ReadString('\n')
			if err != nil {
				t.Fatal(err)
			}
			if strings.HasPrefix(line, "data: ") && strings.Contains(line, "comment.added") {
				return
			}
		}
	}
	if listeners() != 1 {
		t.Fatalf("listeners before the first event: %d, want 1", listeners())
	}
	comment("committed")
	delivered()

	// A lost listener connection is reopened, and later events still arrive.
	if _, err := h.Pool.Exec(ctx, `SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE query = 'LISTEN `+eventhints.ProjectEventsChannel+`' AND pid <> pg_backend_pid()`); err != nil {
		t.Fatal(err)
	}
	waitFor(0)
	waitFor(1)
	comment("after reconnect")
	delivered()
}
