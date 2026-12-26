package execution

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	osexec "os/exec"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/outboundhttp"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

var githubObjectID = regexp.MustCompile(`^[0-9a-f]{40}$`)

type githubStatusError int

// Error reports the HTTP status returned by GitHub.
func (e githubStatusError) Error() string { return fmt.Sprintf("GitHub returned HTTP %d", int(e)) }

type githubPublication struct {
	client      *http.Client
	base, token string
}

func (g githubPublication) request(ctx context.Context, method, path string, body, out any, want int) error {
	var input []byte
	var err error
	if body != nil {
		input, err = json.Marshal(body)
		if err != nil {
			return err
		}
	}
	request, err := http.NewRequestWithContext(ctx, method, g.base+path, bytes.NewReader(input))
	if err != nil {
		return err
	}
	request.Header.Set("Authorization", "Bearer "+g.token)
	request.Header.Set("Accept", "application/vnd.github+json")
	request.Header.Set("X-GitHub-Api-Version", "2022-11-28")
	if body != nil {
		request.Header.Set("Content-Type", "application/json")
	}
	response, err := g.client.Do(request)
	if err != nil {
		return err
	}
	defer response.Body.Close()
	if response.StatusCode != want {
		return githubStatusError(response.StatusCode)
	}
	return json.NewDecoder(io.LimitReader(response.Body, 8<<20)).Decode(out)
}

type githubSHA struct {
	SHA string `json:"sha"`
}
type githubCommit struct {
	SHA     string      `json:"sha"`
	Message string      `json:"message"`
	Tree    githubSHA   `json:"tree"`
	Parents []githubSHA `json:"parents"`
}
type githubPR struct {
	Number int    `json:"number"`
	URL    string `json:"html_url"`
	Body   string `json:"body"`
	Head   struct {
		SHA string `json:"sha"`
		Ref string `json:"ref"`
	} `json:"head"`
	Base struct {
		Ref string `json:"ref"`
	} `json:"base"`
}

func validPublicationPR(pr githubPR, p store.AgentPublication, head string) bool {
	parsed, err := url.Parse(pr.URL)
	return err == nil && parsed.Scheme == "https" && parsed.User == nil && parsed.Host == "github.com" && strings.EqualFold(parsed.Path, fmt.Sprintf("/%s/pull/%d", p.RepositoryPath, pr.Number)) && pr.Number > 0 && pr.Head.SHA == head && pr.Head.Ref == p.Branch && pr.Base.Ref == p.TargetBranch
}
func publicationReceipt(p store.AgentPublication) (string, error) {
	raw, err := json.Marshal(map[string]string{"publication_id": p.ID, "artifact_id": p.Artifact, "pr_url": p.PRURL, "head_revision": p.PublishedHead})
	return string(raw), err
}

// applyApprovedPublication prepares the approved artifact, publishes it, and records the remote result.
func (h agentJobHandler) applyApprovedPublication(ctx context.Context, _ pgx.Tx, binding store.ApprovalResumeBinding) (string, error) {
	p, err := h.db.PrepareAgentPublication(ctx, binding)
	if err != nil {
		return "", err
	}
	if p.Status == "succeeded" {
		if err := h.db.RecordAgentPublicationLinks(ctx, p.ID); err != nil {
			return "", err
		}
		return publicationReceipt(p)
	}
	factory := h.options.PublishClient
	if factory == nil {
		factory = outboundhttp.Client
	}
	base := h.options.PublishBaseURL
	if base == "" {
		base = "https://api.github.com"
	}
	parts := strings.Split(p.RepositoryPath, "/")
	target := strings.TrimRight(base, "/") + "/repos/" + url.PathEscape(parts[0]) + "/" + url.PathEscape(parts[1])
	client, err := factory(ctx, target)
	if err != nil {
		return "", err
	}
	safeClient := *client
	safeClient.CheckRedirect = func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }
	defer safeClient.CloseIdleConnections()
	claim, err := h.db.ClaimDeliveryPublication(ctx, p.ID, "agent-approval:"+binding.RunID, 120)
	if err != nil {
		return "", err
	}
	if claim == nil {
		return "", errors.New("publication is already claimed or terminal")
	}
	g := githubPublication{client: &safeClient, base: target, token: p.Token}
	publish := func() error {
		var existing []githubPR
		query := url.Values{"state": {"all"}, "per_page": {"100"}, "head": {parts[0] + ":" + p.Branch}, "base": {p.TargetBranch}}
		if err := g.request(ctx, "GET", "/pulls?"+query.Encode(), nil, &existing, 200); err != nil {
			return err
		}
		for _, pr := range existing {
			if !strings.Contains(pr.Body, p.Marker) {
				continue
			}
			if !githubObjectID.MatchString(pr.Head.SHA) || !validPublicationPR(pr, p, pr.Head.SHA) {
				return errors.New("existing PR does not match the approved publication")
			}
			if err := g.verifyCommit(ctx, pr.Head.SHA, p); err != nil {
				return err
			}
			p.PublishedHead, p.PRURL = pr.Head.SHA, pr.URL
			return h.db.RecordAgentPublicationHead(ctx, p.ID, claim.LeaseToken, p.PublishedHead)
		}
		head, err := g.publishTree(ctx, p)
		if err != nil {
			return err
		}
		if err = h.db.RecordAgentPublicationHead(ctx, p.ID, claim.LeaseToken, head); err != nil {
			return err
		}
		var pr githubPR
		if err = g.request(ctx, "POST", "/pulls", map[string]any{"title": p.Title, "base": p.TargetBranch, "head": p.Branch, "body": "Approved RDTools delivery artifact " + p.Artifact + "\n\n<!-- " + p.Marker + " -->"}, &pr, 201); err != nil {
			return err
		}
		if !validPublicationPR(pr, p, head) {
			return errors.New("created PR does not match the approved publication")
		}
		p.PublishedHead, p.PRURL = head, pr.URL
		return nil
	}
	if err = publish(); err != nil {
		finish, cancel := context.WithTimeout(context.WithoutCancel(ctx), 5*time.Second)
		defer cancel()
		code := "github_publication_unconfirmed"
		if _, recordErr := h.db.RecordDeliveryPublicationOutcome(finish, p.ID, claim.LeaseToken, store.DeliveryPublicationOutcome{Status: "unknown", ErrorCode: &code}); recordErr != nil {
			return "", recordErr
		}
		return "", err
	}
	number := p.PRURL[strings.LastIndex(p.PRURL, "/")+1:]
	if _, err = h.db.RecordDeliveryPublicationOutcome(ctx, p.ID, claim.LeaseToken, store.DeliveryPublicationOutcome{Status: "succeeded", ProviderPRID: &number, ProviderPRURL: &p.PRURL}); err != nil {
		return "", err
	}
	if err = h.db.RecordAgentPublicationLinks(ctx, p.ID); err != nil {
		return "", err
	}
	return publicationReceipt(p)
}

func (g githubPublication) verifyCommit(ctx context.Context, head string, p store.AgentPublication) error {
	var commit githubCommit
	if err := g.request(ctx, "GET", "/git/commits/"+head, nil, &commit, 200); err != nil {
		return err
	}
	if commit.SHA != head || commit.Tree.SHA != p.TargetTree || len(commit.Parents) != 1 || commit.Parents[0].SHA != p.SourceHead || !strings.Contains(commit.Message, p.Marker) {
		return errors.New("publication commit is not bound to the approved artifact")
	}
	return nil
}

type publicationTreeEntry struct{ mode, kind, sha string }

func publicationGit(ctx context.Context, workspace string, args ...string) ([]byte, error) {
	return osexec.CommandContext(ctx, "git", append([]string{"-C", workspace}, args...)...).Output()
}
func publicationTree(ctx context.Context, workspace, tree string) (map[string]publicationTreeEntry, error) {
	raw, err := publicationGit(ctx, workspace, "ls-tree", "-rz", "--full-tree", tree)
	if err != nil {
		return nil, err
	}
	result := map[string]publicationTreeEntry{}
	for _, line := range bytes.Split(raw, []byte{0}) {
		if len(line) == 0 {
			continue
		}
		header, path, ok := strings.Cut(string(line), "\t")
		fields := strings.Fields(header)
		if !ok || len(fields) != 3 {
			return nil, errors.New("invalid approved Git tree")
		}
		result[path] = publicationTreeEntry{fields[0], fields[1], fields[2]}
	}
	return result, nil
}

// publishTree creates or verifies the publication branch and checks that GitHub returns the approved tree and parent.
func (g githubPublication) publishTree(ctx context.Context, p store.AgentPublication) (string, error) {
	if !githubObjectID.MatchString(p.SourceHead) || !githubObjectID.MatchString(p.TargetTree) {
		return "", errors.New("approved artifact lacks GitHub commit/tree identities")
	}
	var ref struct {
		Object githubSHA `json:"object"`
	}
	err := g.request(ctx, "GET", "/git/ref/heads/"+url.PathEscape(p.Branch), nil, &ref, 200)
	if err == nil {
		if !githubObjectID.MatchString(ref.Object.SHA) {
			return "", errors.New("publication branch has no commit")
		}
		return ref.Object.SHA, g.verifyCommit(ctx, ref.Object.SHA, p)
	}
	var status githubStatusError
	if !errors.As(err, &status) || int(status) != 404 {
		return "", err
	}
	var parent githubCommit
	if err = g.request(ctx, "GET", "/git/commits/"+p.SourceHead, nil, &parent, 200); err != nil {
		return "", err
	}
	localBase, err := publicationGit(ctx, p.Workspace, "rev-parse", p.SourceHead+"^{tree}")
	if err != nil {
		return "", err
	}
	if parent.SHA != p.SourceHead || strings.TrimSpace(string(localBase)) != parent.Tree.SHA {
		return "", errors.New("remote base differs from the approved artifact base")
	}
	before, err := publicationTree(ctx, p.Workspace, parent.Tree.SHA)
	if err != nil {
		return "", err
	}
	after, err := publicationTree(ctx, p.Workspace, p.TargetTree)
	if err != nil {
		return "", err
	}
	entries, err := g.uploadTreeChanges(ctx, p.Workspace, before, after)
	if err != nil {
		return "", err
	}
	var tree githubSHA
	if err = g.request(ctx, "POST", "/git/trees", map[string]any{"base_tree": parent.Tree.SHA, "tree": entries}, &tree, 201); err != nil {
		return "", err
	}
	if tree.SHA != p.TargetTree {
		return "", errors.New("remote tree digest differs from the approved tree")
	}
	var commit githubCommit
	if err = g.request(ctx, "POST", "/git/commits", map[string]any{"message": p.Title + "\n\n" + p.Marker, "tree": p.TargetTree, "parents": []string{p.SourceHead}}, &commit, 201); err != nil {
		return "", err
	}
	if !githubObjectID.MatchString(commit.SHA) || commit.Tree.SHA != p.TargetTree || len(commit.Parents) != 1 || commit.Parents[0].SHA != p.SourceHead {
		return "", errors.New("remote commit differs from approved tree/parent")
	}
	if err = g.request(ctx, "POST", "/git/refs", map[string]string{"ref": "refs/heads/" + p.Branch, "sha": commit.SHA}, &ref, 201); err != nil {
		return "", err
	}
	if ref.Object.SHA != commit.SHA {
		return "", errors.New("remote branch does not reference the approved commit")
	}
	return commit.SHA, nil
}

// uploadTreeChanges uploads new blobs and returns a stable tree delta. Each uploaded digest must match the approved tree.
func (g githubPublication) uploadTreeChanges(ctx context.Context, workspace string, before, after map[string]publicationTreeEntry) ([]map[string]any, error) {
	paths := make([]string, 0, len(before)+len(after))
	known := map[string]bool{}
	for path, entry := range before {
		paths = append(paths, path)
		known[entry.sha] = true
	}
	for path := range after {
		if _, ok := before[path]; !ok {
			paths = append(paths, path)
		}
	}
	slices.Sort(paths)
	entries := []map[string]any{}
	for _, path := range paths {
		old, existed := before[path]
		entry, present := after[path]
		if present && existed && old == entry {
			continue
		}
		if !present {
			entries = append(entries, map[string]any{"path": path, "mode": old.mode, "type": old.kind, "sha": nil})
			continue
		}
		if entry.kind == "blob" && !known[entry.sha] {
			size, err := publicationGit(ctx, workspace, "cat-file", "-s", entry.sha)
			if err != nil {
				return nil, err
			}
			length, err := strconv.Atoi(strings.TrimSpace(string(size)))
			if err != nil || length > 100<<20 {
				return nil, errors.New("approved blob exceeds GitHub's 100 MiB limit")
			}
			content, err := publicationGit(ctx, workspace, "cat-file", "blob", entry.sha)
			if err != nil {
				return nil, err
			}
			var created githubSHA
			if err = g.request(ctx, "POST", "/git/blobs", map[string]string{"encoding": "base64", "content": base64.StdEncoding.EncodeToString(content)}, &created, 201); err != nil {
				return nil, err
			}
			if created.SHA != entry.sha {
				return nil, errors.New("remote blob digest differs from the approved tree")
			}
			known[entry.sha] = true
		}
		entries = append(entries, map[string]any{"path": path, "mode": entry.mode, "type": entry.kind, "sha": entry.sha})
	}
	return entries, nil
}
