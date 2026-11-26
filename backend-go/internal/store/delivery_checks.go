package store

import (
	"context"
	"encoding/json"
	"errors"
	"net/url"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/jackc/pgx/v5"
)

type deliveryCheckContext struct {
	ID, Project, Repository, URL, Integration, Provider string
	Head, Observed, PRID, PRURL                         *string
	ObservedAt                                          *time.Time
	Created                                             time.Time
	PR                                                  *int
	Config                                              map[string]any
	Required                                            []string
}

// deliveryCheckContext loads publication lineage and the enabled integration whose repository matches the publication.
func (s *Store) deliveryCheckContext(ctx context.Context, id string) (deliveryCheckContext, error) {
	c := deliveryCheckContext{ID: id, Required: []string{}}
	err := s.pool.QueryRow(ctx, `SELECT p.project_id,p.repository_id,r.url,p.head_revision,p.provider_head_sha,p.provider_head_observed_at,p.provider_pr_id,p.provider_pr_url,p.created_at
 FROM delivery_publication_intents p JOIN repositories r ON r.id=p.repository_id WHERE p.id=$1`, id).Scan(&c.Project, &c.Repository, &c.URL, &c.Head, &c.Observed, &c.ObservedAt, &c.PRID, &c.PRURL, &c.Created)
	if errors.Is(err, pgx.ErrNoRows) {
		return c, ErrNotFound
	}
	if err != nil {
		return c, err
	}
	if c.Head != nil {
		sha := strings.ToLower(*c.Head)
		c.Head = nil
		if sha != "" {
			c.Head = &sha
		}
	}
	number := 0
	if c.PRURL != nil {
		if u, err := url.Parse(*c.PRURL); err == nil {
			parts := strings.Split(strings.Trim(u.Path, "/"), "/")
			number = ciPositiveInt(parts[len(parts)-1])
		}
	}
	if number == 0 && c.PRID != nil {
		number = ciPositiveInt(*c.PRID)
	}
	if number != 0 {
		c.PR = &number
	}
	rows, err := s.pool.Query(ctx, `SELECT id,integration_type,config FROM integrations WHERE project_id=$1 AND enabled IS TRUE AND integration_type IN ('github','github_actions')`, c.Project)
	if err != nil {
		return c, err
	}
	defer rows.Close()
	for rows.Next() {
		var id, provider string
		var raw *string
		if err := rows.Scan(&id, &provider, &raw); err != nil {
			return c, err
		}
		var config map[string]any
		if raw == nil || json.Unmarshal([]byte(*raw), &config) != nil {
			continue
		}
		repo := integrationFirst(config["repo_url"], config["repository"])
		if value, ok := repo.(map[string]any); ok {
			repo = integrationFirst(value["full_name"], value["url"])
		}
		if text, ok := repo.(string); !ok || ciRepositoryKey(text) != ciRepositoryKey(c.URL) {
			continue
		}
		c.Integration, c.Provider, c.Config = id, provider, config
		break
	}
	if err := rows.Err(); err != nil {
		return c, err
	}
	err = deliveryCheckReadRequired(&c)
	return c, err
}

type deliveryRequiredCheck struct {
	Name       string     `json:"name"`
	State      string     `json:"state"`
	Attempt    *int       `json:"attempt_number"`
	Head       *string    `json:"head_sha"`
	Conclusion *string    `json:"conclusion"`
	Details    *string    `json:"details_url"`
	Completed  *time.Time `json:"completed_at"`
}

// SummarizeDeliveryChecks reports required check states for the intended commit and detects a stale provider head.
func (s *Store) SummarizeDeliveryChecks(ctx context.Context, id string) (map[string]any, error) {
	c, err := s.deliveryCheckContext(ctx, id)
	if err != nil {
		return nil, err
	}
	observed := c.Observed
	checks := make([]deliveryRequiredCheck, 0, len(c.Required))
	buckets := map[string][]string{"missing": {}, "pending": {}, "failed": {}, "unknown": {}}
	var updated *time.Time
	if c.PR != nil && c.Integration != "" && observed == nil {
		err = s.pool.QueryRow(ctx, `SELECT head_sha FROM delivery_check_attempts WHERE integration_id=$1 AND repository_id=$2 AND pull_request_number=$3
  ORDER BY COALESCE(provider_updated_at,provider_created_at,created_at) DESC,created_at DESC LIMIT 1`, c.Integration, c.Repository, c.PR).Scan(&observed)
		if err != nil && !errors.Is(err, pgx.ErrNoRows) {
			return nil, err
		}
	}
	if len(c.Required) != 0 && c.Head != nil && c.PR != nil {
		rows, err := s.pool.Query(ctx, `SELECT DISTINCT ON (check_name) check_name,attempt_number,head_sha,check_status,conclusion,details_url,completed_at,provider_updated_at
  FROM delivery_check_attempts WHERE integration_id=$1 AND repository_id=$2 AND pull_request_number=$3 AND head_sha=$4 AND check_name=ANY($5::text[])
  ORDER BY check_name,provider_created_at DESC NULLS LAST,attempt_number DESC,provider_updated_at DESC NULLS LAST,created_at DESC,provider_run_id DESC`, c.Integration, c.Repository, c.PR, c.Head, c.Required)
		if err != nil {
			return nil, err
		}
		defer rows.Close()
		found := make(map[string]deliveryRequiredCheck)
		for rows.Next() {
			var check deliveryRequiredCheck
			var status string
			var at *time.Time
			if err := rows.Scan(&check.Name, &check.Attempt, &check.Head, &status, &check.Conclusion, &check.Details, &check.Completed, &at); err != nil {
				return nil, err
			}
			check.State = deliveryRequiredState(status, check.Conclusion)
			found[check.Name] = check
			if at != nil && (updated == nil || at.After(*updated)) {
				updated = at
			}
		}
		if err := rows.Err(); err != nil {
			return nil, err
		}
		for _, name := range c.Required {
			check, ok := found[name]
			if !ok {
				check = deliveryRequiredCheck{Name: name, State: "missing"}
			}
			checks = append(checks, check)
			if check.State != "passed" {
				buckets[check.State] = append(buckets[check.State], name)
			}
		}
	} else {
		for _, name := range c.Required {
			checks = append(checks, deliveryRequiredCheck{Name: name, State: "missing"})
			buckets["missing"] = append(buckets["missing"], name)
		}
	}
	state := deliveryCheckSummaryState(c, observed, updated, buckets)
	if c.ObservedAt != nil && (updated == nil || c.ObservedAt.After(*updated)) {
		updated = c.ObservedAt
	}
	return map[string]any{"publication_id": id, "repository_id": c.Repository, "pull_request_number": c.PR, "expected_head_sha": c.Head, "observed_head_sha": observed, "state": state, "required_checks": c.Required, "checks": checks, "missing_checks": buckets["missing"], "pending_checks": buckets["pending"], "failed_checks": buckets["failed"], "unknown_checks": buckets["unknown"], "updated_at": updated}, nil
}

func deliveryCheckReadRequired(c *deliveryCheckContext) error {
	if raw, has := c.Config["required_checks"]; has {
		fail := deliveryConflict("CI required_checks 配置无效")
		list, ok := raw.([]any)
		if !ok || len(list) == 0 || len(list) > 100 {
			return fail
		}
		seen := make(map[string]bool)
		for _, entry := range list {
			name := strings.TrimSpace(integrationText(entry))
			if name == "" || utf8.RuneCountInString(name) > 255 || seen[name] {
				return fail
			}
			seen[name] = true
			c.Required = append(c.Required, name)
		}
	}
	return nil
}

func deliveryCheckSummaryState(c deliveryCheckContext, observed *string, updated *time.Time, buckets map[string][]string) string {
	state := "unknown"
	if len(c.Required) != 0 && c.Head != nil && c.PR != nil {
		activity := c.Created
		if updated != nil {
			activity = *updated
		}
		switch {
		case observed != nil && *observed != *c.Head:
			state = "stale"
		case len(buckets["failed"]) != 0:
			state = "failed"
		case len(buckets["unknown"]) != 0:
			state = "unknown"
		case len(buckets["pending"]) != 0:
			state = "pending"
		case len(buckets["missing"]) == 0:
			state = "verified"
		case time.Since(activity) <= 30*time.Minute:
			state = "pending"
		}
	}
	return state
}

func deliveryRequiredState(status string, conclusion *string) string {
	if status != "completed" {
		return "pending"
	}
	if conclusion != nil {
		switch *conclusion {
		case "success":
			return "passed"
		case "failure", "failed", "timed_out", "action_required":
			return "failed"
		}
	}
	return "unknown"
}
