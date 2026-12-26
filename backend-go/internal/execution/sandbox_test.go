package execution

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

func TestSandboxSelection(t *testing.T) {
	t.Setenv("RDTOOLS_CODE_AGENT__SANDBOX", "")
	if got := SelectSandboxRunner().Name(); got != "worktree" {
		t.Fatalf("default runner = %s, want worktree", got)
	}
	t.Setenv("RDTOOLS_CODE_AGENT__SANDBOX", "local")
	if got := SelectSandboxRunner().Name(); got != "worktree" {
		t.Fatalf("local runner = %s, want worktree", got)
	}
	t.Setenv("RDTOOLS_CODE_AGENT__SANDBOX", "docker")
	t.Setenv("RDTOOLS_CODE_AGENT__SANDBOX_IMAGE", "golang:1.24")
	if got := SelectSandboxRunner().Name(); got != "docker" {
		t.Fatalf("docker runner = %s, want docker", got)
	}
}

func sandboxSourceRepo(t *testing.T) string {
	t.Helper()
	ctx := context.Background()
	source := t.TempDir()
	for _, args := range [][]string{
		{"init"},
		{"add", "existing"},
		{"-c", "user.name=Test", "-c", "user.email=test@example.test", "commit", "-m", "baseline"},
	} {
		if args[0] == "add" {
			if err := os.WriteFile(filepath.Join(source, "existing"), []byte("before\n"), 0600); err != nil {
				t.Fatal(err)
			}
		}
		if _, err := codingGit(ctx, source, args...); err != nil {
			t.Fatal(err)
		}
	}
	return source
}

func fakeDockerBinary(t *testing.T) {
	t.Helper()
	dir := t.TempDir()
	script := "#!/bin/sh\nprintf '%s\\n' \"$@\" > \"$HOME/docker-args.txt\"\nprintf '%s' \"${DOCKER_HOST:-}\" > \"$HOME/docker-host.txt\"\ncat >/dev/null 2>&1 || true\nexit 0\n"
	if err := os.WriteFile(filepath.Join(dir, "docker"), []byte(script), 0700); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", dir+":"+os.Getenv("PATH"))
}

func argValue(lines []string, flag string) string {
	for index := 0; index+1 < len(lines); index++ {
		if lines[index] == flag {
			return lines[index+1]
		}
	}
	return ""
}

func TestDockerSandboxGuardrailsAndClone(t *testing.T) {
	ctx := context.Background()
	fakeDockerBinary(t)
	t.Setenv("RDTOOLS_CODE_AGENT__SANDBOX_MEMORY", "")
	t.Setenv("RDTOOLS_CODE_AGENT__SANDBOX_PIDS_LIMIT", "")
	t.Setenv("RDTOOLS_CODE_AGENT__SANDBOX_USER", "")
	t.Setenv("DOCKER_HOST", "")
	source, workspace := sandboxSourceRepo(t), t.TempDir()
	result, err := DockerSandboxRunner{Image: "agent-cli:test"}.Run(ctx, SandboxRequest{
		RepoSource: source, Workspace: workspace, Command: "agent-cli", Args: []string{"--mode", "edit"}, Prompt: "do it",
	})
	if err != nil {
		t.Fatal(err)
	}
	if result.Runner != "docker" || len(result.BaseRevision) != 40 {
		t.Fatalf("unexpected docker result: %+v", result)
	}
	raw, err := os.ReadFile(filepath.Join(workspace, "docker-args.txt"))
	if err != nil {
		t.Fatal(err)
	}
	lines := strings.Split(strings.TrimSpace(string(raw)), "\n")
	if argValue(lines, "--memory") != "2g" || argValue(lines, "--pids-limit") != "256" || argValue(lines, "--network") != "none" {
		t.Fatalf("missing docker guardrails: %v", lines)
	}
	if want := fmt.Sprintf("%d:%d", os.Getuid(), os.Getgid()); argValue(lines, "--user") != want {
		t.Fatalf("docker user = %q, want %q", argValue(lines, "--user"), want)
	}
	joined := strings.Join(lines, " ")
	if argValue(lines, "-v") != workspace+":/workspace" || !strings.Contains(joined, "agent-cli:test agent-cli --mode edit") {
		t.Fatalf("unexpected docker args: %v", lines)
	}
	for _, forbidden := range []string{"docker.sock", "--privileged", "--cap-add", "--pid=host", "--mount", ":/host"} {
		if strings.Contains(joined, forbidden) {
			t.Fatalf("docker args must not contain %q: %v", forbidden, lines)
		}
	}
	if info, err := os.Stat(filepath.Join(workspace, ".git")); err != nil || !info.IsDir() {
		t.Fatalf("docker sandbox did not clone the repository: %v", err)
	}
	remotes, err := codingGit(ctx, workspace, "remote")
	if err != nil || strings.TrimSpace(remotes) != "" {
		t.Fatalf("clone origin must be removed: %q err=%v", remotes, err)
	}
}

func TestDockerSandboxPropagatesTrustedLocalDockerHost(t *testing.T) {
	ctx := context.Background()
	fakeDockerBinary(t)
	const host = "unix:///Users/example/.colima/default/docker.sock"
	t.Setenv("DOCKER_HOST", host)
	source, workspace := sandboxSourceRepo(t), t.TempDir()
	if _, err := (DockerSandboxRunner{Image: "agent-cli:test"}).Run(ctx, SandboxRequest{
		RepoSource: source, Workspace: workspace, Command: "agent-cli",
	}); err != nil {
		t.Fatal(err)
	}
	raw, err := os.ReadFile(filepath.Join(workspace, "docker-host.txt"))
	if err != nil {
		t.Fatal(err)
	}
	if got := string(raw); got != host {
		t.Fatalf("docker child DOCKER_HOST = %q, want %q", got, host)
	}
}

func TestDockerSandboxRejectsRemoteDockerHost(t *testing.T) {
	ctx := context.Background()
	for _, host := range []string{
		"tcp://10.0.0.5:2375",
		"ssh://user@example.invalid",
		"http://docker.invalid:2375",
		"https://docker.invalid:2376",
		"unix://relative.sock",
		"fd://3",
	} {
		t.Run(host, func(t *testing.T) {
			fakeDockerBinary(t)
			t.Setenv("DOCKER_HOST", host)
			source, workspace := sandboxSourceRepo(t), t.TempDir()
			if _, err := (DockerSandboxRunner{Image: "agent-cli:test"}).Run(ctx, SandboxRequest{
				RepoSource: source, Workspace: workspace, Command: "agent-cli",
			}); err == nil {
				t.Fatalf("unsafe DOCKER_HOST %q must be rejected", host)
			}
			if _, err := os.Stat(filepath.Join(workspace, "docker-args.txt")); !os.IsNotExist(err) {
				t.Fatalf("docker must not be invoked for %q", host)
			}
		})
	}
}

func TestDockerSandboxRejectsImageInjection(t *testing.T) {
	ctx := context.Background()
	for _, img := range []string{
		"--privileged",
		"-v",
		"agent-cli:test -v /:/host",
		"agent-cli;rm",
		"agent-cli:test\n--privileged",
	} {
		t.Run(img, func(t *testing.T) {
			fakeDockerBinary(t)
			t.Setenv("DOCKER_HOST", "")
			source, workspace := sandboxSourceRepo(t), t.TempDir()
			if _, err := (DockerSandboxRunner{Image: img}).Run(ctx, SandboxRequest{
				RepoSource: source, Workspace: workspace, Command: "agent-cli",
			}); err == nil {
				t.Fatalf("image %q must be rejected", img)
			}
			if _, err := os.Stat(filepath.Join(workspace, "docker-args.txt")); !os.IsNotExist(err) {
				t.Fatalf("docker must not be invoked for image %q", img)
			}
		})
	}
}

func TestCodeAgentCLIDockerSelectionWiring(t *testing.T) {
	ctx := context.Background()
	fakeDockerBinary(t)
	t.Setenv("DOCKER_HOST", "")
	t.Setenv("RDTOOLS_CODE_AGENT__SANDBOX", "docker")
	t.Setenv("RDTOOLS_CODE_AGENT__SANDBOX_IMAGE", "agent-cli:test")
	source, workspace := sandboxSourceRepo(t), t.TempDir()
	result, err := executeCodingCLI(ctx, CodingRunTask{Workspace: workspace, Prompt: "do it"}, store.CodingCLI{Command: "agent-cli"}, source)
	if err != nil {
		t.Fatal(err)
	}
	if len(result.BaseRevision) != 40 {
		t.Fatalf("base revision: %q", result.BaseRevision)
	}
	raw, err := os.ReadFile(filepath.Join(workspace, "docker-args.txt"))
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(raw), "agent-cli:test") || !strings.Contains(string(raw), "--memory") {
		t.Fatalf("docker runner was not selected: %s", raw)
	}
}
