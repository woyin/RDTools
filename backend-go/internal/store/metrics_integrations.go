package store

import (
	"context"
	"encoding/json"
	"fmt"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"math"
	"sort"
	"strings"
	"time"
)

func metricDaily(counts map[string]int) []map[string]any {
	keys := []string{}
	for k := range counts {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	out := []map[string]any{}
	for _, k := range keys {
		out = append(out, map[string]any{"date": k, "count": counts[k]})
	}
	return out
}

// MetricIntegrations checks project view permission and aggregates repository or CI events for the requested period.
func (s *Store) MetricIntegrations(ctx context.Context, p authz.Principal, id, kind string, days int) (map[string]any, error) {
	if err := authz.CanViewProject(ctx, s.pool, p, &id); err != nil {
		return nil, err
	}
	cutoff := time.Now().AddDate(0, 0, -days)
	rows, err := s.pool.Query(ctx, `SELECT i.integration_type,e.event_type,e.external_id,e.payload,e.created_at FROM integrations i LEFT JOIN integration_events e ON e.integration_id=i.id AND e.created_at >=$2 WHERE i.project_id=$1::uuid AND i.enabled=true ORDER BY e.created_at`, id, cutoff)
	if err != nil {
		return nil, err
	}
	events := []metricIntegrationEvent{}
	git, ci := false, false
	for rows.Next() {
		var integration string
		var eventType, external, payload *string
		var stamp *time.Time
		if err := rows.Scan(&integration, &eventType, &external, &payload, &stamp); err != nil {
			rows.Close()
			return nil, err
		}
		if integration == "github" || integration == "gitlab" {
			git = true
		}
		if integration == "jenkins" || integration == "github_actions" {
			ci = true
		}
		if eventType == nil {
			continue
		}
		v := metricIntegrationEvent{integration: integration, kind: *eventType, payload: map[string]any{}, stamp: *stamp}
		if external != nil {
			v.external = *external
		}
		if payload != nil {
			_ = json.Unmarshal([]byte(*payload), &v.payload)
		}
		events = append(events, v)
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return nil, err
	}
	out := map[string]any{"project_id": id, "period_days": days}
	if kind == "git-metrics" {
		metricIntegrationGitSummary(out, events, days, git)
		return out, nil
	}
	deploy := metricIntegrationBuildSummary(out, events, ci)
	var releases int
	if err := s.pool.QueryRow(ctx, `SELECT count(*) FROM releases WHERE project_id=$1::uuid AND created_at >=$2`, id, cutoff).Scan(&releases); err != nil {
		return nil, err
	}
	deployments := releases
	if deploy > deployments {
		deployments = deploy
	}
	perDay := math.Round(float64(deployments)/float64(days)*100) / 100
	out["deployments"] = map[string]any{"total_deployments": deployments, "from_releases": releases, "from_events": deploy, "per_day": perDay, "per_week": math.Round(perDay*70) / 10}
	return out, nil
}

type metricIntegrationEvent struct {
	integration, kind, external string
	payload                     map[string]any
	stamp                       time.Time
}

// metricIntegrationGitSummary pairs pull request events in query order and counts commits by author and day.
func metricIntegrationGitSummary(out map[string]any, events []metricIntegrationEvent, days int, git bool) {
	opened, merged, commits := 0, 0, 0
	prs := map[string]time.Time{}
	durations := []float64{}
	daily, authors := map[string]int{}, map[string]int{}
	for _, e := range events {
		if e.integration != "github" && e.integration != "gitlab" {
			continue
		}
		pr := metricIntegrationPullRequestKey(e)
		switch e.kind {
		case "pull_request":
			opened++
			if (e.payload["action"] == "opened" || e.payload["action"] == "reopened") && pr != "" {
				prs[pr] = e.stamp
			}
		case "pull_request_merge":
			merged++
			if start, ok := prs[pr]; ok {
				durations = append(durations, e.stamp.Sub(start).Hours())
				delete(prs, pr)
			}
		case "push":
			commits += metricIntegrationPushStats(e, daily, authors)
		}
	}
	summary := metricsSummary(durations)
	out["code_review"] = map[string]any{"avg_review_hours": summary["avg"], "median_review_hours": summary["p50"], "p95_review_hours": summary["p95"], "review_count": len(durations), "open_prs": len(prs), "summary": summary}
	out["commits"] = map[string]any{"total_commits": commits, "avg_daily_commits": math.Round(float64(commits)/float64(days)*10) / 10, "daily": metricDaily(daily), "by_author": authors, "unique_contributors": len(authors)}
	rate := 0.0
	if opened > 0 {
		rate = math.Round(float64(merged)/float64(opened)*1000) / 10
	}
	out["pull_requests"] = map[string]any{"opened": opened, "merged": merged, "merge_rate_pct": rate}
	if !git {
		out["code_review"] = map[string]any{"avg_review_hours": nil, "review_count": 0, "summary": nil}
		out["commits"] = map[string]any{"total_commits": 0, "daily": []any{}, "by_author": map[string]int{}}
		out["pull_requests"] = map[string]any{"opened": 0, "merged": 0, "open": 0, "merge_rate_pct": 0}
	}
}

// metricIntegrationPullRequestKey prefers the payload pull request number over the external id.
func metricIntegrationPullRequestKey(e metricIntegrationEvent) string {
	if v, ok := e.payload["pr_number"]; ok && v != nil {
		return fmt.Sprint(v)
	}
	return e.external
}

// metricIntegrationPushStats records the commits of one push event and returns how many it counted.
func metricIntegrationPushStats(e metricIntegrationEvent, daily, authors map[string]int) int {
	entries, ok := e.payload["commits"].([]any)
	if !ok {
		return 0
	}
	daily[e.stamp.Format("2006-01-02")] += len(entries)
	for _, raw := range entries {
		entry, ok := raw.(map[string]any)
		if !ok {
			continue
		}
		authors[metricIntegrationCommitAuthor(entry)]++
	}
	return len(entries)
}

// metricIntegrationCommitAuthor reads the commit author name and falls back to unknown.
func metricIntegrationCommitAuthor(entry map[string]any) string {
	switch a := entry["author"].(type) {
	case string:
		if a != "" {
			return a
		}
	case map[string]any:
		if name, ok := a["name"].(string); ok && name != "" {
			return name
		}
	}
	return "unknown"
}

func metricIntegrationBuildSummary(out map[string]any, events []metricIntegrationEvent, ci bool) int {
	starts := map[string]time.Time{}
	durations := []float64{}
	daily := map[string]int{}
	total, succeeded, failed, deploy := 0, 0, 0, 0
	for _, e := range events {
		if e.kind == "custom" {
			raw, _ := json.Marshal(e.payload)
			if strings.Contains(string(raw), "deploy") {
				deploy++
			}
		}
		if e.integration != "jenkins" && e.integration != "github_actions" {
			continue
		}
		build := e.external
		if build == "" && e.payload["build_id"] != nil {
			build = fmt.Sprint(e.payload["build_id"])
		}
		if e.kind == "build_started" && build != "" {
			starts[build] = e.stamp
		}
		if e.kind == "build_completed" {
			total++
			daily[e.stamp.Format("2006-01-02")]++
			status, _ := e.payload["status"].(string)
			switch strings.ToLower(status) {
			case "success", "successful", "passed":
				succeeded++
			default:
				failed++
			}
			if start, ok := starts[build]; ok {
				durations = append(durations, e.stamp.Sub(start).Minutes())
				delete(starts, build)
			}
		}
	}
	summary := metricsSummary(durations)
	var rate any
	if total > 0 {
		rate = math.Round(float64(succeeded)/float64(total)*1000) / 10
	}
	out["builds"] = map[string]any{"total_builds": total, "succeeded": succeeded, "failed": failed, "success_rate_pct": rate, "avg_duration_minutes": summary["avg"], "median_duration_minutes": summary["p50"], "p95_duration_minutes": summary["p95"], "running_builds": len(starts), "daily": metricDaily(daily), "summary": summary}
	if !ci {
		out["builds"] = map[string]any{"total_builds": 0, "success_rate_pct": nil, "avg_duration_minutes": nil, "daily": []any{}, "summary": nil}
	}
	return deploy
}
