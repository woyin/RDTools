package api

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httputil"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/outboundhttp"
)

var gitPortCacheLocks [256]sync.Mutex

// gitPortBrowse authorizes repository browsing and validates arguments before resolving cached Git data.
func (s *Server) gitPortBrowse(w http.ResponseWriter, r *http.Request) {
	user, ok := s.projectCRUDUser(w, r)
	if !ok {
		return
	}
	id, ok := projectCRUDPath(w, r, "repo_id")
	if !ok {
		return
	}
	query := r.URL.Query()
	operation := filepath.Base(r.URL.Path)
	limit := 20
	if operation == "commits" {
		var problem *fieldError
		limit, problem = readQueryInt(r, "limit", 20, 1, 200)
		if problem != nil {
			writeFieldErrors(w, *problem)
			return
		}
	}
	if operation == "blob" && !query.Has("path") {
		writeFieldErrors(w, missingField("query", "path"))
		return
	}
	ctx := r.Context()
	repository, err := s.store.GetGitRepository(ctx, id)
	if err != nil {
		s.gitPortError(w, err)
		return
	}
	if err := s.store.GitRepositoryPermission(ctx, principal(user), repository.Project, authz.ActionView); err != nil {
		s.projectCRUDError(w, err)
		return
	}
	ref := query.Get("ref")
	if ref == "" {
		ref = repository.Branch
	}
	if ref == "" {
		ref = "HEAD"
	}
	path := query.Get("path")
	if utf8.RuneCountInString(ref) > 255 || strings.HasPrefix(ref, "-") || strings.ContainsRune(ref, 0) {
		writeDetail(w, 500, "Git 操作失败: 无效的 Git ref", nil)
		return
	}
	if operation == "blob" && (path == "" || utf8.RuneCountInString(path) > 2000 || strings.ContainsRune(path, 0)) {
		writeDetail(w, 500, "Git 操作失败: 无效的文件路径", nil)
		return
	}
	lockIndex, _ := strconv.ParseUint(id[:2], 16, 8)
	lock := &gitPortCacheLocks[lockIndex]
	lock.Lock()
	defer lock.Unlock()
	dir, err := refreshGitPortRepository(ctx, repository.URL, id)
	if err == nil {
		var result any
		result, err = readGitPortObject(ctx, dir, operation, ref, path, min(limit, 100))
		if err == nil {
			writeJSON(w, 200, result)
			return
		}
	}
	writeDetail(w, 500, "Git 操作失败: "+err.Error(), nil)
}

func runGitPort(ctx context.Context, dir string, args ...string) ([]byte, error) {
	command := exec.CommandContext(ctx, "git", args...)
	command.Dir = dir
	for _, entry := range os.Environ() {
		key, _, _ := strings.Cut(entry, "=")
		lower := strings.ToLower(key)
		if strings.HasPrefix(key, "GIT_") || strings.HasSuffix(lower, "_proxy") {
			continue
		}
		command.Env = append(command.Env, entry)
	}
	command.Env = append(command.Env, "GIT_CONFIG_NOSYSTEM=1", "GIT_CONFIG_GLOBAL="+os.DevNull, "GIT_TERMINAL_PROMPT=0", "GIT_NO_REPLACE_OBJECTS=1", "GIT_ALLOW_PROTOCOL=http")
	output, err := command.Output()
	var exit *exec.ExitError
	if errors.As(err, &exit) {
		return nil, errors.New(strings.TrimSpace(string(exit.Stderr)))
	}
	return output, err
}

// refreshGitPortRepository refreshes the bare cache through a loopback smart HTTP proxy restricted to the validated HTTPS origin.
func refreshGitPortRepository(ctx context.Context, target, id string) (string, error) {
	if !gitPortURL(target) {
		return "", errors.New("仓库 URL 必须使用不含凭据的 HTTPS 地址")
	}
	remote, err := url.Parse(target)
	if err != nil {
		return "", err
	}
	remote.Path = strings.TrimRight(remote.Path, "/")
	remote.RawPath = strings.TrimRight(remote.RawPath, "/")
	client, err := outboundhttp.Client(ctx, remote.String())
	if err != nil {
		return "", err
	}
	defer client.CloseIdleConnections()
	var nonce [16]byte
	if _, err := rand.Read(nonce[:]); err != nil {
		return "", err
	}
	prefix := "/" + hex.EncodeToString(nonce[:])
	listener, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		return "", err
	}
	// Git speaks smart HTTP over loopback. Every request to the repository is
	// sent to the same approved HTTPS origin by the pinned outbound transport.
	proxy := &httputil.ReverseProxy{
		Transport: client.Transport,
		Rewrite: func(request *httputil.ProxyRequest) {
			segment := strings.TrimPrefix(request.In.URL.Path, prefix)
			request.Out.URL.Scheme = remote.Scheme
			request.Out.URL.Host = remote.Host
			request.Out.URL.Path = remote.Path + segment
			if remote.RawPath != "" {
				request.Out.URL.RawPath = remote.RawPath + segment
			}
			request.Out.URL.RawQuery = request.In.URL.RawQuery
			if remote.RawQuery != "" {
				request.Out.URL.RawQuery = remote.RawQuery
				if request.In.URL.RawQuery != "" {
					request.Out.URL.RawQuery += "&" + request.In.URL.RawQuery
				}
			}
			request.Out.Host = remote.Host
		},
		ModifyResponse: func(response *http.Response) error {
			if response.StatusCode >= 300 && response.StatusCode < 400 {
				return errors.New("Git 仓库禁止重定向")
			}
			return nil
		},
	}
	server := &http.Server{ReadHeaderTimeout: 5 * time.Second, Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if !(r.Method == http.MethodGet && r.URL.Path == prefix+"/info/refs" && r.URL.RawQuery == "service=git-upload-pack") && !(r.Method == http.MethodPost && r.URL.Path == prefix+"/git-upload-pack" && r.URL.RawQuery == "") {
			http.NotFound(w, r)
			return
		}
		if r.Method == http.MethodGet {
			writer := gitPortDiscoveryWriter{ResponseWriter: w}
			proxy.ServeHTTP(writer, r)
			return
		}
		proxy.ServeHTTP(w, r)
	})}
	go func() { _ = server.Serve(listener) }()
	defer server.Close()
	local := "http://" + listener.Addr().String() + prefix
	return gitPortUpdateCache(ctx, local, id)
}

// Reject dumb HTTP before Git can ask the loopback server for arbitrary paths.
type gitPortDiscoveryWriter struct{ http.ResponseWriter }

// WriteHeader replaces a successful discovery status with 502 unless the response advertises smart Git upload-pack.
func (w gitPortDiscoveryWriter) WriteHeader(code int) {
	if code == 200 && w.Header().Get("Content-Type") != "application/x-git-upload-pack-advertisement" {
		w.ResponseWriter.WriteHeader(http.StatusBadGateway)
		return
	}
	w.ResponseWriter.WriteHeader(code)
}

// readGitPortObject reads a path from the cached Git object tree and converts command results for the browser operation.
func readGitPortObject(ctx context.Context, dir, operation, ref, path string, limit int) (any, error) {
	switch operation {
	case "commits":
		args := []string{"log", fmt.Sprintf("--max-count=%d", limit), "-z", "--format=%H%x00%s%x00%an%x00%aI", "--end-of-options", ref, "--"}
		if path != "" {
			args = append(args, path)
		}
		output, err := runGitPort(ctx, dir, args...)
		if err != nil {
			return nil, err
		}
		result := make([]map[string]string, 0)
		if len(output) == 0 {
			return result, nil
		}
		records := strings.Split(strings.TrimSuffix(string(output), "\x00"), "\x00")
		if len(records)%4 != 0 {
			return nil, errors.New("Git 提交格式无效")
		}
		for i := 0; i < len(records); i += 4 {
			result = append(result, map[string]string{"sha": records[i], "message": records[i+1], "author": records[i+2], "date": records[i+3]})
		}
		return result, nil
	case "tree":
		object := ref
		if path != "" {
			object += ":" + path
		}
		output, err := runGitPort(ctx, dir, "ls-tree", "-z", "--full-tree", object, "--")
		if err != nil {
			return nil, err
		}
		result := make([]map[string]any, 0)
		for _, entry := range strings.Split(strings.TrimSuffix(string(output), "\x00"), "\x00") {
			if entry == "" {
				continue
			}
			object, name, ok := strings.Cut(entry, "\t")
			metadata := strings.Fields(object)
			if !ok || len(metadata) != 3 {
				return nil, errors.New("Git 文件树格式无效")
			}
			filename := name
			if path != "" {
				filename = strings.TrimLeft(path+"/"+name, "/")
			}
			result = append(result, map[string]any{"name": name, "path": filename, "type": metadata[1], "size": nil})
		}
		slices.SortFunc(result, func(a, b map[string]any) int {
			at, bt := a["type"] == "tree", b["type"] == "tree"
			if at && !bt {
				return -1
			}
			if bt && !at {
				return 1
			}
			return strings.Compare(a["name"].(string), b["name"].(string))
		})
		return result, nil
	case "blob":
		object := ref + ":" + path
		sizeText, err := runGitPort(ctx, dir, "cat-file", "-s", object)
		if err != nil {
			return nil, err
		}
		size, err := strconv.Atoi(strings.TrimSpace(string(sizeText)))
		if err != nil {
			return nil, errors.New("无法确定文件大小")
		}
		if size > 1<<20 {
			return nil, errors.New("文件超过在线查看限制 (1024KB)")
		}
		output, err := runGitPort(ctx, dir, "cat-file", "blob", object)
		if err != nil {
			return nil, err
		}
		return map[string]string{"content": string(output), "path": path}, nil
	}
	return nil, io.ErrUnexpectedEOF
}

func gitPortUpdateCache(ctx context.Context, local, id string) (string, error) {
	root, err := filepath.Abs("repo_cache")
	if err != nil {
		return "", err
	}
	if err := os.MkdirAll(root, 0700); err != nil {
		return "", err
	}
	dir := filepath.Join(root, id)
	if _, err := os.Stat(dir); err == nil {
		if _, err := runGitPort(ctx, dir, "-c", "http.followRedirects=false", "fetch", "--no-recurse-submodules", local, "+refs/heads/*:refs/heads/*", "+refs/tags/*:refs/tags/*"); err != nil {
			return "", err
		}
		return dir, nil
	} else if !os.IsNotExist(err) {
		return "", err
	}
	temporary, err := os.MkdirTemp(root, id+"-")
	if err != nil {
		return "", err
	}
	defer os.RemoveAll(temporary)
	clone := filepath.Join(temporary, "bare")
	if _, err := runGitPort(ctx, root, "-c", "http.followRedirects=false", "clone", "--bare", "--no-recurse-submodules", "--", local, clone); err != nil {
		return "", err
	}
	if err := os.Rename(clone, dir); err != nil {
		return "", err
	}
	return dir, nil
}
