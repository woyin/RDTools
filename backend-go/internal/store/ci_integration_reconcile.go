package store

import (
	"context"
	"crypto/sha1"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/outboundhttp"
)

func ciPublicationUUID5(id, text string) string {
	namespace, _ := hex.DecodeString(strings.ReplaceAll(id, "-", ""))
	digest := sha1.Sum(append(namespace, []byte(text)...))
	digest[6] = (digest[6] & 0x0f) | 0x50
	digest[8] = (digest[8] & 0x3f) | 0x80
	return hex.EncodeToString(digest[:16])
}

// ReconcileDeliveryChecks fetches provider observations and records the head and check attempts in one transaction.
func (s *Store) ReconcileDeliveryChecks(ctx context.Context, id string) error {
	c, err := s.deliveryCheckContext(ctx, id)
	if err != nil {
		return err
	}
	switch {
	case c.Integration == "":
		return deliveryConflict("未配置对应仓库的 GitHub CI 集成")
	case len(c.Required) == 0:
		return deliveryConflict("没有配置 required_checks")
	case c.Head == nil || c.PR == nil:
		return deliveryConflict("发布回执缺少 PR 编号或 head SHA")
	}
	token := integrationText(integrationFirst(c.Config["token"], c.Config["access_token"]))
	if strings.TrimSpace(token) == "" {
		return deliveryConflict("GitHub CI 集成缺少只读查询令牌")
	}
	head, observed, checks, err := fetchGitHubPublicationChecks(ctx, c.URL, token, *c.Head, *c.PR)
	if err != nil {
		return ProjectCRUDDetailError{Status: 502, Detail: "GitHub required check 查询失败"}
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	if _, err := tx.Exec(ctx, `UPDATE delivery_publication_intents SET provider_head_sha=$2,provider_head_observed_at=$3,updated_at=now() WHERE id=$1 AND (provider_head_observed_at IS NULL OR provider_head_observed_at<=$3)`, id, head, observed); err != nil {
		return err
	}
	rawConfig, err := json.Marshal(c.Config)
	if err != nil {
		return err
	}
	config := string(rawConfig)
	d := IntegrationDelivery{Project: c.Project, Integration: c.Integration, Provider: c.Provider, Config: &config}
	for _, check := range checks {
		if !strings.EqualFold(check.Commit, *c.Head) {
			continue
		}
		d.DeliveryID = "reconcile:" + ciPublicationUUID5(id, fmt.Sprintf("%s:%d", check.RunID, check.Attempt))
		if err := recordDeliveryCIChecks(ctx, tx, d, check); err != nil {
			return err
		}
	}
	return tx.Commit(ctx)
}

// fetchGitHubPublicationChecks fetches the observed pull request head and paginated checks for the expected commit from GitHub.
func fetchGitHubPublicationChecks(ctx context.Context, repositoryURL, token, expected string, pr int) (string, time.Time, []CIBuildStatus, error) {
	repository, err := url.Parse(repositoryURL)
	if err != nil || repository.User != nil || !strings.EqualFold(repository.Hostname(), "github.com") || len(token) > 8192 {
		return "", time.Time{}, nil, errors.New("invalid GitHub repository or token")
	}
	path := strings.TrimSuffix(strings.Trim(repository.Path, "/"), ".git")
	parts := strings.Split(path, "/")
	if len(parts) != 2 || parts[0] == "" || parts[1] == "" {
		return "", time.Time{}, nil, errors.New("invalid GitHub repository path")
	}
	base := "https://api.github.com/repos/" + url.PathEscape(parts[0]) + "/" + url.PathEscape(parts[1])
	client, err := outboundhttp.Client(ctx, base)
	if err != nil {
		return "", time.Time{}, nil, err
	}
	defer client.CloseIdleConnections()
	client.Timeout = 15 * time.Second
	fetch := func(target string, out any) error {
		return ciFetchGitHubJSON(ctx, client, token, target, out)
	}
	var headResponse struct {
		Head struct {
			SHA string `json:"sha"`
		} `json:"head"`
		Updated *time.Time `json:"updated_at"`
	}
	if err := fetch(fmt.Sprintf("%s/pulls/%d", base, pr), &headResponse); err != nil {
		return "", time.Time{}, nil, err
	}
	head := strings.ToLower(headResponse.Head.SHA)
	if head == "" || len(head) > 64 {
		return "", time.Time{}, nil, errors.New("GitHub pull request head missing")
	}
	observed := time.Now().UTC()
	if headResponse.Updated != nil {
		observed = headResponse.Updated.UTC()
	}
	if head != expected {
		return head, observed, nil, nil
	}
	var result []CIBuildStatus
	for page := 1; page <= 10; page++ {
		var res struct {
			Checks []map[string]any `json:"check_runs"`
		}
		if err := fetch(fmt.Sprintf("%s/commits/%s/check-runs?filter=latest&per_page=100&page=%d", base, url.PathEscape(expected), page), &res); err != nil {
			return "", time.Time{}, nil, err
		}
		if res.Checks == nil {
			return "", time.Time{}, nil, errors.New("invalid GitHub check response")
		}
		for _, check := range res.Checks {
			if check["id"] == nil || integrationText(check["name"]) == "" || integrationText(check["head_sha"]) == "" {
				continue
			}
			check["created_at"] = integrationFirst(check["started_at"], check["created_at"])
			check["updated_at"] = integrationFirst(check["completed_at"], check["created_at"])
			build, err := parseCIBuild(IntegrationDelivery{Provider: "github", Payload: map[string]any{"check_run": check, "repository": map[string]any{"full_name": path}}})
			if err != nil {
				return "", time.Time{}, nil, err
			}
			if attempt := ciPositiveInt(check["run_attempt"]); attempt > 0 {
				build.Attempt = attempt
			}
			build.PullRequests = []int{pr}
			result = append(result, build)
		}
		if len(res.Checks) < 100 {
			break
		}
	}
	return head, observed, result, nil
}

func ciFetchGitHubJSON(ctx context.Context, client *http.Client, token, target string, out any) error {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, target, nil)
	if err != nil {
		return err
	}
	req.Header.Set("Authorization", "Bearer "+token)
	req.Header.Set("Accept", "application/vnd.github+json")
	req.Header.Set("X-GitHub-Api-Version", "2022-11-28")
	res, err := client.Do(req)
	if err != nil {
		return err
	}
	defer res.Body.Close()
	if res.StatusCode != http.StatusOK {
		return fmt.Errorf("GitHub returned HTTP %d", res.StatusCode)
	}
	dec := json.NewDecoder(io.LimitReader(res.Body, 8<<20))
	dec.UseNumber()
	return dec.Decode(out)
}
