package store

import (
	"context"
	"encoding/json"
	"errors"
	"net/url"
	"regexp"
	"strconv"
	"strings"

	"github.com/jackc/pgx/v5"
)

var githubLinkageKeyPattern = regexp.MustCompile(`(?i)\b[A-Z][A-Z0-9_]*-[0-9]+\b`)

type githubLinkageRef struct {
	ID, ProjectID, Key string
}

type githubLinkageCommit struct {
	SHA, Message, URL, Author string
}

// GitHubLinkageEvent reports whether a delivery is a GitHub push or pull request
// event that ProcessGitHubLinkage can associate with work item keys.
func GitHubLinkageEvent(d IntegrationDelivery) bool {
	if d.Provider != "github" {
		return false
	}
	if d.Event == "push" || d.Event == "pull_request" {
		return true
	}
	if _, ok := d.Payload["pull_request"]; ok {
		return true
	}
	_, ok := d.Payload["ref"]
	return ok
}

// ProcessGitHubLinkage associates a verified GitHub push or pull request
// delivery with work items by key, aliases and legacy source summaries. It
// creates branch, commit, pull_request and pull request head SHA links only for
// the current enabled integration, project and matching registered repository.
// The explicit wiring entry point for DispatchIntegrationDelivery is this
// function; it is idempotent across repeated deliveries and is compatible with
// the existing CI check evidence query.
func ProcessGitHubLinkage(ctx context.Context, tx pgx.Tx, d IntegrationDelivery) error {
	if !GitHubLinkageEvent(d) {
		return nil
	}
	allowed, err := githubLinkageScope(ctx, tx, d)
	if err != nil || !allowed {
		return err
	}
	if _, err := tx.Exec(ctx, `SELECT 1 FROM integrations WHERE id=$1::uuid FOR UPDATE`, d.Integration); err != nil {
		return err
	}
	if _, hasPR := d.Payload["pull_request"]; hasPR || d.Event == "pull_request" {
		return githubLinkagePullRequest(ctx, tx, d)
	}
	return githubLinkagePush(ctx, tx, d)
}

func githubLinkageScope(ctx context.Context, tx pgx.Tx, d IntegrationDelivery) (bool, error) {
	var project, platform string
	var enabled bool
	var rawConfig *string
	err := tx.QueryRow(ctx, `SELECT project_id::text,integration_type,COALESCE(enabled,false),config
		FROM integrations WHERE id=$1::uuid`, d.Integration).Scan(&project, &platform, &enabled, &rawConfig)
	if errors.Is(err, pgx.ErrNoRows) {
		return false, nil
	}
	if err != nil {
		return false, err
	}
	if project != d.Project || !enabled || platform != "github" {
		return false, nil
	}
	config, err := githubLinkageConfig(rawConfig)
	if err != nil {
		return false, err
	}
	payloadKey := githubLinkagePayloadRepo(d.Payload)
	configured := githubLinkageConfiguredRepo(config)
	if payloadKey != "" && configured != "" && payloadKey != configured {
		return false, nil
	}
	if payloadKey == "" {
		payloadKey = configured
	}
	if payloadKey == "" {
		return true, nil
	}
	return githubLinkageRegisteredRepo(ctx, tx, d.Project, payloadKey)
}

func githubLinkageConfig(raw *string) (map[string]any, error) {
	if raw == nil || strings.TrimSpace(*raw) == "" {
		return map[string]any{}, nil
	}
	var config map[string]any
	if err := json.Unmarshal([]byte(*raw), &config); err != nil || config == nil {
		return nil, errors.New("github_linkage_config_invalid")
	}
	return config, nil
}

func githubLinkageConfiguredRepo(config map[string]any) string {
	configured := integrationFirst(config["repo_url"], config["repository"])
	if object, ok := configured.(map[string]any); ok {
		configured = integrationFirst(object["full_name"], object["url"])
	}
	return githubLinkageRepoKey(integrationText(configured))
}

func githubLinkagePayloadRepo(payload map[string]any) string {
	for _, field := range []string{"repository", "project"} {
		object := integrationObject(payload[field])
		for _, key := range []string{"full_name", "path_with_namespace", "name_with_owner", "url", "html_url", "clone_url", "git_url", "ssh_url", "git_http_url"} {
			if value := githubLinkageRepoKey(integrationText(object[key])); value != "" {
				return value
			}
		}
	}
	return ""
}

func githubLinkageRepoKey(value string) string {
	value = strings.TrimSpace(value)
	if strings.HasPrefix(value, "git@") && strings.Contains(value, ":") {
		_, value, _ = strings.Cut(value, ":")
	} else if strings.Contains(value, "://") {
		parsed, err := url.Parse(value)
		if err != nil {
			return ""
		}
		value = parsed.Path
	}
	value, _, _ = strings.Cut(value, "?")
	value, _, _ = strings.Cut(value, "#")
	return strings.TrimSuffix(strings.ToLower(strings.Trim(value, "/")), ".git")
}

func githubLinkageRegisteredRepo(ctx context.Context, tx pgx.Tx, project, key string) (bool, error) {
	rows, err := tx.Query(ctx, `SELECT url FROM repositories WHERE project_id=$1::uuid`, project)
	if err != nil {
		return false, err
	}
	defer rows.Close()
	registered := false
	for rows.Next() {
		var target string
		if err := rows.Scan(&target); err != nil {
			return false, err
		}
		registered = true
		if githubLinkageRepoKey(target) == key {
			return true, nil
		}
	}
	if err := rows.Err(); err != nil {
		return false, err
	}
	return !registered, nil
}

func githubLinkageReferences(ctx context.Context, tx pgx.Tx, project, text string) ([]githubLinkageRef, error) {
	keys := githubLinkageKeys(text)
	if len(keys) == 0 {
		return nil, nil
	}
	rows, err := tx.Query(ctx, `SELECT w.id::text,w.project_id::text,COALESCE(p.key||'-'||w.number,'')
		FROM work_items w JOIN projects p ON p.id=w.project_id
		WHERE w.project_id=$1::uuid AND (
			upper(p.key||'-'||w.number)=ANY($2::text[])
			OR upper(COALESCE(w.source_summary,''))=ANY($2::text[])
			OR EXISTS(SELECT 1 FROM work_item_key_aliases a WHERE a.work_item_id=w.id AND upper(a.key)=ANY($2::text[]))
		) ORDER BY w.id`, project, keys)
	if err != nil {
		return nil, err
	}
	return pgx.CollectRows(rows, func(row pgx.CollectableRow) (githubLinkageRef, error) {
		var ref githubLinkageRef
		err := row.Scan(&ref.ID, &ref.ProjectID, &ref.Key)
		return ref, err
	})
}

func githubLinkageKeys(text string) []string {
	seen := map[string]bool{}
	keys := make([]string, 0)
	for _, key := range githubLinkageKeyPattern.FindAllString(text, -1) {
		key = strings.ToUpper(key)
		if !seen[key] {
			seen[key] = true
			keys = append(keys, key)
		}
	}
	return keys
}

func githubLinkageBranch(ref string) string {
	ref = strings.TrimSpace(ref)
	if strings.HasPrefix(ref, "refs/heads/") {
		return strings.TrimPrefix(ref, "refs/heads/")
	}
	return ""
}

func githubLinkagePush(ctx context.Context, tx pgx.Tx, d IntegrationDelivery) error {
	payload := d.Payload
	branch := githubLinkageBranch(integrationText(payload["ref"]))
	after := strings.ToLower(strings.TrimSpace(integrationText(integrationFirst(payload["after"], payload["checkout_sha"]))))
	if after == "" {
		after = strings.ToLower(strings.TrimSpace(integrationText(integrationObject(payload["head_commit"])["id"])))
	}
	if after != "" {
		var duplicate bool
		if err := tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM integration_events
			WHERE integration_id=$1::uuid AND event_type='push' AND external_id=$2)`, d.Integration, after).Scan(&duplicate); err != nil {
			return err
		}
		if duplicate {
			return nil
		}
	}
	commits := githubLinkagePushCommits(payload, after)
	if len(commits) == 0 && branch != "" {
		commits = append(commits, githubLinkageCommit{})
	}
	matched := make([]map[string]any, 0)
	for _, commit := range commits {
		refs, err := githubLinkageReferences(ctx, tx, d.Project, commit.Message+"\n"+branch)
		if err != nil {
			return err
		}
		for _, ref := range refs {
			if err := githubLinkageSavePush(ctx, tx, d, ref, branch, commit); err != nil {
				return err
			}
			matched = append(matched, map[string]any{"work_item_id": ref.ID, "key": ref.Key, "commit_sha": commit.SHA, "branch": branch})
		}
	}
	external := any(nil)
	if after != "" {
		external = after
	}
	result := map[string]any{"commits_count": len(commits), "matched": matched, "branch": branch, "head_sha": after}
	return RecordIntegrationEvent(ctx, tx, d.Integration, "push", external, payload, result, true)
}

func githubLinkagePushCommits(payload map[string]any, after string) []githubLinkageCommit {
	commits := make([]githubLinkageCommit, 0)
	seen := map[string]bool{}
	add := func(object map[string]any) {
		sha := strings.ToLower(strings.TrimSpace(integrationText(integrationFirst(object["id"], object["sha"]))))
		message := integrationText(object["message"])
		if sha == "" && message == "" {
			return
		}
		if sha != "" && seen[sha] {
			return
		}
		if sha != "" {
			seen[sha] = true
		}
		author := integrationText(integrationObject(object["author"])["name"])
		url := integrationText(integrationFirst(object["url"], object["web_url"]))
		commits = append(commits, githubLinkageCommit{SHA: sha, Message: message, URL: url, Author: author})
	}
	if values, ok := payload["commits"].([]any); ok {
		for _, value := range values {
			add(integrationObject(value))
		}
	}
	add(integrationObject(payload["head_commit"]))
	if after != "" && !seen[after] {
		author := integrationText(integrationObject(payload["pusher"])["name"])
		commits = append(commits, githubLinkageCommit{SHA: after, Author: author})
	}
	return commits
}

func githubLinkageSavePush(ctx context.Context, tx pgx.Tx, d IntegrationDelivery, ref githubLinkageRef, branch string, commit githubLinkageCommit) error {
	detail := map[string]any{"message": commit.Message, "commit_sha": commit.SHA, "branch": branch, "author": commit.Author}
	if commit.SHA != "" {
		if err := githubLinkageSave(ctx, tx, d, ref, "commit", commit.SHA, commit.Message, commit.URL, branch, commit.Author, detail); err != nil {
			return err
		}
	}
	if branch != "" {
		branchDetail := map[string]any{"commit_sha": commit.SHA, "branch": branch}
		if err := githubLinkageSave(ctx, tx, d, ref, "branch", branch, branch, "", branch, "", branchDetail); err != nil {
			return err
		}
	}
	return nil
}

func githubLinkagePullRequest(ctx context.Context, tx pgx.Tx, d IntegrationDelivery) error {
	if err := observeGitHubPullRequestHead(ctx, tx, d); err != nil {
		return err
	}
	payload := d.Payload
	pr := integrationObject(payload["pull_request"])
	action := integrationText(payload["action"])
	number := ciPositiveInt(integrationFirst(pr["number"], payload["number"]))
	title := integrationText(pr["title"])
	url := integrationText(integrationFirst(pr["html_url"], pr["url"]))
	head := integrationObject(pr["head"])
	branch := integrationText(head["ref"])
	headSHA := strings.ToLower(strings.TrimSpace(integrationText(head["sha"])))
	description := integrationText(pr["body"])
	author := integrationText(integrationObject(pr["user"])["login"])
	refs, err := githubLinkageReferences(ctx, tx, d.Project, strings.Join([]string{title, description, branch}, "\n"))
	if err != nil {
		return err
	}
	linked := make([]map[string]any, 0)
	for _, ref := range refs {
		if err := githubLinkageSavePullRequest(ctx, tx, d, ref, githubLinkagePR{number: number, action: action, title: title, url: url, branch: branch, headSHA: headSHA, description: description, author: author}); err != nil {
			return err
		}
		linked = append(linked, map[string]any{"work_item_id": ref.ID, "key": ref.Key})
	}
	external := any(nil)
	if number > 0 {
		external = strconv.Itoa(number)
	}
	result := map[string]any{"action": action, "pr_number": number, "title": title, "url": url, "branch": branch, "head_sha": headSHA, "description": description, "linked_work_items": linked}
	if number > 0 {
		payloadRaw, err := json.Marshal(payload)
		if err != nil {
			return err
		}
		resultRaw, err := json.Marshal(result)
		if err != nil {
			return err
		}
		var duplicate bool
		if err := tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM integration_events
			WHERE integration_id=$1::uuid AND event_type='pull_request' AND external_id=$2
			AND payload::jsonb=$3::jsonb AND result::jsonb=$4::jsonb)`, d.Integration, external, string(payloadRaw), string(resultRaw)).Scan(&duplicate); err != nil {
			return err
		}
		if duplicate {
			return nil
		}
	}
	return RecordIntegrationEvent(ctx, tx, d.Integration, "pull_request", external, payload, result, true)
}

type githubLinkagePR struct {
	number                               int
	action, title, url                   string
	branch, headSHA, description, author string
}

func githubLinkageSavePullRequest(ctx context.Context, tx pgx.Tx, d IntegrationDelivery, ref githubLinkageRef, pr githubLinkagePR) error {
	detail := map[string]any{"action": pr.action, "description": pr.description, "head_sha": pr.headSHA, "branch": pr.branch}
	if pr.number > 0 {
		external := strconv.Itoa(pr.number)
		prDetail := map[string]any{"action": pr.action, "description": pr.description, "head_sha": pr.headSHA, "branch": pr.branch, "pull_request": external}
		if err := githubLinkageSave(ctx, tx, d, ref, "pull_request", external, pr.title, pr.url, pr.branch, pr.author, prDetail); err != nil {
			return err
		}
	}
	if pr.branch != "" {
		branchDetail := map[string]any{"pull_request": pr.number, "head_sha": pr.headSHA, "branch": pr.branch}
		if err := githubLinkageSave(ctx, tx, d, ref, "branch", pr.branch, pr.branch, pr.url, pr.branch, pr.author, branchDetail); err != nil {
			return err
		}
	}
	if pr.headSHA != "" {
		title := pr.title
		if title == "" {
			title = pr.headSHA
		}
		if err := githubLinkageSave(ctx, tx, d, ref, "commit", pr.headSHA, title, pr.url, pr.branch, pr.author, detail); err != nil {
			return err
		}
	}
	return nil
}

func githubLinkageSave(ctx context.Context, tx pgx.Tx, d IntegrationDelivery, ref githubLinkageRef, kind, external, title, linkURL, branch, author string, detail map[string]any) error {
	external = strings.TrimSpace(external)
	if external == "" || ref.ProjectID != d.Project {
		return nil
	}
	if title == "" {
		title = external
	}
	if !strings.HasPrefix(linkURL, "http://") && !strings.HasPrefix(linkURL, "https://") {
		linkURL = ""
	}
	raw, err := json.Marshal(detail)
	if err != nil {
		return err
	}
	_, err = tx.Exec(ctx, `INSERT INTO git_work_item_links AS current
		(id,integration_id,project_id,work_item_id,link_type,external_id,title,url,branch,author,metadata)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3::uuid,$4,left($5,255),left($6,500),NULLIF(left($7,2000),''),NULLIF(left($8,255),''),NULLIF(left($9,255),''),$10::json)
		ON CONFLICT(integration_id,link_type,external_id,work_item_id) DO UPDATE SET
			title=EXCLUDED.title,
			url=COALESCE(EXCLUDED.url,current.url),
			branch=COALESCE(EXCLUDED.branch,current.branch),
			author=COALESCE(EXCLUDED.author,current.author),
			metadata=EXCLUDED.metadata,
			updated_at=now()
		WHERE current.title IS DISTINCT FROM EXCLUDED.title
			OR current.url IS DISTINCT FROM COALESCE(EXCLUDED.url,current.url)
			OR current.branch IS DISTINCT FROM COALESCE(EXCLUDED.branch,current.branch)
			OR current.author IS DISTINCT FROM COALESCE(EXCLUDED.author,current.author)
			OR current.metadata::jsonb IS DISTINCT FROM EXCLUDED.metadata::jsonb`,
		d.Integration, d.Project, ref.ID, kind, external, title, linkURL, branch, author, raw)
	return err
}
