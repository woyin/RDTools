package config

import (
	"os"
	"strings"
	"testing"
)

// TestIntegrationPrerequisitesAreDeclared keeps `go test ./...` from reporting success when every
// PostgreSQL and Redis test would skip itself. Without the two URLs those tests skip and the run
// still exits 0; locally 179 of 622 test results were skipped that way. CI sets both URLs, and
// `go test -short ./...` is the static-only run.
func TestIntegrationPrerequisitesAreDeclared(t *testing.T) {
	if testing.Short() {
		t.Log("static-only run: the PostgreSQL and Redis tests are allowed to skip")
		return
	}
	var missing []string
	for _, name := range []string{"RDTOOLS_TEST_DATABASE_URL", "RDTOOLS_TEST_REDIS_URL"} {
		if os.Getenv(name) == "" {
			missing = append(missing, name)
		}
	}
	if len(missing) == 0 {
		return
	}
	t.Fatalf("%s not set: every test that needs them skips itself, so this run would pass without them. Set both URLs, or use `go test -short ./...` for a static-only run.", strings.Join(missing, ", "))
}
