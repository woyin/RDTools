package main

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"syscall"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/migrate"
)

func TestBootstrap(t *testing.T) {
	databaseURL := os.Getenv("RDTOOLS_TEST_DATABASE_URL")
	if databaseURL == "" {
		t.Skip("RDTOOLS_TEST_DATABASE_URL is required for PostgreSQL integration")
	}
	fixture, err := os.ReadFile("../../../frontend/e2e/fixtures/auth.ts")
	if err != nil {
		t.Fatal(err)
	}
	match := regexp.MustCompile(`return \{ username: '([^']+)', password: '([^']+)' \};`).FindSubmatch(fixture)
	if len(match) != 3 {
		t.Fatal("cannot read seededAdmin credentials from the Playwright fixture")
	}
	admin := credentials{Username: string(match[1]), Password: string(match[2])}
	binary := filepath.Join(t.TempDir(), "e2e-bootstrap")
	if output, err := exec.Command("go", "build", "-o", binary, ".").CombinedOutput(); err != nil {
		t.Fatalf("build launcher: %v\n%s", err, output)
	}
	if got := len(migrate.Supported()); got != 98 {
		t.Fatalf("supported migrations = %d, want 98", got)
	}
	graph, err := migrate.History()
	if err != nil {
		t.Fatal(err)
	}
	if heads := graph.Heads(); len(heads) != 1 || strings.Join(heads, ",") != "20261226_0051" {
		t.Fatalf("migration heads = %v, want unique head 20261226_0051", heads)
	}

	// Reuse the state directory to exercise the retry path with a fresh schema.
	dir := t.TempDir()
	var previousSchema string
	for _, signal := range []os.Signal{os.Interrupt, syscall.SIGTERM} {
		t.Run(signal.String(), func(t *testing.T) {
			t.Setenv("RDTOOLS_APP__ENVIRONMENT", "test")
			t.Setenv("E2E_DATABASE_URL", databaseURL)
			t.Setenv("RDTOOLS_DATABASE__URL", "")
			if signal == syscall.SIGTERM {
				t.Setenv("E2E_DATABASE_URL", "")
				t.Setenv("RDTOOLS_DATABASE__URL", databaseURL)
			}
			log, err := os.Create(filepath.Join(t.TempDir(), "launcher.log"))
			if err != nil {
				t.Fatal(err)
			}
			defer log.Close()
			process := exec.Command(binary, "--state-dir", dir, "--port", "0")
			process.Stdout, process.Stderr = log, log
			if err := process.Start(); err != nil {
				t.Fatal(err)
			}
			done := make(chan error, 1)
			go func() { done <- process.Wait(); close(done) }()
			t.Cleanup(func() {
				_ = process.Process.Kill()
				<-done
				if t.Failed() {
					output, _ := os.ReadFile(log.Name())
					t.Logf("launcher output:\n%s", output)
				}
			})

			client := &http.Client{Timeout: 2 * time.Second}
			deadline := time.Now().Add(120 * time.Second)
			var facts state
			for {
				select {
				case err := <-done:
					t.Fatalf("launcher exited before readiness: %v", err)
				default:
				}
				data, _ := os.ReadFile(filepath.Join(dir, "e2e-state.json"))
				if json.Unmarshal(data, &facts) == nil && facts.PID == process.Process.Pid {
					response, err := client.Get(facts.BaseURL + "/health/readiness")
					if err == nil {
						response.Body.Close()
						if response.StatusCode == http.StatusOK {
							break
						}
					}
				}
				if time.Now().After(deadline) {
					t.Fatal("readiness timed out")
				}
				time.Sleep(50 * time.Millisecond)
			}
			if facts.Schema == previousSchema || !regexp.MustCompile(`^e2e_[a-f0-9]{32}$`).MatchString(facts.Schema) || facts.Admin != admin {
				t.Fatal("state must contain a fresh isolated schema and the Playwright fixture identity")
			}
			previousSchema = facts.Schema

			var login struct {
				Token string `json:"access_token"`
			}
			requestJSON(t, client, facts.BaseURL, http.MethodPost, "/api/v1/auth/login", "", admin, &login)
			if login.Token == "" {
				t.Fatal("login returned an empty token")
			}
			var projects []struct{ ID, Name, Key string }
			requestJSON(t, client, facts.BaseURL, http.MethodGet, "/api/v1/projects", login.Token, nil, &projects)
			if len(projects) != 1 || projects[0].Name != "E2E Project" || projects[0].Key != "E2E" || projects[0].ID == "" {
				t.Fatalf("unexpected projects: %+v", projects)
			}
			projectQuery := "?project_id=" + projects[0].ID
			var items []struct{ Title, Status string }
			requestJSON(t, client, facts.BaseURL, http.MethodGet, "/api/v1/work-items"+projectQuery, login.Token, nil, &items)
			statuses := map[string]string{}
			for _, item := range items {
				statuses[item.Title] = item.Status
			}
			if len(items) != 2 || statuses["E2E 主链事项"] != "needs_triage" || statuses["E2E 次要事项"] != "in_progress" {
				t.Fatalf("unexpected work items: %+v", items)
			}
			var sprints []struct{ Name, Status string }
			requestJSON(t, client, facts.BaseURL, http.MethodGet, "/api/v1/sprints/"+projectQuery, login.Token, nil, &sprints)
			if len(sprints) != 1 || sprints[0].Name != sprintName || sprints[0].Status != "planning" {
				t.Fatalf("unexpected sprints: %+v", sprints)
			}

			ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
			defer cancel()
			pgConfig, err := pgx.ParseConfig(databaseURL)
			if err != nil {
				t.Fatal(err)
			}
			delete(pgConfig.RuntimeParams, "options")
			pgConfig.RuntimeParams["search_path"] = "pg_catalog"
			conn, err := pgx.ConnectConfig(ctx, pgConfig)
			if err != nil {
				t.Fatal(err)
			}
			defer conn.Close(context.Background())
			var statusCount, boardCount int
			schema := pgx.Identifier{facts.Schema}.Sanitize()
			if err := conn.QueryRow(ctx, fmt.Sprintf(`SELECT (SELECT count(*) FROM %[1]s.workflow_statuses WHERE project_id=$1), (SELECT count(*) FROM %[1]s.kanban_boards WHERE project_id=$1)`, schema), projects[0].ID).Scan(&statusCount, &boardCount); err != nil {
				t.Fatal(err)
			}
			if statusCount != 7 || boardCount != 1 {
				t.Fatalf("expected 7 default statuses and 1 default board, got %d and %d", statusCount, boardCount)
			}

			if err := process.Process.Signal(signal); err != nil {
				t.Fatal(err)
			}
			select {
			case err := <-done:
				if err != nil {
					t.Fatalf("graceful exit after %s: %v", signal, err)
				}
			case <-time.After(35 * time.Second):
				t.Fatalf("launcher did not stop after %s", signal)
			}
			cleanupCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
			defer cancel()
			var exists bool
			if err := conn.QueryRow(cleanupCtx, `SELECT EXISTS(SELECT 1 FROM pg_namespace WHERE nspname=$1)`, facts.Schema).Scan(&exists); err != nil || exists {
				t.Fatalf("schema still exists after shutdown: %v, error: %v", exists, err)
			}
		})
	}
}

func requestJSON(t *testing.T, client *http.Client, baseURL, method, path, token string, input, output any) {
	t.Helper()
	var body io.Reader
	if input != nil {
		data, err := json.Marshal(input)
		if err != nil {
			t.Fatal(err)
		}
		body = bytes.NewReader(data)
	}
	request, err := http.NewRequest(method, baseURL+path, body)
	if err != nil {
		t.Fatal(err)
	}
	if body != nil {
		request.Header.Set("Content-Type", "application/json")
	}
	if token != "" {
		request.Header.Set("Authorization", "Bearer "+token)
	}
	response, err := client.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		data, _ := io.ReadAll(response.Body)
		t.Fatalf("%s %s: HTTP %d: %s", method, path, response.StatusCode, data)
	}
	if err := json.NewDecoder(response.Body).Decode(output); err != nil {
		t.Fatalf("decode %s: %v", path, err)
	}
}
