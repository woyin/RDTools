package execution

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

func TestCodeAgentCLIProducesDiff(t *testing.T) {
	ctx := context.Background()
	source, workspace := t.TempDir(), t.TempDir()
	git := func(args ...string) {
		t.Helper()
		if _, err := codingGit(ctx, source, args...); err != nil {
			t.Fatal(err)
		}
	}
	git("init")
	if err := os.WriteFile(filepath.Join(source, "existing"), []byte("before\n"), 0600); err != nil {
		t.Fatal(err)
	}
	git("add", "existing")
	git("-c", "user.name=Test", "-c", "user.email=test@example.test", "commit", "-m", "baseline")
	result, err := executeCodingCLI(ctx, CodingRunTask{Workspace: workspace, Prompt: "after\n"}, store.CodingCLI{Command: "sh", Args: []string{"-c", "cat > existing && printf 'new\\n' > added && printf out && printf err >&2"}}, source)
	if err != nil {
		t.Fatal(err)
	}
	if result.Summary != "out\nerr" || !reflect.DeepEqual(result.ChangedFiles, []string{"added", "existing"}) || !strings.Contains(result.Diff, "+after") || !strings.Contains(result.Diff, "+new") || len(result.BaseRevision) != 40 {
		t.Fatalf("unexpected result: %+v", result)
	}
	if remotes, err := codingGit(ctx, workspace, "remote"); err != nil || strings.TrimSpace(remotes) != "" {
		t.Fatalf("origin must be removed from the coding workspace: %q err=%v", remotes, err)
	}
}

func TestCodeAgentCLIExecutableProducesDiff(t *testing.T) {
	ctx := context.Background()
	source, workspace := t.TempDir(), t.TempDir()
	git := func(args ...string) {
		t.Helper()
		if _, err := codingGit(ctx, source, args...); err != nil {
			t.Fatal(err)
		}
	}
	git("init")
	if err := os.WriteFile(filepath.Join(source, "existing"), []byte("before\n"), 0600); err != nil {
		t.Fatal(err)
	}
	git("add", "existing")
	git("-c", "user.name=Test", "-c", "user.email=test@example.test", "commit", "-m", "baseline")
	cliPath := filepath.Join(t.TempDir(), "coding-agent")
	script := "#!/bin/sh\nIFS= read -r line\n[ \"$line\" = \"please edit\" ] || exit 3\nprintf 'changed\\n' > existing\nprintf 'done'\n"
	if err := os.WriteFile(cliPath, []byte(script), 0700); err != nil {
		t.Fatal(err)
	}
	result, err := executeCodingCLI(ctx, CodingRunTask{Workspace: workspace, Prompt: "please edit"}, store.CodingCLI{Command: cliPath}, source)
	if err != nil {
		t.Fatal(err)
	}
	if result.Summary != "done" || !reflect.DeepEqual(result.ChangedFiles, []string{"existing"}) || !strings.Contains(result.Diff, "+changed") || len(result.TargetTree) != 40 {
		t.Fatalf("unexpected executable CLI result: %+v", result)
	}
}

func TestCodeAgentCLITimeout(t *testing.T) {
	ctx, cancel := context.WithTimeout(context.Background(), 100*time.Millisecond)
	defer cancel()
	started := time.Now()
	_, _, err := codingCommand(ctx, t.TempDir(), "", "sh", "-c", "sleep 30 & wait")
	if !errors.Is(err, context.DeadlineExceeded) || time.Since(started) > 2*time.Second {
		t.Fatalf("process group timeout: %v (%s)", err, time.Since(started))
	}
}
