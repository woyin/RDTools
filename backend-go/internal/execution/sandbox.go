package execution

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strings"
)

// SandboxRequest describes an isolated repository coding execution request.
type SandboxRequest struct {
	RepoSource string
	Workspace  string
	Command    string
	Args       []string
	Prompt     string
	DockerImg  string
}

// SandboxResult captures the output and base revision from a sandboxed coding run.
type SandboxResult struct {
	Runner       string
	BaseRevision string
	Stdout       string
	Stderr       string
}

// SandboxRunner isolates code-agent repository execution via worktree or optional Docker container.
type SandboxRunner interface {
	Name() string
	Run(ctx context.Context, req SandboxRequest) (SandboxResult, error)
}

// cloneSandboxRepository clones the source into the workspace, removes the
// remote origin so the agent cannot push, and returns the base revision.
func cloneSandboxRepository(ctx context.Context, req SandboxRequest) (string, error) {
	if strings.TrimSpace(req.RepoSource) == "" || strings.TrimSpace(req.Workspace) == "" {
		return "", errors.New("sandbox requires repo_source and workspace")
	}
	isRemote := strings.HasPrefix(req.RepoSource, "https://") || strings.HasPrefix(req.RepoSource, "http://") || strings.HasPrefix(req.RepoSource, "ssh://")
	if !isRemote && !filepath.IsAbs(req.RepoSource) {
		return "", errors.New("local repo_source must be an absolute path")
	}
	cloneArgs := []string{"clone", "--depth", "1", "--", req.RepoSource, "."}
	if !isRemote {
		cloneArgs = []string{"clone", "--no-local", "--no-hardlinks", "--", req.RepoSource, "."}
	}
	if _, err := codingGit(ctx, req.Workspace, cloneArgs...); err != nil {
		return "", err
	}
	if _, err := codingGit(ctx, req.Workspace, "remote", "remove", "origin"); err != nil {
		return "", err
	}
	base, err := codingGit(ctx, req.Workspace, "rev-parse", "HEAD")
	if err != nil {
		return "", err
	}
	return strings.TrimSpace(base), nil
}

// WorktreeSandboxRunner isolates execution inside a fresh temporary directory cloned from a local path or remote URL.
type WorktreeSandboxRunner struct{}

// Name returns the runner identifier.
func (WorktreeSandboxRunner) Name() string { return "worktree" }

// Run clones the repository into req.Workspace and executes req.Command with stripped git hooks.
func (WorktreeSandboxRunner) Run(ctx context.Context, req SandboxRequest) (SandboxResult, error) {
	base, err := cloneSandboxRepository(ctx, req)
	if err != nil {
		return SandboxResult{}, err
	}
	stdout, stderr, err := codingCommand(ctx, req.Workspace, req.Prompt, req.Command, req.Args...)
	return SandboxResult{
		Runner:       "worktree",
		BaseRevision: base,
		Stdout:       stdout,
		Stderr:       stderr,
	}, err
}

// DockerSandboxRunner runs the coding command inside an ephemeral Docker container when explicitly enabled.
type DockerSandboxRunner struct {
	Image string
}

// Name returns the runner identifier.
func (DockerSandboxRunner) Name() string { return "docker" }

// Run clones the repository on the host, then invokes docker run with memory,
// pids and user guardrails mounted on req.Workspace.
func (d DockerSandboxRunner) Run(ctx context.Context, req SandboxRequest) (SandboxResult, error) {
	img := strings.TrimSpace(req.DockerImg)
	if img == "" {
		img = d.Image
	}
	if err := validateDockerImage(img); err != nil {
		return SandboxResult{}, err
	}
	if strings.TrimSpace(req.Command) == "" {
		return SandboxResult{}, errors.New("docker sandbox requires a command")
	}
	if strings.ContainsAny(req.Command, "\x00\r\n") {
		return SandboxResult{}, errors.New("docker sandbox command contains control characters")
	}
	env, err := dockerSandboxEnv()
	if err != nil {
		return SandboxResult{}, err
	}
	base, err := cloneSandboxRepository(ctx, req)
	if err != nil {
		return SandboxResult{}, err
	}
	args := dockerSandboxArgs(img, req)
	stdout, stderr, err := codingCommandWithEnv(ctx, req.Workspace, req.Prompt, env, "docker", args...)
	return SandboxResult{Runner: "docker", BaseRevision: base, Stdout: stdout, Stderr: stderr}, err
}

// dockerImagePattern restricts sandbox image references to plain image names
// so request fields cannot smuggle docker run flags (for example "--privileged"
// or an extra "-v" mount) into the command line.
var dockerImagePattern = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._/:@-]*$`)

func validateDockerImage(img string) error {
	if img == "" {
		return errors.New("docker sandbox image not configured")
	}
	if !dockerImagePattern.MatchString(img) {
		return fmt.Errorf("docker sandbox image %q is not a plain image reference", img)
	}
	return nil
}

// dockerSandboxEnv returns the only host environment allowed to reach the
// docker CLI: an explicit trusted local unix socket (for example colima's
// DOCKER_HOST). Remote endpoints (tcp/ssh/http) are refused so the sandbox
// never targets an untrusted daemon, and no other host variables are leaked.
// DOCKER_CONTEXT is intentionally not propagated because contexts resolve
// outside the stripped HOME and could point at a remote daemon.
func dockerSandboxEnv() ([]string, error) {
	host := strings.TrimSpace(os.Getenv("DOCKER_HOST"))
	if host == "" {
		return nil, nil
	}
	if strings.ContainsAny(host, "\x00\r\n") {
		return nil, errors.New("docker sandbox DOCKER_HOST contains control characters")
	}
	path, ok := strings.CutPrefix(host, "unix://")
	if !ok || !filepath.IsAbs(path) {
		return nil, fmt.Errorf("docker sandbox only accepts a local unix DOCKER_HOST, refusing %q", host)
	}
	return []string{"DOCKER_HOST=" + host}, nil
}

// dockerSandboxArgs builds the docker run arguments with explicit resource and
// network guardrails; memory, pids and user are overridable via environment.
func dockerSandboxArgs(img string, req SandboxRequest) []string {
	memory := strings.TrimSpace(os.Getenv("RDTOOLS_CODE_AGENT__SANDBOX_MEMORY"))
	if memory == "" {
		memory = "2g"
	}
	pids := strings.TrimSpace(os.Getenv("RDTOOLS_CODE_AGENT__SANDBOX_PIDS_LIMIT"))
	if pids == "" {
		pids = "256"
	}
	user := strings.TrimSpace(os.Getenv("RDTOOLS_CODE_AGENT__SANDBOX_USER"))
	if user == "" {
		user = fmt.Sprintf("%d:%d", os.Getuid(), os.Getgid())
	}
	args := []string{"run", "--rm", "--network", "none", "--memory", memory, "--pids-limit", pids, "--user", user, "-v", req.Workspace + ":/workspace", "-w", "/workspace", img, req.Command}
	return append(args, req.Args...)
}

// SelectSandboxRunner picks DockerSandboxRunner when RDTOOLS_CODE_AGENT__SANDBOX=docker, otherwise WorktreeSandboxRunner.
func SelectSandboxRunner() SandboxRunner {
	if strings.EqualFold(strings.TrimSpace(os.Getenv("RDTOOLS_CODE_AGENT__SANDBOX")), "docker") {
		return DockerSandboxRunner{Image: strings.TrimSpace(os.Getenv("RDTOOLS_CODE_AGENT__SANDBOX_IMAGE"))}
	}
	return WorktreeSandboxRunner{}
}
