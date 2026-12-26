package execution

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"os"
	osexec "os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

const codingOutputLimit = 8 << 20

type codingOutput struct {
	bytes.Buffer
	truncated bool
}

// Write buffers command output up to the configured limit and reports the original input length.
func (b *codingOutput) Write(p []byte) (int, error) {
	n := len(p)
	if available := codingOutputLimit - b.Len(); n > available {
		p = p[:available]
		b.truncated = true
	}
	_, _ = b.Buffer.Write(p)
	return n, nil
}

func codingCommand(ctx context.Context, dir, input, command string, args ...string) (string, string, error) {
	return codingCommandWithEnv(ctx, dir, input, nil, command, args...)
}

// codingCommandWithEnv runs a coding command with the stripped sandbox
// environment plus an explicit allowlisted set of extra variables (used only
// to pass a trusted local DOCKER_HOST to the docker CLI).
func codingCommandWithEnv(ctx context.Context, dir, input string, extraEnv []string, command string, args ...string) (string, string, error) {
	cmd := osexec.CommandContext(ctx, command, args...)
	cmd.Dir = dir
	env := []string{"PATH=" + os.Getenv("PATH"), "HOME=" + dir, "GIT_CONFIG_NOSYSTEM=1", "GIT_CONFIG_GLOBAL=/dev/null", "GIT_TERMINAL_PROMPT=0"}
	cmd.Env = append(env, extraEnv...)
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	cmd.Cancel = func() error { return syscall.Kill(-cmd.Process.Pid, syscall.SIGKILL) }
	cmd.WaitDelay = 2 * time.Second
	cmd.Stdin = strings.NewReader(input)
	var stdout, stderr codingOutput
	cmd.Stdout, cmd.Stderr = &stdout, &stderr
	err := cmd.Run()
	if ctx.Err() != nil {
		err = ctx.Err()
	}
	if err == nil && (stdout.truncated || stderr.truncated) {
		err = errors.New("coding command output exceeds limit")
	}
	return strings.ToValidUTF8(stdout.String(), "�"), strings.ToValidUTF8(stderr.String(), "�"), err
}

func codingGit(ctx context.Context, dir string, args ...string) (string, error) {
	out, _, err := codingCommand(ctx, dir, "", "git", append([]string{"-c", "core.hooksPath=/dev/null"}, args...)...)
	if err != nil {
		return "", fmt.Errorf("git %s: %w", args[0], err)
	}
	return out, nil
}

func executeCodingCLI(ctx context.Context, task CodingRunTask, cli store.CodingCLI, source string) (CodingRunResult, error) {
	return executeCodingCLIWithRunner(ctx, task, cli, source, SelectSandboxRunner())
}

// executeCodingCLIWithRunner runs the configured coding CLI inside the selected
// sandbox runner, then captures the staged diff and target tree.
func executeCodingCLIWithRunner(ctx context.Context, task CodingRunTask, cli store.CodingCLI, source string, runner SandboxRunner) (CodingRunResult, error) {
	var result CodingRunResult
	if !filepath.IsAbs(source) {
		return result, errors.New("coding repository requires an absolute local_path")
	}
	if runner == nil {
		runner = SelectSandboxRunner()
	}
	sandbox, err := runner.Run(ctx, SandboxRequest{RepoSource: source, Workspace: task.Workspace, Command: cli.Command, Args: cli.Args, Prompt: task.Prompt})
	if err != nil {
		return result, err
	}
	result.BaseRevision = sandbox.BaseRevision
	result.Summary = strings.ReplaceAll(strings.TrimSpace(sandbox.Stdout+"\n"+sandbox.Stderr), "\x00", "")
	if summary := []rune(result.Summary); len(summary) > 20000 {
		result.Summary = string(summary[:20000])
	}
	if _, err = codingGit(ctx, task.Workspace, "add", "-A"); err != nil {
		return result, err
	}
	result.Diff, err = codingGit(ctx, task.Workspace, "diff", "--cached", "--no-ext-diff", "--no-textconv", "--no-color", "--binary", result.BaseRevision, "--")
	if err != nil {
		return result, err
	}
	names, err := codingGit(ctx, task.Workspace, "diff", "--cached", "--name-only", "-z", result.BaseRevision, "--")
	if err != nil {
		return result, err
	}
	tree, err := codingGit(ctx, task.Workspace, "write-tree")
	if err != nil {
		return result, err
	}
	result.HeadRevision = result.BaseRevision
	result.TargetTree = strings.TrimSpace(tree)
	result.ChangedFiles = []string{}
	if names != "" {
		result.ChangedFiles = strings.Split(strings.TrimSuffix(names, "\x00"), "\x00")
	}
	return result, nil
}
