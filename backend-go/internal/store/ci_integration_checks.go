package store

import (
	"context"
	"encoding/json"
	"errors"
	"net/url"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
)

func observeGitHubPullRequestHead(ctx context.Context, tx pgx.Tx, d IntegrationDelivery) error {
	action := integrationText(d.Payload["action"])
	if action != "opened" && action != "reopened" && action != "synchronize" {
		return nil
	}
	pr := integrationObject(d.Payload["pull_request"])
	sha := integrationText(integrationObject(pr["head"])["sha"])
	number := ciPositiveInt(pr["number"])
	repoData := integrationObject(d.Payload["repository"])
	if number == 0 || strings.TrimSpace(sha) == "" || len(sha) > 64 || repoData == nil {
		return nil
	}
	repo, err := ciRegisteredRepository(ctx, tx, d, ciRepositoryKey(integrationText(repoData["full_name"])))
	if err != nil {
		return err
	}
	at := time.Now().UTC()
	if text := integrationText(pr["updated_at"]); text != "" {
		at, err = time.Parse(time.RFC3339Nano, text)
		if err != nil {
			return err
		}
		at = at.UTC()
	}
	_, err = tx.Exec(ctx, `WITH publication AS (
 SELECT id FROM delivery_publication_intents WHERE repository_id=$1 AND
 COALESCE((regexp_match(split_part(provider_pr_url,'?',1),'/([0-9]+)/?$'))[1]::numeric,CASE WHEN provider_pr_id ~ '^[0-9]+$' THEN provider_pr_id::numeric END)=$2
 ORDER BY (lower(head_revision)=lower($3)) DESC NULLS LAST,created_at DESC LIMIT 1)
 UPDATE delivery_publication_intents SET provider_head_sha=lower($3),provider_head_observed_at=$4,updated_at=now()
 WHERE id=(SELECT id FROM publication) AND (provider_head_observed_at IS NULL OR provider_head_observed_at<=$4)`, repo, number, sha, at)
	return err
}

func ciRepositoryKey(value string) string {
	if strings.HasPrefix(value, "git@") && strings.Contains(value, ":") {
		_, value, _ = strings.Cut(value, ":")
	} else if strings.Contains(value, "://") {
		parsed, err := url.Parse(value)
		if err != nil {
			return ""
		}
		value = parsed.Path
	}
	return strings.TrimSuffix(strings.ToLower(strings.Trim(strings.TrimSpace(value), "/")), ".git")
}

func ciRegisteredRepository(ctx context.Context, tx pgx.Tx, d IntegrationDelivery, key string) (string, error) {
	if key == "" {
		return "", errors.New("ci_repository_missing")
	}
	var config map[string]any
	if d.Config != nil && *d.Config != "" && json.Unmarshal([]byte(*d.Config), &config) != nil {
		return "", errors.New("ci_integration_config_invalid")
	}
	configured := integrationFirst(config["repo_url"], config["repository"])
	if c, ok := configured.(map[string]any); ok {
		configured = integrationFirst(c["full_name"], c["url"])
	}
	if configured, ok := configured.(string); ok && ciRepositoryKey(configured) != key {
		return "", errors.New("ci_repository_mismatch")
	}
	rows, err := tx.Query(ctx, `SELECT id,url FROM repositories WHERE project_id=$1`, d.Project)
	if err != nil {
		return "", err
	}
	defer rows.Close()
	for rows.Next() {
		var id, target string
		if err := rows.Scan(&id, &target); err != nil {
			return "", err
		}
		if ciRepositoryKey(target) == key {
			return id, nil
		}
	}
	if err := rows.Err(); err != nil {
		return "", err
	}
	return "", errors.New("ci_repository_not_registered")
}

func recordDeliveryCIChecks(ctx context.Context, tx pgx.Tx, d IntegrationDelivery, b CIBuildStatus) error {
	repo, err := ciRegisteredRepository(ctx, tx, d, ciRepositoryKey(b.Repository))
	if err != nil {
		return err
	}
	if b.RunID == "" || b.Commit == "" || len(b.Commit) > 64 || b.Attempt < 1 || d.DeliveryID == "" {
		return errors.New("ci_check_identity_invalid")
	}
	state := b.CheckStatus
	switch state {
	case "requested", "queued", "waiting", "pending":
		state = "queued"
	case "in_progress", "in-progress":
		state = "in_progress"
	case "", "completed", "success", "failure", "failed":
		state = "completed"
	default:
		return errors.New("ci_check_status_invalid")
	}
	for _, pr := range b.PullRequests {
		_, err := tx.Exec(ctx, `WITH publication AS (
  SELECT id FROM delivery_publication_intents WHERE repository_id=$2 AND
   COALESCE((regexp_match(split_part(provider_pr_url,'?',1),'/([0-9]+)/?$'))[1]::numeric, CASE WHEN provider_pr_id ~ '^[0-9]+$' THEN provider_pr_id::numeric END)=$3
   ORDER BY (lower(head_revision)=lower($4)) DESC NULLS LAST,created_at DESC LIMIT 1
  ) INSERT INTO delivery_check_attempts AS current (id,integration_id,repository_id,publication_intent_id,pull_request_number,head_sha,check_name,
    provider_run_id,attempt_number,delivery_id,check_status,conclusion,details_url,provider_created_at,provider_updated_at,completed_at)
  VALUES(gen_random_uuid(),$1,$2,(SELECT id FROM publication),$3,lower($4),$5,$6,$7,$8,$9,lower($10),NULLIF(left($11,1000),''),$12,$13,$14)
  ON CONFLICT(integration_id,repository_id,pull_request_number,head_sha,check_name,provider_run_id,attempt_number) DO UPDATE SET
    publication_intent_id=COALESCE(EXCLUDED.publication_intent_id,current.publication_intent_id),
    delivery_id=EXCLUDED.delivery_id,check_status=EXCLUDED.check_status,conclusion=EXCLUDED.conclusion,details_url=EXCLUDED.details_url,
    provider_created_at=COALESCE(EXCLUDED.provider_created_at,current.provider_created_at),provider_updated_at=COALESCE(EXCLUDED.provider_updated_at,current.provider_updated_at),
    completed_at=COALESCE(EXCLUDED.completed_at,current.completed_at),updated_at=now()
   WHERE (current.provider_updated_at IS NULL OR EXCLUDED.provider_updated_at >= current.provider_updated_at)
    AND (current.check_status<>'completed' OR EXCLUDED.check_status='completed')`, d.Integration, repo, pr, b.Commit, b.CheckName, b.RunID, b.Attempt, d.DeliveryID, state, b.Conclusion, b.BuildURL, b.Created, b.Updated, b.Completed)
		if err != nil {
			return err
		}
		if err := syncCIFailure(ctx, tx, d, repo, pr, b); err != nil {
			return err
		}
	}
	return nil
}
