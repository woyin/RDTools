package store

import (
	"context"
	"encoding/json"
	"fmt"
	"regexp"
	"strings"

	"github.com/jackc/pgx/v5"
)

var gitPortWorkItemKey = regexp.MustCompile(`(?i)\b[A-Z][A-Z0-9_]*-[0-9]+\b`)

type gitPortReference struct {
	id, project  string
	key, summary *string
}

func gitPortReferences(ctx context.Context, tx pgx.Tx, text string) ([]gitPortReference, error) {
	var keys, legacy []string
	for _, key := range gitPortWorkItemKey.FindAllString(text, -1) {
		key = strings.ToUpper(key)
		keys = append(keys, key)
		if strings.HasPrefix(key, "RD-") {
			legacy = append(legacy, key)
		}
	}
	if len(keys) == 0 {
		return nil, nil
	}
	rows, err := tx.Query(ctx, `SELECT w.id,w.project_id,p.key||'-'||w.number,w.source_summary
 FROM work_items w JOIN projects p ON p.id=w.project_id WHERE
 upper(p.key||'-'||w.number)=ANY($1::text[]) OR w.source_summary=ANY($2::text[]) OR
 EXISTS(SELECT 1 FROM work_item_key_aliases a WHERE a.work_item_id=w.id AND a.key=ANY($1::text[])) ORDER BY w.id`, keys, legacy)
	if err != nil {
		return nil, err
	}
	return pgx.CollectRows(rows, func(row pgx.CollectableRow) (gitPortReference, error) {
		var ref gitPortReference
		err := row.Scan(&ref.id, &ref.project, &ref.key, &ref.summary)
		return ref, err
	})
}

func saveGitPortLink(ctx context.Context, tx pgx.Tx, d IntegrationDelivery, ref gitPortReference, kind, id, title, url, branch, author string, detail map[string]any) error {
	id = strings.TrimSpace(id)
	if id == "" {
		return nil
	}
	if title == "" {
		title = id
	}
	if !strings.HasPrefix(url, "http://") && !strings.HasPrefix(url, "https://") {
		url = ""
	}
	raw, err := json.Marshal(detail)
	if err != nil {
		return err
	}
	_, err = tx.Exec(ctx, `INSERT INTO git_work_item_links(id,integration_id,project_id,work_item_id,link_type,external_id,title,url,branch,author,metadata)
 VALUES(gen_random_uuid(),$1,$2,$3,$4,left($5,255),left($6,500),NULLIF(left($7,2000),''),NULLIF(left($8,255),''),NULLIF(left($9,255),''),$10::json)
 ON CONFLICT(integration_id,link_type,external_id,work_item_id) DO NOTHING`, d.Integration, d.Project, ref.id, kind, id, title, url, branch, author, raw)
	return err
}

func processGitPortPush(ctx context.Context, tx pgx.Tx, d IntegrationDelivery) error {
	payload := d.Payload
	commits, _ := payload["commits"].([]any)
	branch := strings.TrimPrefix(integrationText(payload["ref"]), "refs/heads/")
	external := integrationText(payload["after"])
	if _, ok := payload["after"]; !ok {
		external = integrationText(payload["checkout_sha"])
	}
	duplicate := false
	// Serialize push deduplication within this integration.
	if _, err := tx.Exec(ctx, `SELECT 1 FROM integrations WHERE id=$1 FOR UPDATE`, d.Integration); err != nil {
		return err
	}
	if external != "" {
		if err := tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM integration_events WHERE integration_id=$1 AND event_type='push' AND external_id=$2)`, d.Integration, external).Scan(&duplicate); err != nil {
			return err
		}
	}
	matched := make([]map[string]any, 0)
	for _, value := range commits {
		commit := integrationObject(value)
		sha, message := integrationText(commit["id"]), integrationText(commit["message"])
		author := integrationText(integrationObject(commit["author"])["name"])
		url := integrationText(commit["url"])
		if url == "" {
			url = integrationText(commit["web_url"])
		}
		refs, err := gitPortReferences(ctx, tx, message+"\n"+branch)
		if err != nil {
			return err
		}
		for _, ref := range refs {
			entry := map[string]any{"commit_sha": sha, "work_item_id": ref.id, "source_summary": ref.summary}
			switch {
			case ref.project != d.Project:
				entry["skipped"] = "item_not_in_integration_project"
			case duplicate:
				entry["skipped"] = "duplicate_delivery"
			default:
				if err := saveGitPortLink(ctx, tx, d, ref, "commit", sha, message, url, branch, author, map[string]any{"message": message}); err != nil {
					return err
				}
				if err := saveGitPortLink(ctx, tx, d, ref, "branch", branch, branch, "", branch, "", map[string]any{"commit_sha": sha}); err != nil {
					return err
				}
				entry["linked"] = true
			}
			matched = append(matched, entry)
		}
	}
	return RecordIntegrationEvent(ctx, tx, d.Integration, "push", external, payload, map[string]any{"commits_count": len(commits), "matched": matched}, true)
}

func processGitPortPullRequest(ctx context.Context, tx pgx.Tx, d IntegrationDelivery) error {
	payload := d.Payload
	action, number, title, url, branch, description := integrationText(payload["action"]), any(nil), "", "", "", ""
	if source, ok := payload["pull_request"]; ok {
		pr := integrationObject(source)
		number = integrationFirst(pr["number"], payload["number"])
		title, url, branch, description = integrationText(pr["title"]), integrationText(pr["html_url"]), integrationText(integrationObject(pr["head"])["ref"]), integrationText(pr["body"])
	} else {
		attributes := integrationObject(payload["object_attributes"])
		mr := integrationObject(payload["merge_request"])
		if mr == nil {
			mr = attributes
		}
		action = integrationText(integrationFirst(attributes["action"], mr["action"], payload["state"]))
		number = integrationFirst(mr["iid"], mr["number"])
		title, url, branch, description = integrationText(mr["title"]), integrationText(integrationFirst(mr["url"], mr["html_url"])), integrationText(mr["source_branch"]), integrationText(mr["description"])
	}
	external := ""
	if number != nil {
		external = fmt.Sprint(number)
	}
	refs, err := gitPortReferences(ctx, tx, strings.Join([]string{title, description, branch}, "\n"))
	if err != nil {
		return err
	}
	linked := make([]map[string]any, 0)
	for _, ref := range refs {
		if ref.project != d.Project {
			continue
		}
		if err := saveGitPortLink(ctx, tx, d, ref, "pull_request", external, title, url, branch, "", map[string]any{"action": action, "description": description}); err != nil {
			return err
		}
		if err := saveGitPortLink(ctx, tx, d, ref, "branch", branch, branch, url, branch, "", map[string]any{"pull_request": external}); err != nil {
			return err
		}
		linked = append(linked, map[string]any{"work_item_id": ref.id, "key": ref.key})
	}
	return RecordIntegrationEvent(ctx, tx, d.Integration, "pull_request", external, payload, map[string]any{"action": action, "pr_number": number, "title": title, "url": url, "branch": branch, "description": description, "linked_work_items": linked}, true)
}

func integrationObject(value any) map[string]any { obj, _ := value.(map[string]any); return obj }
func integrationText(value any) string           { text, _ := value.(string); return text }
func integrationFirst(values ...any) any {
	for _, value := range values {
		if value != nil && value != "" {
			return value
		}
	}
	return nil
}
