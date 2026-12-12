package emailoutbox

import (
	"bytes"
	"context"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
	"time"
)

// Exercise the shipped API entrypoint, not just the queue processor. The child
// gets an empty PATH and uses only its Go executable, PostgreSQL and SMTP.
func TestServerEmailLifecyclePG(t *testing.T) {
	db := newOutboxDB(t)
	smtp := localSMTP(t, smtpOptions{})
	due := time.Now().UTC().Add(-time.Minute)
	id := db.seed(t, "lifecycle@example.test", "生命周期邮件", "pending", 0, &due)
	executable := filepath.Join(t.TempDir(), "rdtools-server")
	build := exec.Command("go", "build", "-o", executable, "../../cmd/server")
	if output, err := build.CombinedOutput(); err != nil {
		t.Fatalf("build server: %v\n%s", err, output)
	}
	address, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	listen := address.Addr().String()
	address.Close()
	database, err := url.Parse(os.Getenv("RDTOOLS_TEST_DATABASE_URL"))
	if err != nil {
		t.Fatal(err)
	}
	query := database.Query()
	query.Set("search_path", db.pool.Config().ConnConfig.RuntimeParams["search_path"])
	database.RawQuery = query.Encode()
	// The budget only bounds a failing run: the server runs every migration
	// before it listens, on a cold runner beside the other packages' tests.
	ctx, cancel := context.WithTimeout(context.Background(), 90*time.Second)
	defer cancel()
	command := exec.CommandContext(ctx, executable)
	// Preserve only non-RDTOOLS host variables, then pin every relevant input.
	for _, entry := range os.Environ() {
		if !strings.HasPrefix(entry, "RDTOOLS_") && !strings.HasPrefix(entry, "PATH=") {
			command.Env = append(command.Env, entry)
		}
	}
	command.Env = append(command.Env, "PATH=", "RDTOOLS_DATABASE__URL="+database.String(), "RDTOOLS_AUTH__JWT_SECRET=lifecycle-test-secret", "RDTOOLS_APP__ENVIRONMENT=test", "RDTOOLS_LISTEN_ADDR="+listen, "RDTOOLS_EMAIL__SMTP_HOST="+smtp.cfg.SMTPHost, "RDTOOLS_EMAIL__SMTP_PORT="+strconv.Itoa(smtp.cfg.SMTPPort), "RDTOOLS_EMAIL__SMTP_TLS=false", "RDTOOLS_EMAIL__SMTP_FROM="+smtp.cfg.SMTPFrom)
	var output bytes.Buffer
	command.Stdout = &output
	command.Stderr = &output
	if err := command.Start(); err != nil {
		t.Fatal(err)
	}
	stopped := false
	defer func() {
		if !stopped {
			_ = command.Process.Kill()
			_ = command.Wait()
		}
		if t.Failed() {
			t.Log(output.String())
		}
	}()
	select {
	case message := <-smtp.messages:
		if !strings.Contains(message, "lifecycle@example.test") {
			t.Fatalf("unexpected SMTP message: %s", message)
		}
	case <-ctx.Done():
		t.Fatal("API lifecycle did not deliver pending email")
	}
	deadline := time.Now().Add(15 * time.Second)
	for {
		state := db.state(t, id)
		if state.status == "sent" && state.attempts == 1 {
			break
		}
		if time.Now().After(deadline) {
			t.Fatalf("delivery not committed: %+v", state)
		}
		time.Sleep(10 * time.Millisecond)
	}
	client := http.Client{Timeout: 5 * time.Second}
	response, err := client.Get("http://" + listen + "/health/readiness")
	if err != nil {
		t.Fatal(err)
	}
	response.Body.Close()
	if response.StatusCode != 200 {
		t.Fatalf("readiness: %d", response.StatusCode)
	}
	if err := command.Process.Signal(os.Interrupt); err != nil {
		t.Fatal(err)
	}
	err = command.Wait()
	stopped = true
	if err != nil {
		t.Fatalf("graceful shutdown: %v", err)
	}
}
