package eventhints

import (
	"context"
	"os"
	"testing"
	"time"
)

func TestValidHint(t *testing.T) {
	for _, tc := range []struct {
		raw, kind, id string
		valid         bool
	}{{`{"project_id":"p"}`, "project", "p", true}, {`{"project_id":"other"}`, "project", "p", false}, {`{"run_id":"r","seq":3}`, "run", "r", true}, {`{"run_id":"r","seq":3.0}`, "run", "r", false}, {`{"run_id":"r","seq":true}`, "run", "r", false}, {`{"run_id":"r"}`, "run", "r", false}, {`bad`, "project", "p", false}} {
		if valid := ValidHint(tc.raw, tc.kind, tc.id); valid != tc.valid {
			t.Fatalf("%s valid=%v want=%v", tc.raw, valid, tc.valid)
		}
	}
}
func TestRedisHints(t *testing.T) {
	url := os.Getenv("RDTOOLS_TEST_REDIS_URL")
	if url == "" {
		t.Skip("RDTOOLS_TEST_REDIS_URL required")
	}
	client, err := New(url)
	if err != nil {
		t.Fatal(err)
	}
	defer client.Close()
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	for _, kind := range []string{"project", "run"} {
		hints, closeHints, err := client.Subscribe(ctx, kind, "test-native")
		if err != nil {
			t.Fatal(err)
		}
		sent := false
		if kind == "project" {
			sent = client.NotifyProject(ctx, "test-native")
		} else {
			sent = client.NotifyRun(ctx, "test-native", 42)
		}
		if !sent {
			closeHints()
			t.Fatal("publish failed")
		}
		select {
		case _, open := <-hints:
			if !open {
				t.Fatal("subscription closed")
			}
		case <-ctx.Done():
			closeHints()
			t.Fatal("hint not delivered")
		}
		closeHints()
	}
}
func TestUnavailableRedisHints(t *testing.T) {
	client, err := New("redis://127.0.0.1:1/0")
	if err != nil {
		t.Fatal(err)
	}
	defer client.Close()
	ctx, cancel := context.WithTimeout(context.Background(), 250*time.Millisecond)
	defer cancel()
	if client.NotifyProject(ctx, "p") {
		t.Fatal("disconnected publish claimed success")
	}
	hints, closeHints, err := client.Subscribe(ctx, "project", "p")
	defer closeHints()
	if err == nil || hints != nil {
		t.Fatal("disconnected subscription claimed success")
	}
}
