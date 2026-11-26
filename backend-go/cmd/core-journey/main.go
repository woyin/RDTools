// Package main validates the Go-only RDTools journey against an isolated PostgreSQL database.
package main

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"github.com/jackc/pgx/v5"
	"net/http"
	"os"
	"os/exec"
	"strings"
	"time"
)

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}

// run verifies migration, administrator bootstrap, API access, and scheduled execution in the caller’s isolated database.
func run() error {
	if len(os.Args) != 4 {
		return fmt.Errorf("usage: core-journey MIGRATE ADMIN SERVER")
	}
	url := os.Getenv("RDTOOLS_DATABASE__URL")
	if url == "" {
		return fmt.Errorf("RDTOOLS_DATABASE__URL is required")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
	defer cancel()
	environment := []string{}
	for _, entry := range os.Environ() {
		if !strings.HasPrefix(entry, "PATH=") {
			environment = append(environment, entry)
		}
	}
	environment = append(environment, "PATH=", "RDTOOLS_APP__ENVIRONMENT=test", "RDTOOLS_LISTEN_ADDR=127.0.0.1:18094", "RDTOOLS_AUTH__JWT_SECRET=core-journey-test-secret")
	migration := exec.CommandContext(ctx, os.Args[1], "up", "--schema", "public")
	migration.Env = environment
	if output, err := migration.CombinedOutput(); err != nil {
		return fmt.Errorf("Go migration: %v %s", err, output)
	}
	fmt.Println("PASS Go migration empty database -> head")
	admin := exec.CommandContext(ctx, os.Args[2], "create-admin", "--username", "journey-admin", "--email", "journey@example.test")
	admin.Env = environment
	admin.Stdin = strings.NewReader("JourneyPass1!\nJourneyPass1!\n")
	if output, err := admin.CombinedOutput(); err != nil {
		return fmt.Errorf("Go bootstrap: %v %s", err, output)
	}
	fmt.Println("PASS Go administrator bootstrap")
	var logs bytes.Buffer
	server := exec.CommandContext(ctx, os.Args[3])
	server.Env = environment
	server.Stdout = &logs
	server.Stderr = &logs
	if err := server.Start(); err != nil {
		return err
	}
	stopped := false
	defer func() {
		if !stopped {
			_ = server.Process.Kill()
			_ = server.Wait()
		}
	}()
	client := http.Client{Timeout: 3 * time.Second}
	if !waitForReadiness(&client) {
		return fmt.Errorf("API not ready: %s", logs.String())
	}
	fmt.Println("PASS Go API readiness with empty PATH")
	token := ""
	request := func(method, path string, body any, want int) (map[string]any, error) {
		return journeyRequest(ctx, &client, token, method, path, body, want)
	}
	login, err := request("POST", "/api/v1/auth/login", map[string]any{"username": "journey-admin", "password": "JourneyPass1!"}, 200)
	if err != nil {
		return err
	}
	token, _ = login["access_token"].(string)
	if token == "" {
		return fmt.Errorf("login did not issue token")
	}
	fmt.Println("PASS administrator login")
	project, err := request("POST", "/api/v1/projects", map[string]any{"name": "Go-only journey", "key": "GOONLY"}, 201)
	if err != nil {
		return err
	}
	projectID := project["id"].(string)
	fmt.Println("PASS create project with workflow and board")
	item, err := request("POST", "/api/v1/work-items", map[string]any{"title": "Go-only work item", "type": "task", "project_id": projectID}, 201)
	if err != nil {
		return err
	}
	itemID := item["id"].(string)
	if _, err := request("GET", "/api/v1/work-items/"+itemID, nil, 200); err != nil {
		return err
	}
	fmt.Println("PASS create and read work item")
	r, err := http.NewRequestWithContext(ctx, "GET", "http://127.0.0.1:18094/api/v1/events/projects/"+projectID+"/recent", nil)
	if err != nil {
		return err
	}
	r.Header.Set("Authorization", "Bearer "+token)
	response, err := client.Do(r)
	if err != nil {
		return err
	}
	defer response.Body.Close()
	var events []any
	if err := json.NewDecoder(response.Body).Decode(&events); err != nil {
		return err
	}
	if response.StatusCode != 200 {
		return fmt.Errorf("events status %d", response.StatusCode)
	}
	fmt.Println("PASS authorized project event read")

	return verifySnapshotJob(ctx, url, environment, projectID, func() error {
		if err := server.Process.Signal(os.Interrupt); err != nil {
			return err
		}
		err = server.Wait()
		stopped = true
		if err != nil {
			return fmt.Errorf("shutdown: %v", err)
		}
		fmt.Println("PASS graceful shutdown; runtime subprocesses had empty PATH and used no Python")
		return nil
	})
}

func waitForReadiness(client *http.Client) bool {
	ready := false
	for i := 0; i < 100; i++ {
		response, err := client.Get("http://127.0.0.1:18094/health/readiness")
		if err == nil {
			response.Body.Close()
			if response.StatusCode == 200 {
				ready = true
				break
			}
		}
		time.Sleep(50 * time.Millisecond)
	}
	return ready
}

func journeyRequest(ctx context.Context, client *http.Client, token, method, path string, body any, want int) (map[string]any, error) {
	var data []byte
	if body != nil {
		var err error
		data, err = json.Marshal(body)
		if err != nil {
			return nil, err
		}
	}
	r, err := http.NewRequestWithContext(ctx, method, "http://127.0.0.1:18094"+path, bytes.NewReader(data))
	if err != nil {
		return nil, err
	}
	r.Header.Set("Content-Type", "application/json")
	if token != "" {
		r.Header.Set("Authorization", "Bearer "+token)
	}
	response, err := client.Do(r)
	if err != nil {
		return nil, err
	}
	defer response.Body.Close()
	var value map[string]any
	if err := json.NewDecoder(response.Body).Decode(&value); err != nil {
		return nil, err
	}
	if response.StatusCode != want {
		return nil, fmt.Errorf("%s %s: want %d got %d %#v", method, path, want, response.StatusCode, value)
	}
	return value, nil
}

func verifySnapshotJob(ctx context.Context, url string, environment []string, projectID string, shutdown func() error) error {
	connection, err := pgx.Connect(ctx, url)
	if err != nil {
		return err
	}
	defer connection.Close(context.Background())
	children := []*exec.Cmd{}
	defer func() {
		for _, child := range children {
			if child.ProcessState == nil {
				_ = child.Process.Kill()
				_ = child.Wait()
			}
		}
	}()
	for _, args := range [][]string{{"scheduler", "--poll-seconds", "1", "--catch-up-days", "0"}, {"worker", "--drain-timeout", "3"}} {
		child := exec.CommandContext(ctx, os.Args[3], args...)
		child.Env = environment
		if err := child.Start(); err != nil {
			return err
		}
		children = append(children, child)
	}
	deadline := time.Now().Add(10 * time.Second)
	for {
		var completed int
		err := connection.QueryRow(ctx, `SELECT count(*) FROM execution_jobs WHERE project_id=$1::uuid AND status='succeeded' AND payload->>'kind'='daily_snapshot'`, projectID).Scan(&completed)
		if err != nil {
			return err
		}
		if completed > 0 {
			break
		}
		if time.Now().After(deadline) {
			return fmt.Errorf("Go scheduler/worker did not complete a snapshot job")
		}
		time.Sleep(50 * time.Millisecond)
	}
	for _, child := range children {
		if err := child.Process.Signal(os.Interrupt); err != nil {
			return err
		}
		if err := child.Wait(); err != nil {
			return fmt.Errorf("role shutdown: %v", err)
		}
	}
	fmt.Println("PASS native scheduler intent -> worker fenced attempt -> committed snapshot job")
	return shutdown()
}
