//go:build sandboxdocker

package execution

import (
	"context"
	"fmt"
	"os"
	osexec "os/exec"
	"path/filepath"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// configureLocalDockerHost 从当前 docker context 解析本机 unix socket 并写入
// DOCKER_HOST。测试不再使用 PATH shim：DockerSandboxRunner 现在必须自己把
// 受信任的本地 DOCKER_HOST 透传给精简环境下的 docker CLI。
func configureLocalDockerHost(t *testing.T) string {
	t.Helper()
	realDocker, err := osexec.LookPath("docker")
	if err != nil {
		t.Skip("docker 不可用")
	}
	out, err := osexec.Command(realDocker, "context", "inspect", "--format", "{{.Endpoints.docker.Host}}").Output()
	if err != nil {
		t.Skipf("无法确定 docker endpoint: %v", err)
	}
	endpoint := strings.TrimSpace(string(out))
	if endpoint == "" || !strings.HasPrefix(endpoint, "unix://") {
		t.Skipf("需要本地 unix docker endpoint，实际: %q", endpoint)
	}
	t.Setenv("DOCKER_HOST", endpoint)
	return endpoint
}

func buildSyntheticRepo(t *testing.T) string {
	t.Helper()
	ctx := context.Background()
	source := t.TempDir()
	if err := os.WriteFile(filepath.Join(source, "README.md"), []byte("synthetic baseline\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	for _, args := range [][]string{
		{"init"},
		{"add", "README.md"},
		{"-c", "user.name=Sandbox Test", "-c", "user.email=sandbox@example.test", "commit", "-m", "synthetic baseline"},
	} {
		if _, err := codingGit(ctx, source, args...); err != nil {
			t.Fatalf("setup synthetic repo: %v", err)
		}
	}
	return source
}

// probeWorkspaceMount 用真实 docker 以与 runner 相同的挂载方式运行容器，并检查
// 容器内写入的标记文件是否出现在宿主目录，以判定该目录是否位于 Docker VM 的
// 共享目录内。仅做探测，不修改任何宿主共享配置或挂载面。
func probeWorkspaceMount(t *testing.T, image, dir string) bool {
	t.Helper()
	marker := filepath.Join(dir, ".mount-probe")
	_ = os.Remove(marker)
	out, err := osexec.Command("docker", "run", "--rm", "--network", "none",
		"--user", fmt.Sprintf("%d:%d", os.Getuid(), os.Getgid()),
		"-v", dir+":/workspace", "-w", "/workspace", image,
		"/bin/sh", "-c", "echo ok > /workspace/.mount-probe").CombinedOutput()
	if err != nil {
		t.Logf("mount probe %s failed: %v: %s", dir, err, strings.TrimSpace(string(out)))
		return false
	}
	_, statErr := os.Stat(marker)
	_ = os.Remove(marker)
	return statErr == nil
}

func TestRealDockerWorkspaceMountability(t *testing.T) {
	image := strings.TrimSpace(os.Getenv("SANDBOX_TEST_IMAGE"))
	if image == "" {
		image = "rdtools-sandbox-stub:local"
	}
	configureLocalDockerHost(t)
	home, err := os.UserHomeDir()
	if err != nil {
		t.Fatal(err)
	}
	inHome, err := os.MkdirTemp(home, ".rdtools-mount-probe-*")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.RemoveAll(inHome) })
	if !probeWorkspaceMount(t, image, inHome) {
		t.Fatalf("$HOME 下的工作目录应可挂载（colima 默认共享 $HOME）: %s", inHome)
	}
	outside := t.TempDir()
	if probeWorkspaceMount(t, image, outside) {
		t.Logf("宿主共享配置已包含 %s，工作目录可直接挂载", filepath.Dir(outside))
	} else {
		t.Logf("宿主共享目录配置限制：%s 不在 Docker VM 共享目录内（colima 默认只共享 $HOME）；"+
			"工作目录必须位于宿主共享目录下，runner 不会通过扩大挂载面绕过该限制", outside)
	}
	// 无论宿主共享配置如何，runner 只把 req.Workspace 挂到 /workspace，
	// 不挂 docker.sock、不加特权/额外挂载。
	args := dockerSandboxArgs(image, SandboxRequest{Workspace: inHome, Command: "/usr/local/bin/agent-cli"})
	joined := strings.Join(args, " ")
	for _, forbidden := range []string{"docker.sock", "--privileged", "--cap-add", "--pid=host", "--mount", ":/host", "/:/"} {
		if strings.Contains(joined, forbidden) {
			t.Fatalf("docker args 不得扩大挂载面或注入容器权限 (%q): %v", forbidden, args)
		}
	}
}

// TestRealDockerSandboxExecutionPath 使用真实 docker 走通 DockerSandboxRunner
// 完整执行路径：宿主侧克隆合成仓库→容器内 --network none 运行桩 CLI→宿主侧抓取 diff。
// 需先构建 deploy/sandbox 下的本地镜像（默认 rdtools-sandbox-stub:local）。
func TestRealDockerSandboxExecutionPath(t *testing.T) {
	image := strings.TrimSpace(os.Getenv("SANDBOX_TEST_IMAGE"))
	if image == "" {
		image = "rdtools-sandbox-stub:local"
	}
	configureLocalDockerHost(t)
	ctx := context.Background()

	// 1) 合成 git 仓库（仅本地临时目录，无真实业务提交、无远端）。
	source := buildSyntheticRepo(t)

	// colima 默认只把宿主 $HOME 挂进 Docker VM，workspace 必须位于共享挂载内，
	// 否则容器看到的 /workspace 为空目录且不可写。
	home, err := os.UserHomeDir()
	if err != nil {
		t.Fatal(err)
	}
	workspace, err := os.MkdirTemp(home, ".rdtools-sandbox-ws-*")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.RemoveAll(workspace) })
	runner := DockerSandboxRunner{Image: image}

	// 2) 走真实执行路径：克隆→容器执行→diff 抓取。
	result, err := executeCodingCLIWithRunner(ctx, CodingRunTask{
		Workspace: workspace,
		Prompt:    "synthetic offline prompt",
	}, store.CodingCLI{Command: "/usr/local/bin/agent-cli"}, source, runner)
	if err != nil {
		t.Fatalf("executeCodingCLIWithRunner: %v", err)
	}
	if len(result.BaseRevision) != 40 {
		t.Fatalf("base revision = %q, want 40-hex", result.BaseRevision)
	}

	// 3) 断言网络隔离与降权执行（桩在容器内输出）。
	if !strings.Contains(result.Summary, "NETWORK_BLOCKED") {
		t.Fatalf("期望网络被隔离，实际输出: %s", result.Summary)
	}
	wantUID := fmt.Sprintf("uid=%d ", os.Getuid())
	if !strings.Contains(result.Summary, wantUID) {
		t.Fatalf("期望以宿主非 root uid 运行 (%s)，实际输出: %s", wantUID, result.Summary)
	}
	if strings.Contains(result.Summary, "uid=0 ") {
		t.Fatalf("容器不应以 root 运行: %s", result.Summary)
	}

	// 4) 断言变更被抓取为 diff，且远端 origin 已移除。
	if len(result.ChangedFiles) != 1 || result.ChangedFiles[0] != "generated.txt" {
		t.Fatalf("changed files = %v, want [generated.txt]", result.ChangedFiles)
	}
	if !strings.Contains(result.Diff, "generated by agent-cli") {
		t.Fatalf("diff 未包含桩生成内容: %s", result.Diff)
	}
	remotes, err := codingGit(ctx, workspace, "remote")
	if err != nil {
		t.Fatal(err)
	}
	if strings.TrimSpace(remotes) != "" {
		t.Fatalf("克隆后必须移除 origin，实际: %q", remotes)
	}

	// 5) 断言真实 docker 运行参数包含全部护栏且不注入容器/扩大挂载面。
	args := dockerSandboxArgs(image, SandboxRequest{Workspace: workspace, Command: "/usr/local/bin/agent-cli"})
	joined := strings.Join(args, " ")
	for _, want := range []string{"--network none", "--rm", "--memory", "--pids-limit", "--user", workspace + ":/workspace", "-w /workspace"} {
		if !strings.Contains(joined, want) {
			t.Fatalf("docker 参数缺少护栏 %q: %v", want, args)
		}
	}
	for _, forbidden := range []string{"docker.sock", "--privileged", "--cap-add", "--pid=host", "--mount", ":/host", "/:/"} {
		if strings.Contains(joined, forbidden) {
			t.Fatalf("docker 参数不得包含 %q: %v", forbidden, args)
		}
	}
}
