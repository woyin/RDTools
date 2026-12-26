package store

import (
	"context"
	"encoding/json"
	"errors"
	"net/url"
	"strconv"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
)

const (
	deliveryProofSectionLimit  = 100
	deliveryProofCoverageLimit = 500
	deliveryProofStatusUnknown = "unknown"
	deliveryProofStatusMissing = "missing"
	deliveryProofStatusStale   = "stale"
	deliveryProofStatusPassed  = "passed"
	deliveryProofStatusFailed  = "failed"
	deliveryProofStatusPending = "pending"
)

// DeliveryProof is the read-only E13 delivery proof projection derived from
// explicitly linked CI, test, coverage, release, and artifact records.
type DeliveryProof struct {
	WorkItemID   string                 `json:"work_item_id"`
	ProjectID    string                 `json:"project_id"`
	GeneratedAt  time.Time              `json:"generated_at"`
	Status       string                 `json:"status"`
	TargetCommit *string                `json:"target_commit"`
	CI           DeliveryProofCI        `json:"ci"`
	Tests        DeliveryProofTests     `json:"tests"`
	Coverage     DeliveryProofCoverage  `json:"coverage"`
	Release      DeliveryProofRelease   `json:"release"`
	Artifacts    DeliveryProofArtifacts `json:"artifacts"`
	Missing      []string               `json:"missing"`
}

// DeliveryProofCI summarizes CI evidence tied to the item's linked commits or PR.
type DeliveryProofCI struct {
	Status       string               `json:"status"`
	TargetCommit *string              `json:"target_commit"`
	Checks       []DeliveryProofCheck `json:"checks"`
}

// DeliveryProofCheck is one deduplicated, traceable CI check row.
type DeliveryProofCheck struct {
	ID             string     `json:"id"`
	Source         string     `json:"source"`
	IntegrationID  string     `json:"integration_id"`
	RepositoryID   *string    `json:"repository_id"`
	PullRequestNum *int       `json:"pull_request_number"`
	CommitSHA      string     `json:"commit_sha"`
	CheckName      string     `json:"check_name"`
	Status         string     `json:"status"`
	Conclusion     *string    `json:"conclusion"`
	DetailsURL     *string    `json:"details_url"`
	ProviderRunID  *string    `json:"provider_run_id"`
	AttemptNumber  *int64     `json:"attempt_number"`
	CompletedAt    *time.Time `json:"completed_at"`
	UpdatedAt      time.Time  `json:"updated_at"`
	State          string     `json:"state"`
	Stale          bool       `json:"stale"`
}

// DeliveryProofTests summarizes test runs and results directly linked to the item.
type DeliveryProofTests struct {
	Status  string                    `json:"status"`
	Runs    []DeliveryProofTestRun    `json:"runs"`
	Results []DeliveryProofTestResult `json:"results"`
}

// DeliveryProofTestRun is a safe test-run projection without free-form summary text.
type DeliveryProofTestRun struct {
	ID          string     `json:"id"`
	Name        string     `json:"name"`
	Status      string     `json:"status"`
	StartedAt   *time.Time `json:"started_at"`
	CompletedAt *time.Time `json:"completed_at"`
	UpdatedAt   time.Time  `json:"updated_at"`
}

// DeliveryProofTestResult is a safe test-result projection without free-form output text.
type DeliveryProofTestResult struct {
	ID         string     `json:"id"`
	RunID      string     `json:"run_id"`
	WorkItemID *string    `json:"work_item_id"`
	Status     string     `json:"status"`
	ExecutedAt *time.Time `json:"executed_at"`
	UpdatedAt  time.Time  `json:"updated_at"`
}

// DeliveryProofCoverage reports structured acceptance-item coverage only; it is
// never inferred from untrusted summary or note text.
type DeliveryProofCoverage struct {
	Status      string   `json:"status"`
	Total       int      `json:"total"`
	Covered     int      `json:"covered"`
	MissingIDs  []string `json:"missing_ids"`
	TestCaseIDs []string `json:"test_case_ids"`
}

// DeliveryProofRelease summarizes releases explicitly linked to the item.
type DeliveryProofRelease struct {
	Status  string                       `json:"status"`
	Records []DeliveryProofReleaseRecord `json:"records"`
}

// DeliveryProofReleaseRecord is one deduplicated release linkage.
type DeliveryProofReleaseRecord struct {
	ID               string     `json:"id"`
	Name             string     `json:"name"`
	Version          string     `json:"version"`
	Status           string     `json:"status"`
	ReleaseItemID    string     `json:"release_item_id"`
	ReleaseItemState string     `json:"release_item_status"`
	ReleasedAt       *time.Time `json:"released_at"`
	TargetDate       *time.Time `json:"target_date"`
	UpdatedAt        time.Time  `json:"updated_at"`
}

// DeliveryProofArtifacts summarizes delivery artifacts and publication proofs.
type DeliveryProofArtifacts struct {
	Status string                  `json:"status"`
	Items  []DeliveryProofArtifact `json:"items"`
}

// DeliveryProofArtifact is one artifact linked to the item directly or through its run.
type DeliveryProofArtifact struct {
	ID           string                     `json:"id"`
	Kind         string                     `json:"kind"`
	SHA256       string                     `json:"sha256"`
	SizeBytes    int                        `json:"size_bytes"`
	TrustSource  string                     `json:"trust_source"`
	RepositoryID *string                    `json:"repository_id"`
	RunID        *string                    `json:"run_id"`
	WorkItemID   *string                    `json:"work_item_id"`
	BaseRevision *string                    `json:"base_revision"`
	HeadRevision *string                    `json:"head_revision"`
	TargetTree   *string                    `json:"target_tree"`
	CreatedAt    time.Time                  `json:"created_at"`
	UpdatedAt    time.Time                  `json:"updated_at"`
	State        string                     `json:"state"`
	Publications []DeliveryProofPublication `json:"publications"`
}

// DeliveryProofPublication is one safe publication-intent projection.
type DeliveryProofPublication struct {
	ID            string    `json:"id"`
	ArtifactID    string    `json:"artifact_id"`
	RepositoryID  string    `json:"repository_id"`
	Status        string    `json:"status"`
	Provider      string    `json:"provider"`
	TargetBranch  string    `json:"target_branch"`
	ProviderPRURL *string   `json:"provider_pr_url"`
	ErrorCode     *string   `json:"error_code"`
	CreatedAt     time.Time `json:"created_at"`
	UpdatedAt     time.Time `json:"updated_at"`
}

// newDeliveryProof returns an unknown, empty delivery proof for one item.
func newDeliveryProof(workItemID, projectID string, now time.Time) DeliveryProof {
	return DeliveryProof{
		WorkItemID:  workItemID,
		ProjectID:   projectID,
		GeneratedAt: now,
		Status:      deliveryProofStatusUnknown,
		CI:          DeliveryProofCI{Status: deliveryProofStatusUnknown, Checks: []DeliveryProofCheck{}},
		Tests:       DeliveryProofTests{Status: deliveryProofStatusUnknown, Runs: []DeliveryProofTestRun{}, Results: []DeliveryProofTestResult{}},
		Coverage:    DeliveryProofCoverage{Status: deliveryProofStatusUnknown, MissingIDs: []string{}, TestCaseIDs: []string{}},
		Release:     DeliveryProofRelease{Status: deliveryProofStatusUnknown, Records: []DeliveryProofReleaseRecord{}},
		Artifacts:   DeliveryProofArtifacts{Status: deliveryProofStatusUnknown, Items: []DeliveryProofArtifact{}},
		Missing:     []string{},
	}
}

// buildDeliveryProof assembles the E13 projection from already-read evidence
// plus bounded read-only coverage, release, and artifact queries.
func (s *Store) buildDeliveryProof(ctx context.Context, workItemID, projectID string, payload CodingEvidencePayload) (DeliveryProof, error) {
	proof := newDeliveryProof(workItemID, projectID, payload.GeneratedAt)
	if strings.TrimSpace(projectID) == "" {
		proof.Missing = deliveryProofMissing(proof)
		return proof, nil
	}
	proof.TargetCommit = deliveryProofTargetCommit(payload.Commits)
	proof.CI = deliveryProofCI(payload.CIChecks, proof.TargetCommit, len(payload.PullRequests) > 0)
	proof.Tests = deliveryProofTests(payload.TestRuns, payload.TestResults)
	coverage, err := s.deliveryProofCoverage(ctx, workItemID, projectID)
	if err != nil {
		return proof, err
	}
	proof.Coverage = coverage
	release, err := s.deliveryProofReleases(ctx, workItemID, projectID)
	if err != nil {
		return proof, err
	}
	proof.Release = release
	artifacts, err := s.deliveryProofArtifacts(ctx, workItemID, projectID)
	if err != nil {
		return proof, err
	}
	proof.Artifacts = artifacts
	proof.Status = deliveryProofOverall(proof)
	proof.Missing = deliveryProofMissing(proof)
	return proof, nil
}

// deliveryProofTargetCommit returns the latest linked commit SHA as the target.
func deliveryProofTargetCommit(commits []CodingEvidenceLink) *string {
	for _, commit := range commits {
		sha := strings.ToLower(strings.TrimSpace(commit.ExternalID))
		if sha != "" {
			return &sha
		}
	}
	return nil
}

// deliveryProofCI deduplicates CI attempts/events and classifies current vs stale checks.
func deliveryProofCI(checks []CodingEvidenceCI, target *string, hasPR bool) DeliveryProofCI {
	out := DeliveryProofCI{Status: deliveryProofStatusUnknown, TargetCommit: target, Checks: []DeliveryProofCheck{}}
	seen := map[string]bool{}
	attemptRuns := map[string]bool{}
	for _, check := range checks {
		if check.Source == "integration_event" {
			continue
		}
		key := deliveryProofCIKey(check, true)
		if seen[key] {
			continue
		}
		seen[key] = true
		if check.ProviderRunID != nil && strings.TrimSpace(*check.ProviderRunID) != "" {
			attemptRuns[deliveryProofCIRunKey(check)] = true
		}
		out.Checks = append(out.Checks, deliveryProofCheck(check, target))
	}
	for _, check := range checks {
		if check.Source != "integration_event" {
			continue
		}
		if check.ProviderRunID != nil && strings.TrimSpace(*check.ProviderRunID) != "" && attemptRuns[deliveryProofCIRunKey(check)] {
			continue
		}
		key := deliveryProofCIKey(check, false)
		if seen[key] {
			continue
		}
		seen[key] = true
		out.Checks = append(out.Checks, deliveryProofCheck(check, target))
	}
	out.Status = deliveryProofCIStatus(out.Checks, target, hasPR)
	return out
}

// deliveryProofCIKey builds a stable dedupe key across attempt and event sources.
func deliveryProofCIKey(check CodingEvidenceCI, withAttempt bool) string {
	commit := strings.ToLower(strings.TrimSpace(check.CommitSHA))
	name := strings.ToLower(strings.TrimSpace(check.CheckName))
	run := ""
	if check.ProviderRunID != nil {
		run = strings.TrimSpace(*check.ProviderRunID)
	}
	attempt := ""
	if withAttempt && check.AttemptNumber != nil {
		attempt = strconv.FormatInt(*check.AttemptNumber, 10)
	}
	if run == "" && attempt == "" {
		return commit + "|" + name + "|id:" + check.ID
	}
	return commit + "|" + name + "|run:" + run + "|attempt:" + attempt
}

// deliveryProofCIRunKey identifies the same provider run across event sources.
func deliveryProofCIRunKey(check CodingEvidenceCI) string {
	run := ""
	if check.ProviderRunID != nil {
		run = strings.TrimSpace(*check.ProviderRunID)
	}
	return strings.ToLower(strings.TrimSpace(check.CommitSHA)) + "|" + strings.ToLower(strings.TrimSpace(check.CheckName)) + "|" + run
}

// deliveryProofCheck projects one CI row with state and stale classification.
func deliveryProofCheck(check CodingEvidenceCI, target *string) DeliveryProofCheck {
	sha := strings.ToLower(strings.TrimSpace(check.CommitSHA))
	stale := target != nil && sha != "" && sha != *target
	row := DeliveryProofCheck{
		ID:             check.ID,
		Source:         check.Source,
		IntegrationID:  check.IntegrationID,
		RepositoryID:   check.RepositoryID,
		PullRequestNum: check.PullRequestNum,
		CommitSHA:      sha,
		CheckName:      check.CheckName,
		Status:         check.Status,
		Conclusion:     check.Conclusion,
		DetailsURL:     deliveryProofSafeURL(check.DetailsURL),
		ProviderRunID:  check.ProviderRunID,
		AttemptNumber:  check.AttemptNumber,
		CompletedAt:    check.CompletedAt,
		UpdatedAt:      check.UpdatedAt,
		State:          deliveryProofCheckState(check.Status, check.Conclusion),
		Stale:          stale,
	}
	if stale {
		row.State = deliveryProofStatusStale
	}
	return row
}

// deliveryProofCheckState maps raw CI status/conclusion values to proof states.
func deliveryProofCheckState(status string, conclusion *string) string {
	normalized := strings.ToLower(strings.TrimSpace(status))
	if normalized == "completed" || normalized == "complete" || normalized == "finished" || normalized == "done" {
		if conclusion == nil {
			return deliveryProofStatusUnknown
		}
		return deliveryProofMapCheckValue(*conclusion)
	}
	return deliveryProofMapCheckValue(normalized)
}

// deliveryProofMapCheckValue maps a single CI state token to a proof state.
func deliveryProofMapCheckValue(value string) string {
	switch strings.ToLower(strings.TrimSpace(value)) {
	case "success", "succeeded", "successful", "passed", "pass", "ok":
		return deliveryProofStatusPassed
	case "failure", "failed", "error", "timed_out", "timeout", "cancelled", "canceled", "action_required", "blocked":
		return deliveryProofStatusFailed
	case "in_progress", "queued", "pending", "waiting", "requested", "running", "started":
		return deliveryProofStatusPending
	default:
		return deliveryProofStatusUnknown
	}
}

// deliveryProofCIStatus aggregates current checks while keeping stale evidence separate.
func deliveryProofCIStatus(checks []DeliveryProofCheck, target *string, hasPR bool) string {
	if len(checks) == 0 {
		if target != nil || hasPR {
			return deliveryProofStatusMissing
		}
		return deliveryProofStatusUnknown
	}
	hasCurrent, anyFailed, anyPending, anyUnknown := false, false, false, false
	for _, check := range checks {
		if check.Stale {
			continue
		}
		hasCurrent = true
		switch check.State {
		case deliveryProofStatusFailed:
			anyFailed = true
		case deliveryProofStatusPending:
			anyPending = true
		case deliveryProofStatusPassed:
		default:
			anyUnknown = true
		}
	}
	if !hasCurrent {
		return deliveryProofStatusStale
	}
	if anyFailed {
		return deliveryProofStatusFailed
	}
	if anyPending {
		return deliveryProofStatusPending
	}
	if anyUnknown {
		return deliveryProofStatusUnknown
	}
	return deliveryProofStatusPassed
}

// deliveryProofTests deduplicates and classifies test runs/results without leaking text fields.
func deliveryProofTests(runs []CodingEvidenceTestRun, results []CodingEvidenceTestResult) DeliveryProofTests {
	out := DeliveryProofTests{Status: deliveryProofStatusUnknown, Runs: []DeliveryProofTestRun{}, Results: []DeliveryProofTestResult{}}
	seenRuns := map[string]bool{}
	for _, run := range runs {
		if seenRuns[run.ID] {
			continue
		}
		seenRuns[run.ID] = true
		out.Runs = append(out.Runs, DeliveryProofTestRun{ID: run.ID, Name: run.Name, Status: run.Status, StartedAt: run.StartedAt, CompletedAt: run.CompletedAt, UpdatedAt: run.UpdatedAt})
	}
	seenResults := map[string]bool{}
	for _, result := range results {
		if seenResults[result.ID] {
			continue
		}
		seenResults[result.ID] = true
		out.Results = append(out.Results, DeliveryProofTestResult{ID: result.ID, RunID: result.RunID, WorkItemID: result.WorkItemID, Status: result.Status, ExecutedAt: result.ExecutedAt, UpdatedAt: result.UpdatedAt})
	}
	out.Status = deliveryProofTestStatus(out.Runs, out.Results)
	return out
}

// deliveryProofTestStatus derives a proof state from test runs and results.
func deliveryProofTestStatus(runs []DeliveryProofTestRun, results []DeliveryProofTestResult) string {
	if len(runs) == 0 && len(results) == 0 {
		return deliveryProofStatusUnknown
	}
	if len(results) == 0 {
		return deliveryProofRunOnlyStatus(runs)
	}
	failed, pending, unknown := false, false, false
	for _, result := range results {
		switch deliveryProofMapTestValue(result.Status) {
		case deliveryProofStatusFailed:
			failed = true
		case deliveryProofStatusPending:
			pending = true
		case deliveryProofStatusPassed:
		default:
			unknown = true
		}
	}
	for _, run := range runs {
		switch deliveryProofMapTestValue(run.Status) {
		case deliveryProofStatusFailed:
			failed = true
		case deliveryProofStatusPending:
			pending = true
		}
	}
	if failed {
		return deliveryProofStatusFailed
	}
	if pending {
		return deliveryProofStatusPending
	}
	if unknown {
		return deliveryProofStatusUnknown
	}
	return deliveryProofStatusPassed
}

// deliveryProofRunOnlyStatus classifies runs that have no result rows yet.
func deliveryProofRunOnlyStatus(runs []DeliveryProofTestRun) string {
	failed, missing, pending, unknown := false, false, false, false
	for _, run := range runs {
		switch deliveryProofMapTestValue(run.Status) {
		case deliveryProofStatusFailed:
			failed = true
		case deliveryProofStatusPassed:
			missing = true
		case deliveryProofStatusPending:
			pending = true
		default:
			unknown = true
		}
	}
	if failed {
		return deliveryProofStatusFailed
	}
	if missing {
		return deliveryProofStatusMissing
	}
	if pending {
		return deliveryProofStatusPending
	}
	if unknown {
		return deliveryProofStatusUnknown
	}
	return deliveryProofStatusMissing
}

// deliveryProofMapTestValue maps a test status token to a proof state.
func deliveryProofMapTestValue(value string) string {
	switch strings.ToLower(strings.TrimSpace(value)) {
	case "passed", "pass", "success", "succeeded", "ok", "completed":
		return deliveryProofStatusPassed
	case "failed", "failure", "error", "blocked":
		return deliveryProofStatusFailed
	case "in_progress", "pending", "running", "queued", "planned", "not_started", "skipped", "not_run":
		return deliveryProofStatusPending
	default:
		return deliveryProofStatusUnknown
	}
}

// deliveryProofCoverage computes structured acceptance-item coverage from
// work_items.acceptance_items and test_cases.covered_acceptance_item_ids.
func (s *Store) deliveryProofCoverage(ctx context.Context, workItemID, projectID string) (DeliveryProofCoverage, error) {
	out := DeliveryProofCoverage{Status: deliveryProofStatusUnknown, MissingIDs: []string{}, TestCaseIDs: []string{}}
	ids, ok, err := s.deliveryProofAcceptanceIDs(ctx, workItemID, projectID)
	if err != nil || !ok {
		return out, err
	}
	out.Total = len(ids)
	out.Status = deliveryProofStatusMissing
	covered, caseIDs, err := s.deliveryProofCoveredIDs(ctx, workItemID, projectID, ids)
	if err != nil {
		return out, err
	}
	out.TestCaseIDs = caseIDs
	out.Covered = len(covered)
	for _, id := range ids {
		if !covered[id] {
			out.MissingIDs = append(out.MissingIDs, id)
		}
	}
	if out.Covered == out.Total {
		out.Status = deliveryProofStatusPassed
	}
	return out, nil
}

// deliveryProofAcceptanceIDs parses only structured acceptance item IDs.
func (s *Store) deliveryProofAcceptanceIDs(ctx context.Context, workItemID, projectID string) ([]string, bool, error) {
	var raw *string
	err := s.pool.QueryRow(ctx, `SELECT acceptance_items::text FROM work_items WHERE id=$2::uuid AND project_id=$1::uuid`, projectID, workItemID).Scan(&raw)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, false, nil
	}
	if err != nil {
		return nil, false, err
	}
	if raw == nil || strings.TrimSpace(*raw) == "" {
		return nil, false, nil
	}
	var items []struct {
		ID string `json:"id"`
	}
	if err := json.Unmarshal([]byte(*raw), &items); err != nil {
		return nil, false, nil
	}
	ids := []string{}
	seen := map[string]bool{}
	for _, item := range items {
		id := strings.TrimSpace(item.ID)
		if id == "" || seen[id] {
			continue
		}
		seen[id] = true
		ids = append(ids, id)
	}
	return ids, len(ids) > 0, nil
}

// deliveryProofCoveredIDs loads linked test cases and returns covered acceptance IDs.
func (s *Store) deliveryProofCoveredIDs(ctx context.Context, workItemID, projectID string, valid []string) (map[string]bool, []string, error) {
	allowed := map[string]bool{}
	for _, id := range valid {
		allowed[id] = true
	}
	rows, err := s.pool.Query(ctx, `
SELECT c.id::text, c.covered_acceptance_item_ids::text
FROM test_cases c
WHERE c.project_id=$1::uuid AND (
  c.work_item_id=$2::uuid OR EXISTS (
    SELECT 1 FROM test_run_results r
    JOIN test_runs tr ON tr.id=r.run_id AND tr.project_id=$1::uuid
    WHERE r.test_case_id=c.id
      AND (r.work_item_id=$2::uuid OR (r.work_item_id IS NULL AND tr.work_item_id=$2::uuid))
  )
)
ORDER BY c.id
LIMIT $3`, projectID, workItemID, deliveryProofCoverageLimit)
	if err != nil {
		return nil, nil, err
	}
	defer rows.Close()
	covered := map[string]bool{}
	caseIDs := []string{}
	for rows.Next() {
		var caseID string
		var raw *string
		if err := rows.Scan(&caseID, &raw); err != nil {
			return nil, nil, err
		}
		caseIDs = append(caseIDs, caseID)
		if raw == nil {
			continue
		}
		var ids []string
		if json.Unmarshal([]byte(*raw), &ids) != nil {
			continue
		}
		for _, id := range ids {
			id = strings.TrimSpace(id)
			if allowed[id] {
				covered[id] = true
			}
		}
	}
	return covered, caseIDs, rows.Err()
}

// deliveryProofReleases reads releases explicitly linked through release_items.
func (s *Store) deliveryProofReleases(ctx context.Context, workItemID, projectID string) (DeliveryProofRelease, error) {
	out := DeliveryProofRelease{Status: deliveryProofStatusUnknown, Records: []DeliveryProofReleaseRecord{}}
	rows, err := s.pool.Query(ctx, `
SELECT r.id::text, r.name, r.version, r.status, r.released_at, r.target_date, r.updated_at,
       ri.id::text, ri.status
FROM release_items ri
JOIN releases r ON r.id=ri.release_id AND r.project_id=$1::uuid
WHERE ri.work_item_id=$2::uuid
ORDER BY r.updated_at DESC, r.id, ri.id
LIMIT $3`, projectID, workItemID, deliveryProofSectionLimit)
	if err != nil {
		return out, err
	}
	defer rows.Close()
	seen := map[string]bool{}
	for rows.Next() {
		var record DeliveryProofReleaseRecord
		if err := rows.Scan(&record.ID, &record.Name, &record.Version, &record.Status,
			&record.ReleasedAt, &record.TargetDate, &record.UpdatedAt, &record.ReleaseItemID,
			&record.ReleaseItemState); err != nil {
			return out, err
		}
		if seen[record.ID] {
			continue
		}
		seen[record.ID] = true
		out.Records = append(out.Records, record)
	}
	if err := rows.Err(); err != nil {
		return out, err
	}
	if len(out.Records) > 0 {
		out.Status = deliveryProofReleaseStatus(out.Records[0])
	}
	return out, nil
}

// deliveryProofReleaseStatus classifies the latest linked release record.
func deliveryProofReleaseStatus(record DeliveryProofReleaseRecord) string {
	status := strings.ToLower(strings.TrimSpace(record.Status))
	item := strings.ToLower(strings.TrimSpace(record.ReleaseItemState))
	switch status {
	case "failed", "cancelled", "canceled", "blocked":
		return deliveryProofStatusFailed
	}
	switch item {
	case "failed", "blocked", "cancelled", "canceled":
		return deliveryProofStatusFailed
	}
	if status == "released" {
		return deliveryProofStatusPassed
	}
	return deliveryProofStatusMissing
}

// deliveryProofArtifacts reads item-linked artifacts and their publication proofs.
func (s *Store) deliveryProofArtifacts(ctx context.Context, workItemID, projectID string) (DeliveryProofArtifacts, error) {
	out := DeliveryProofArtifacts{Status: deliveryProofStatusUnknown, Items: []DeliveryProofArtifact{}}
	items, err := s.deliveryProofArtifactRows(ctx, workItemID, projectID)
	if err != nil {
		return out, err
	}
	if len(items) == 0 {
		return out, nil
	}
	publications, err := s.deliveryProofPublications(ctx, workItemID, projectID)
	if err != nil {
		return out, err
	}
	failed, missing, unknown := false, false, false
	for i := range items {
		items[i].Publications = publications[items[i].ID]
		if items[i].Publications == nil {
			items[i].Publications = []DeliveryProofPublication{}
		}
		items[i].State = deliveryProofArtifactState(items[i].TrustSource, items[i].Publications)
		switch items[i].State {
		case deliveryProofStatusFailed:
			failed = true
		case deliveryProofStatusMissing:
			missing = true
		case deliveryProofStatusPassed:
		default:
			unknown = true
		}
	}
	out.Items = items
	out.Status = deliveryProofAggregate(failed, missing, unknown)
	return out, nil
}

// deliveryProofArtifactRows loads safe artifact metadata without paths or manifests.
func (s *Store) deliveryProofArtifactRows(ctx context.Context, workItemID, projectID string) ([]DeliveryProofArtifact, error) {
	rows, err := s.pool.Query(ctx, `
SELECT a.id::text, a.kind, a.sha256, a.size_bytes, a.trust_source, a.repository_id::text,
       a.run_id::text, a.work_item_id::text, a.base_revision, a.head_revision, a.target_tree,
       a.created_at, a.updated_at
FROM delivery_artifacts a
LEFT JOIN coding_agent_runs r ON r.id=a.run_id AND r.project_id=a.project_id
WHERE a.project_id=$1::uuid
  AND (a.work_item_id=$2::uuid OR (a.work_item_id IS NULL AND r.work_item_id=$2::uuid))
ORDER BY a.created_at DESC, a.id
LIMIT $3`, projectID, workItemID, deliveryProofSectionLimit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	items := []DeliveryProofArtifact{}
	for rows.Next() {
		var item DeliveryProofArtifact
		if err := rows.Scan(&item.ID, &item.Kind, &item.SHA256, &item.SizeBytes, &item.TrustSource,
			&item.RepositoryID, &item.RunID, &item.WorkItemID, &item.BaseRevision, &item.HeadRevision,
			&item.TargetTree, &item.CreatedAt, &item.UpdatedAt); err != nil {
			return nil, err
		}
		item.Publications = []DeliveryProofPublication{}
		items = append(items, item)
	}
	return items, rows.Err()
}

// deliveryProofPublications loads publication intents for the same linked artifacts.
func (s *Store) deliveryProofPublications(ctx context.Context, workItemID, projectID string) (map[string][]DeliveryProofPublication, error) {
	rows, err := s.pool.Query(ctx, `
SELECT p.id::text, p.artifact_id::text, p.repository_id::text, p.status, p.provider,
       p.target_branch, p.provider_pr_url, p.error_code, p.created_at, p.updated_at
FROM delivery_publication_intents p
WHERE p.project_id=$1::uuid AND p.artifact_id IN (
  SELECT a.id FROM delivery_artifacts a
  LEFT JOIN coding_agent_runs r ON r.id=a.run_id AND r.project_id=a.project_id
  WHERE a.project_id=$1::uuid
    AND (a.work_item_id=$2::uuid OR (a.work_item_id IS NULL AND r.work_item_id=$2::uuid))
)
ORDER BY p.updated_at DESC, p.id
LIMIT $3`, projectID, workItemID, deliveryProofSectionLimit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := map[string][]DeliveryProofPublication{}
	for rows.Next() {
		var pub DeliveryProofPublication
		if err := rows.Scan(&pub.ID, &pub.ArtifactID, &pub.RepositoryID, &pub.Status, &pub.Provider,
			&pub.TargetBranch, &pub.ProviderPRURL, &pub.ErrorCode, &pub.CreatedAt, &pub.UpdatedAt); err != nil {
			return nil, err
		}
		pub.ProviderPRURL = deliveryProofSafeURL(pub.ProviderPRURL)
		out[pub.ArtifactID] = append(out[pub.ArtifactID], pub)
	}
	return out, rows.Err()
}

// deliveryProofArtifactState classifies one artifact from its trust and publications.
func deliveryProofArtifactState(trust string, publications []DeliveryProofPublication) string {
	hasPending, hasUnknown := false, false
	for _, pub := range publications {
		switch strings.ToLower(strings.TrimSpace(pub.Status)) {
		case "failed":
			return deliveryProofStatusFailed
		case "succeeded", "success", "published":
			return deliveryProofStatusPassed
		case "pending", "unknown":
			hasPending = true
		default:
			hasUnknown = true
		}
	}
	if hasPending {
		return deliveryProofStatusMissing
	}
	if hasUnknown {
		return deliveryProofStatusUnknown
	}
	switch strings.ToLower(strings.TrimSpace(trust)) {
	case "trusted_runner", "trusted_provider":
		return deliveryProofStatusPassed
	default:
		return deliveryProofStatusUnknown
	}
}

// deliveryProofAggregate combines booleans for artifact section status.
func deliveryProofAggregate(failed, missing, unknown bool) string {
	if failed {
		return deliveryProofStatusFailed
	}
	if missing {
		return deliveryProofStatusMissing
	}
	if unknown {
		return deliveryProofStatusUnknown
	}
	return deliveryProofStatusPassed
}

// deliveryProofOverall combines section statuses into one overall proof verdict.
func deliveryProofOverall(proof DeliveryProof) string {
	statuses := []string{proof.CI.Status, proof.Tests.Status, proof.Coverage.Status, proof.Release.Status, proof.Artifacts.Status}
	allPassed := true
	for _, status := range statuses {
		switch status {
		case deliveryProofStatusFailed:
			return deliveryProofStatusFailed
		case deliveryProofStatusStale:
			return deliveryProofStatusStale
		case deliveryProofStatusMissing:
			return deliveryProofStatusMissing
		}
	}
	for _, status := range statuses {
		if status == deliveryProofStatusPending {
			return deliveryProofStatusPending
		}
		if status != deliveryProofStatusPassed {
			allPassed = false
		}
	}
	if allPassed {
		return deliveryProofStatusPassed
	}
	return deliveryProofStatusUnknown
}

// deliveryProofMissing lists sections without positive proof.
func deliveryProofMissing(proof DeliveryProof) []string {
	missing := []string{}
	entries := []struct {
		name   string
		status string
	}{
		{"ci", proof.CI.Status},
		{"tests", proof.Tests.Status},
		{"coverage", proof.Coverage.Status},
		{"release", proof.Release.Status},
		{"artifacts", proof.Artifacts.Status},
	}
	for _, entry := range entries {
		switch entry.status {
		case deliveryProofStatusUnknown, deliveryProofStatusMissing, deliveryProofStatusStale:
			missing = append(missing, entry.name)
		}
	}
	return missing
}

// deliveryProofSafeURL removes credentials, query strings, and fragments from evidence URLs.
func deliveryProofSafeURL(raw *string) *string {
	if raw == nil {
		return nil
	}
	text := strings.TrimSpace(*raw)
	if text == "" {
		return nil
	}
	parsed, err := url.Parse(text)
	if err != nil || (parsed.Scheme != "http" && parsed.Scheme != "https") || parsed.Host == "" {
		return nil
	}
	parsed.User = nil
	parsed.RawQuery = ""
	parsed.ForceQuery = false
	parsed.Fragment = ""
	safe := parsed.String()
	if len(safe) > 1000 {
		safe = safe[:1000]
	}
	return &safe
}
