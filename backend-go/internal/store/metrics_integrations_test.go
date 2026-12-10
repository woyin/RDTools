package store

// metricIntegrationGitSummary is pure aggregation, so these tests need no database.

import (
	"math"
	"reflect"
	"testing"
	"time"
)

func metricIntegrationTestEvent(integration, kind, external string, stamp time.Time, payload map[string]any) metricIntegrationEvent {
	if payload == nil {
		payload = map[string]any{}
	}
	return metricIntegrationEvent{integration: integration, kind: kind, external: external, payload: payload, stamp: stamp}
}

func metricIntegrationTestFloat(t *testing.T, value any, want float64) {
	t.Helper()
	got, ok := value.(float64)
	if !ok {
		t.Fatalf("value is %T, want float64", value)
	}
	if math.Abs(got-want) > 1e-9 {
		t.Fatalf("value = %v, want %v", got, want)
	}
}

func TestMetricIntegrationGitSummaryAggregatesEvents(t *testing.T) {
	base := time.Date(2024, 3, 4, 9, 0, 0, 0, time.UTC)
	events := []metricIntegrationEvent{
		metricIntegrationTestEvent("github", "pull_request", "11", base, map[string]any{"action": "opened", "pr_number": float64(11)}),
		metricIntegrationTestEvent("github", "pull_request", "12", base.Add(time.Hour), map[string]any{"action": "edited"}),
		metricIntegrationTestEvent("gitlab", "pull_request", "13", base, map[string]any{"action": "reopened"}),
		metricIntegrationTestEvent("github", "pull_request", "14", base.Add(30*time.Minute), map[string]any{"action": "opened"}),
		metricIntegrationTestEvent("github", "pull_request_merge", "11", base.Add(4*time.Hour), nil),
		metricIntegrationTestEvent("github", "pull_request_merge", "12", base.Add(5*time.Hour), nil),
		metricIntegrationTestEvent("gitlab", "pull_request_merge", "13", base.Add(10*time.Hour), nil),
		metricIntegrationTestEvent("jenkins", "push", "", base, map[string]any{"commits": []any{"a", "b"}}),
		metricIntegrationTestEvent("github", "push", "", base.Add(2*time.Hour), map[string]any{"commits": []any{
			"原始文本",
			map[string]any{"author": "alice"},
			map[string]any{"author": map[string]any{"name": "bob"}},
			map[string]any{"author": ""},
			map[string]any{"author": map[string]any{"name": ""}},
		}}),
	}
	out := map[string]any{}
	metricIntegrationGitSummary(out, events, 10, true)

	if want := map[string]any{"opened": 4, "merged": 3, "merge_rate_pct": 75.0}; !reflect.DeepEqual(out["pull_requests"], want) {
		t.Fatalf("pull_requests = %v, want %v", out["pull_requests"], want)
	}
	review := out["code_review"].(map[string]any)
	if review["review_count"] != 2 || review["open_prs"] != 1 {
		t.Fatalf("code_review counts = %v", review)
	}
	metricIntegrationTestFloat(t, review["avg_review_hours"], 7)
	metricIntegrationTestFloat(t, review["median_review_hours"], 7)
	metricIntegrationTestFloat(t, review["p95_review_hours"], 9.7)
	if review["summary"].(map[string]any)["count"] != 2 {
		t.Fatalf("code_review summary = %v", review["summary"])
	}
	commits := out["commits"].(map[string]any)
	if commits["total_commits"] != 5 || commits["unique_contributors"] != 3 {
		t.Fatalf("commits = %v", commits)
	}
	metricIntegrationTestFloat(t, commits["avg_daily_commits"], 0.5)
	if want := map[string]int{"alice": 1, "bob": 1, "unknown": 2}; !reflect.DeepEqual(commits["by_author"], want) {
		t.Fatalf("by_author = %v, want %v", commits["by_author"], want)
	}
	if want := []map[string]any{{"date": "2024-03-04", "count": 5}}; !reflect.DeepEqual(commits["daily"], want) {
		t.Fatalf("daily = %v, want %v", commits["daily"], want)
	}
}

func TestMetricIntegrationGitSummaryUsesPayloadPullRequestNumber(t *testing.T) {
	base := time.Date(2024, 3, 4, 9, 0, 0, 0, time.UTC)
	events := []metricIntegrationEvent{
		metricIntegrationTestEvent("github", "pull_request", "", base, map[string]any{"action": "opened", "pr_number": float64(7)}),
		metricIntegrationTestEvent("github", "pull_request_merge", "", base.Add(90*time.Minute), map[string]any{"pr_number": float64(7)}),
	}
	out := map[string]any{}
	metricIntegrationGitSummary(out, events, 7, true)

	review := out["code_review"].(map[string]any)
	if review["review_count"] != 1 || review["open_prs"] != 0 {
		t.Fatalf("code_review = %v, want one paired review and no open pull request", review)
	}
	metricIntegrationTestFloat(t, review["avg_review_hours"], 1.5)
	if got := out["commits"].(map[string]any)["total_commits"]; got != 0 {
		t.Fatalf("total_commits = %v, want 0", got)
	}
}

func TestMetricIntegrationGitSummaryPairsOnlyInQueryOrder(t *testing.T) {
	base := time.Date(2024, 3, 4, 9, 0, 0, 0, time.UTC)
	events := []metricIntegrationEvent{
		metricIntegrationTestEvent("github", "pull_request", "7", base, map[string]any{"action": "opened"}),
		metricIntegrationTestEvent("github", "pull_request_merge", "7", base.Add(2*time.Hour), nil),
		metricIntegrationTestEvent("github", "pull_request_merge", "7", base.Add(3*time.Hour), nil),
		metricIntegrationTestEvent("github", "pull_request", "8", base, map[string]any{"action": "closed"}),
		metricIntegrationTestEvent("github", "pull_request_merge", "8", base.Add(6*time.Hour), nil),
		metricIntegrationTestEvent("github", "push", "", base, map[string]any{"commits": "不是列表"}),
	}
	out := map[string]any{}
	metricIntegrationGitSummary(out, events, 14, true)

	review := out["code_review"].(map[string]any)
	if review["review_count"] != 1 || review["open_prs"] != 0 {
		t.Fatalf("code_review = %v, want one paired review", review)
	}
	if metrics := review["summary"].(map[string]any); metrics["count"] != 1 {
		t.Fatalf("review summary = %v", metrics)
	}
	if want := map[string]any{"opened": 2, "merged": 3, "merge_rate_pct": 150.0}; !reflect.DeepEqual(out["pull_requests"], want) {
		t.Fatalf("pull_requests = %v, want %v", out["pull_requests"], want)
	}
	if got := out["commits"].(map[string]any)["total_commits"]; got != 0 {
		t.Fatalf("total_commits = %v, want 0 for a non-list commits payload", got)
	}
}

func TestMetricIntegrationGitSummaryAddsCommitsOfMultiplePushes(t *testing.T) {
	base := time.Date(2024, 3, 4, 9, 0, 0, 0, time.UTC)
	events := []metricIntegrationEvent{
		metricIntegrationTestEvent("github", "push", "", base, map[string]any{"commits": []any{"a", "b"}}),
		metricIntegrationTestEvent("gitlab", "push", "", base.Add(time.Hour), map[string]any{"commits": []any{"c", "d", "e"}}),
	}
	out := map[string]any{}
	metricIntegrationGitSummary(out, events, 3, true)

	commits := out["commits"].(map[string]any)
	metricIntegrationTestFloat(t, commits["avg_daily_commits"], 1.7)
	if commits["total_commits"] != 5 {
		t.Fatalf("total_commits = %v, want the two pushes added", commits["total_commits"])
	}
	if want := []map[string]any{{"date": "2024-03-04", "count": 5}}; !reflect.DeepEqual(commits["daily"], want) {
		t.Fatalf("daily = %v, want %v", commits["daily"], want)
	}
}

func TestMetricIntegrationGitSummaryIgnoresPullRequestWithoutKey(t *testing.T) {
	base := time.Date(2024, 3, 4, 9, 0, 0, 0, time.UTC)
	events := []metricIntegrationEvent{
		metricIntegrationTestEvent("github", "pull_request", "", base, map[string]any{"action": "opened"}),
		metricIntegrationTestEvent("github", "pull_request", "", base.Add(time.Minute), map[string]any{"action": "reopened"}),
		metricIntegrationTestEvent("github", "pull_request_merge", "9", base.Add(time.Hour), nil),
		metricIntegrationTestEvent("github", "pull_request_merge", "", base.Add(2*time.Hour), nil),
	}
	out := map[string]any{}
	metricIntegrationGitSummary(out, events, 10, true)

	review := out["code_review"].(map[string]any)
	if review["review_count"] != 0 || review["open_prs"] != 0 {
		t.Fatalf("code_review = %v, want no paired review and no open pull request", review)
	}
	if want := map[string]any{"opened": 2, "merged": 2, "merge_rate_pct": 100.0}; !reflect.DeepEqual(out["pull_requests"], want) {
		t.Fatalf("pull_requests = %v, want %v", out["pull_requests"], want)
	}
}

func TestMetricIntegrationGitSummaryWithoutGitIntegration(t *testing.T) {
	base := time.Date(2024, 3, 4, 9, 0, 0, 0, time.UTC)
	events := []metricIntegrationEvent{
		metricIntegrationTestEvent("github", "pull_request", "11", base, map[string]any{"action": "opened"}),
		metricIntegrationTestEvent("github", "push", "", base, map[string]any{"commits": []any{"a"}}),
	}
	out := map[string]any{}
	metricIntegrationGitSummary(out, events, 10, false)

	if want := map[string]any{"avg_review_hours": nil, "review_count": 0, "summary": nil}; !reflect.DeepEqual(out["code_review"], want) {
		t.Fatalf("code_review = %v, want %v", out["code_review"], want)
	}
	if want := map[string]any{"total_commits": 0, "daily": []any{}, "by_author": map[string]int{}}; !reflect.DeepEqual(out["commits"], want) {
		t.Fatalf("commits = %v, want %v", out["commits"], want)
	}
	if want := map[string]any{"opened": 0, "merged": 0, "open": 0, "merge_rate_pct": 0}; !reflect.DeepEqual(out["pull_requests"], want) {
		t.Fatalf("pull_requests = %v, want %v", out["pull_requests"], want)
	}
}

func TestMetricIntegrationGitSummaryWithoutEvents(t *testing.T) {
	out := map[string]any{}
	metricIntegrationGitSummary(out, nil, 30, true)

	if want := map[string]any{"opened": 0, "merged": 0, "merge_rate_pct": 0.0}; !reflect.DeepEqual(out["pull_requests"], want) {
		t.Fatalf("pull_requests = %v, want %v", out["pull_requests"], want)
	}
	commits := out["commits"].(map[string]any)
	if commits["total_commits"] != 0 || len(commits["by_author"].(map[string]int)) != 0 || len(commits["daily"].([]map[string]any)) != 0 {
		t.Fatalf("commits = %v, want an empty summary", commits)
	}
	review := out["code_review"].(map[string]any)
	if review["review_count"] != 0 || review["open_prs"] != 0 {
		t.Fatalf("code_review = %v, want empty counts", review)
	}
}
