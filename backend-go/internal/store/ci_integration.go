package store

import (
	"context"
	"fmt"
	"slices"
	"strconv"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
)

// CIBuildStatus holds normalized provider build and check-attempt data.
type CIBuildStatus struct {
	Repository   string     `json:"repo"`
	Branch       string     `json:"branch"`
	Status       string     `json:"status"`
	Commit       string     `json:"commit"`
	BuildURL     string     `json:"build_url"`
	Duration     any        `json:"duration"`
	CheckName    string     `json:"check_name"`
	RunID        string     `json:"provider_run_id"`
	Attempt      int        `json:"attempt_number"`
	PullRequests []int      `json:"pull_request_numbers"`
	CheckStatus  string     `json:"check_status"`
	Conclusion   *string    `json:"conclusion"`
	Created      *time.Time `json:"provider_created_at"`
	Updated      *time.Time `json:"provider_updated_at"`
	Completed    *time.Time `json:"completed_at"`
}

// parseCIBuild normalizes provider event fields into a build status for persistence.
func parseCIBuild(d IntegrationDelivery) (CIBuildStatus, error) {
	p := d.Payload
	repository := integrationObject(p["repository"])
	result := CIBuildStatus{Attempt: 1, PullRequests: []int{}}
	if d.Provider == "jenkins" {
		build := integrationObject(p["build"])
		scm := integrationObject(build["scm"])
		result.Repository = integrationText(integrationFirst(scm["url"], repository["url"]))
		result.Branch = integrationText(scm["branch"])
		result.Status = integrationText(integrationFirst(build["status"], build["phase"]))
		result.Commit = integrationText(scm["commit"])
		result.BuildURL = integrationText(integrationFirst(build["full_url"], build["url"]))
		result.Duration = build["duration"]
		return result, nil
	}
	workflow, check := integrationObject(p["workflow_run"]), integrationObject(p["check_run"])
	source := workflow
	if len(source) == 0 {
		source = check
	}
	result.Repository = integrationText(repository["full_name"])
	result.Branch = integrationText(source["head_branch"])
	result.Commit = integrationText(source["head_sha"])
	result.BuildURL = integrationText(source["html_url"])
	result.CheckStatus = strings.ToLower(integrationText(source["status"]))
	result.Status = integrationText(integrationFirst(source["conclusion"], source["status"]))
	if value, ok := source["conclusion"].(string); ok {
		result.Conclusion = &value
	}
	result.CheckName = integrationText(source["name"])
	if id := source["id"]; id != nil {
		result.RunID = fmt.Sprint(id)
	}
	if attempt := ciPositiveInt(workflow["run_attempt"]); attempt > 0 {
		result.Attempt = attempt
	}
	candidates, ok := workflow["pull_requests"].([]any)
	if !ok {
		candidates, ok = integrationObject(check["check_suite"])["pull_requests"].([]any)
	}
	if !ok {
		candidates, _ = check["pull_requests"].([]any)
	}
	for _, candidate := range candidates {
		number := ciPositiveInt(integrationObject(candidate)["number"])
		if number > 0 && !slices.Contains(result.PullRequests, number) {
			result.PullRequests = append(result.PullRequests, number)
		}
	}
	slices.Sort(result.PullRequests)
	for key, dest := range map[string]**time.Time{"created_at": &result.Created, "updated_at": &result.Updated, "completed_at": &result.Completed} {
		if value := integrationText(source[key]); value != "" {
			parsed, err := time.Parse(time.RFC3339Nano, value)
			if err != nil {
				return result, err
			}
			utc := parsed.UTC()
			*dest = &utc
		}
	}
	if result.Completed == nil && result.CheckStatus == "completed" {
		result.Completed = result.Updated
	}
	return result, nil
}

func ciPositiveInt(value any) int {
	if number, ok := value.(float64); ok {
		if number > 0 && number <= float64(1<<31-1) && number == float64(int(number)) {
			return int(number)
		}
		return 0
	}
	number, err := strconv.ParseInt(fmt.Sprint(value), 10, 32)
	if err != nil || number <= 0 {
		return 0
	}
	return int(number)
}

// ProcessCIBuild stores the provider build event and applies associated CI state changes in the same transaction.
func ProcessCIBuild(ctx context.Context, tx pgx.Tx, d IntegrationDelivery) error {
	build, err := parseCIBuild(d)
	if err != nil {
		return err
	}
	external := build.RunID
	if external == "" {
		external = build.Commit
	}
	if err := RecordIntegrationEvent(ctx, tx, d.Integration, "build_completed", external, build, build, true); err != nil {
		return err
	}
	if (d.Event == "workflow_run" || d.Event == "check_run") && build.CheckName != "" && len(build.PullRequests) != 0 {
		return recordDeliveryCIChecks(ctx, tx, d, build)
	}
	return nil
}
