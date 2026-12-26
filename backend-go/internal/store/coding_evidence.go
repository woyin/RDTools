package store

import (
	"context"
	"encoding/json"
	"strings"
	"time"
)

const (
	codingEvidenceLinkLimit        = 50
	codingEvidencePRMetricLimit    = 50
	codingEvidenceCILimit          = 50
	codingEvidenceCIEventScanLimit = 100
	codingEvidenceTestRunLimit     = 20
	codingEvidenceTestResultLimit  = 100
	codingEvidenceAcceptanceLimit  = 50
	codingEvidenceDoDCheckLimit    = 50
)

// CodingEvidenceLink is one real git/branch/commit/pull-request link stored for
// a work item. Nothing is synthesized: only rows already attached to the item
// and its project are returned.
type CodingEvidenceLink struct {
	ID              string    `json:"id"`
	LinkType        string    `json:"link_type"`
	ExternalID      string    `json:"external_id"`
	Title           string    `json:"title"`
	URL             *string   `json:"url"`
	Branch          *string   `json:"branch"`
	Author          *string   `json:"author"`
	IntegrationID   string    `json:"integration_id"`
	IntegrationName string    `json:"integration_name"`
	Provider        string    `json:"provider"`
	CreatedAt       time.Time `json:"created_at"`
}

// CodingEvidencePRMetric is a recorded PR review metric explicitly linked to
// the work item.
type CodingEvidencePRMetric struct {
	ID             string     `json:"id"`
	RepositoryName string     `json:"repository_name"`
	PRNumber       int        `json:"pr_number"`
	PRURL          string     `json:"pr_url"`
	State          string     `json:"state"`
	AIAssisted     bool       `json:"ai_assisted"`
	OpenedAt       time.Time  `json:"opened_at"`
	MergedAt       *time.Time `json:"merged_at"`
	LinesChanged   int        `json:"lines_changed"`
	ReworkLines14d int        `json:"rework_lines_14d"`
	AuthorID       *string    `json:"author_id"`
	ReviewerID     *string    `json:"reviewer_id"`
	UpdatedAt      time.Time  `json:"updated_at"`
}

// CodingEvidenceCI is one real CI check attempt or provider build event tied
// to the item's linked commit SHA or linked PR number.
type CodingEvidenceCI struct {
	ID              string     `json:"id"`
	Source          string     `json:"source"`
	IntegrationID   string     `json:"integration_id"`
	IntegrationName string     `json:"integration_name"`
	Provider        string     `json:"provider"`
	RepositoryID    *string    `json:"repository_id"`
	RepositoryName  *string    `json:"repository_name"`
	PullRequestNum  *int       `json:"pull_request_number"`
	CommitSHA       string     `json:"commit_sha"`
	Branch          *string    `json:"branch"`
	CheckName       string     `json:"check_name"`
	Status          string     `json:"status"`
	Conclusion      *string    `json:"conclusion"`
	DetailsURL      *string    `json:"details_url"`
	ProviderRunID   *string    `json:"provider_run_id"`
	AttemptNumber   *int64     `json:"attempt_number"`
	CompletedAt     *time.Time `json:"completed_at"`
	UpdatedAt       time.Time  `json:"updated_at"`
}

// CodingEvidenceTestRun is one test run directly associated with the item.
type CodingEvidenceTestRun struct {
	ID          string     `json:"id"`
	Name        string     `json:"name"`
	Status      string     `json:"status"`
	Summary     *string    `json:"summary"`
	StartedAt   *time.Time `json:"started_at"`
	CompletedAt *time.Time `json:"completed_at"`
	UpdatedAt   time.Time  `json:"updated_at"`
}

// CodingEvidenceTestResult is one test result belonging to the item or to one
// of the item's test runs.
type CodingEvidenceTestResult struct {
	ID              string     `json:"id"`
	RunID           string     `json:"run_id"`
	WorkItemID      *string    `json:"work_item_id"`
	Status          string     `json:"status"`
	ActualResult    *string    `json:"actual_result"`
	FailureAnalysis *string    `json:"failure_analysis"`
	ExecutedAt      *time.Time `json:"executed_at"`
	UpdatedAt       time.Time  `json:"updated_at"`
}

// CodingEvidenceAcceptance is human-filed acceptance evidence for the item.
type CodingEvidenceAcceptance struct {
	ID               string    `json:"id"`
	Kind             string    `json:"kind"`
	URL              *string   `json:"url"`
	Title            *string   `json:"title"`
	SHA              *string   `json:"sha"`
	TestName         *string   `json:"test_name"`
	TestStatus       *string   `json:"test_status"`
	Verdict          *string   `json:"verdict"`
	Note             *string   `json:"note"`
	WorkItemRevision int       `json:"work_item_revision"`
	CreatedBy        string    `json:"created_by"`
	CreatedAt        time.Time `json:"created_at"`
}

// CodingEvidenceDoDClause combines an enabled DoD clause with its real check.
type CodingEvidenceDoDClause struct {
	Key         string            `json:"key"`
	Label       string            `json:"label"`
	Description string            `json:"description"`
	Status      string            `json:"status"`
	Check       *WorkItemDoDCheck `json:"check"`
}

// CodingEvidenceSummary contains bounded counts for quick rendering.
type CodingEvidenceSummary struct {
	Branches           int `json:"branches"`
	Commits            int `json:"commits"`
	PullRequests       int `json:"pull_requests"`
	PRMetrics          int `json:"pr_metrics"`
	CIChecks           int `json:"ci_checks"`
	TestRuns           int `json:"test_runs"`
	TestResults        int `json:"test_results"`
	AcceptanceEvidence int `json:"acceptance_evidence"`
	DoDChecks          int `json:"dod_checks"`
	DoDPassed          int `json:"dod_passed"`
	DoDMissing         int `json:"dod_missing"`
	Missing            int `json:"missing"`
}

// CodingEvidencePayload is the read-only aggregation returned by the E05 API.
type CodingEvidencePayload struct {
	WorkItemID         string                     `json:"work_item_id"`
	ProjectID          string                     `json:"project_id"`
	GeneratedAt        time.Time                  `json:"generated_at"`
	Branches           []CodingEvidenceLink       `json:"branches"`
	Commits            []CodingEvidenceLink       `json:"commits"`
	PullRequests       []CodingEvidenceLink       `json:"pull_requests"`
	PRMetrics          []CodingEvidencePRMetric   `json:"pr_metrics"`
	CIChecks           []CodingEvidenceCI         `json:"ci_checks"`
	TestRuns           []CodingEvidenceTestRun    `json:"test_runs"`
	TestResults        []CodingEvidenceTestResult `json:"test_results"`
	AcceptanceEvidence []CodingEvidenceAcceptance `json:"acceptance_evidence"`
	DoDChecks          []WorkItemDoDCheck         `json:"dod_checks"`
	DoDClauses         []CodingEvidenceDoDClause  `json:"dod_clauses"`
	DeliveryProof      DeliveryProof              `json:"delivery_proof"`
	Missing            []string                   `json:"missing"`
	Summary            CodingEvidenceSummary      `json:"summary"`
}

// CodingEvidence aggregates the real coding evidence attached to one work item
// inside its project. All queries are read-only, project-scoped and bounded.
func (s *Store) CodingEvidence(ctx context.Context, workItemID, projectID string) (CodingEvidencePayload, error) {
	payload := CodingEvidencePayload{
		WorkItemID:         workItemID,
		ProjectID:          projectID,
		GeneratedAt:        time.Now().UTC(),
		Branches:           []CodingEvidenceLink{},
		Commits:            []CodingEvidenceLink{},
		PullRequests:       []CodingEvidenceLink{},
		PRMetrics:          []CodingEvidencePRMetric{},
		CIChecks:           []CodingEvidenceCI{},
		TestRuns:           []CodingEvidenceTestRun{},
		TestResults:        []CodingEvidenceTestResult{},
		AcceptanceEvidence: []CodingEvidenceAcceptance{},
		DoDChecks:          []WorkItemDoDCheck{},
		DoDClauses:         []CodingEvidenceDoDClause{},
		DeliveryProof:      newDeliveryProof(workItemID, projectID, time.Now().UTC()),
		Missing:            []string{},
	}
	if strings.TrimSpace(projectID) == "" {
		payload.Missing = append(payload.Missing, "project")
		payload.DeliveryProof.Missing = deliveryProofMissing(payload.DeliveryProof)
		payload.Summary = codingEvidenceSummary(payload)
		return payload, nil
	}
	var err error
	if payload.Branches, err = s.codingEvidenceLinks(ctx, workItemID, projectID, "branch"); err != nil {
		return payload, err
	}
	if payload.Commits, err = s.codingEvidenceLinks(ctx, workItemID, projectID, "commit"); err != nil {
		return payload, err
	}
	if payload.PullRequests, err = s.codingEvidenceLinks(ctx, workItemID, projectID, "pull_request"); err != nil {
		return payload, err
	}
	if payload.PRMetrics, err = s.codingEvidencePRMetrics(ctx, workItemID, projectID); err != nil {
		return payload, err
	}
	if payload.AcceptanceEvidence, err = s.codingEvidenceAcceptance(ctx, workItemID, projectID); err != nil {
		return payload, err
	}
	if payload.CIChecks, err = s.codingEvidenceCI(ctx, workItemID, projectID, payload.Commits); err != nil {
		return payload, err
	}
	if payload.TestRuns, err = s.codingEvidenceTestRuns(ctx, workItemID, projectID); err != nil {
		return payload, err
	}
	if payload.TestResults, err = s.codingEvidenceTestResults(ctx, workItemID, projectID); err != nil {
		return payload, err
	}
	if payload.DoDChecks, err = s.codingEvidenceDoDChecks(ctx, workItemID, projectID); err != nil {
		return payload, err
	}
	policy, err := s.GetProjectDoDPolicy(ctx, projectID)
	if err != nil {
		return payload, err
	}
	payload.DoDClauses = codingEvidenceDoDClauses(policy.EnabledClauses, payload.DoDChecks)
	proof, err := s.buildDeliveryProof(ctx, workItemID, projectID, payload)
	if err != nil {
		return payload, err
	}
	payload.DeliveryProof = proof
	payload.Missing = codingEvidenceMissing(payload)
	payload.Summary = codingEvidenceSummary(payload)
	return payload, nil
}

func (s *Store) codingEvidenceLinks(ctx context.Context, workItemID, projectID, linkType string) ([]CodingEvidenceLink, error) {
	rows, err := s.pool.Query(ctx, `
SELECT l.id::text, l.link_type, l.external_id, l.title, l.url, l.branch, l.author,
       l.integration_id::text, i.name, i.integration_type, l.created_at
FROM git_work_item_links l
JOIN integrations i ON i.id = l.integration_id AND i.project_id = $1::uuid
WHERE l.project_id = $1::uuid AND l.work_item_id = $2::uuid AND l.link_type = $3
ORDER BY l.created_at DESC, l.id
LIMIT $4`, projectID, workItemID, linkType, codingEvidenceLinkLimit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := make([]CodingEvidenceLink, 0)
	for rows.Next() {
		var link CodingEvidenceLink
		if err := rows.Scan(&link.ID, &link.LinkType, &link.ExternalID, &link.Title, &link.URL,
			&link.Branch, &link.Author, &link.IntegrationID, &link.IntegrationName,
			&link.Provider, &link.CreatedAt); err != nil {
			return nil, err
		}
		out = append(out, link)
	}
	return out, rows.Err()
}

func (s *Store) codingEvidencePRMetrics(ctx context.Context, workItemID, projectID string) ([]CodingEvidencePRMetric, error) {
	rows, err := s.pool.Query(ctx, `
SELECT id::text, repository_name, pr_number, pr_url, state, ai_assisted, opened_at,
       merged_at, lines_changed, rework_lines_14d, author_id::text, reviewer_id::text, updated_at
FROM pr_review_metrics
WHERE project_id = $1::uuid AND work_item_id = $2::uuid
ORDER BY updated_at DESC, id
LIMIT $3`, projectID, workItemID, codingEvidencePRMetricLimit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := make([]CodingEvidencePRMetric, 0)
	for rows.Next() {
		var metric CodingEvidencePRMetric
		if err := rows.Scan(&metric.ID, &metric.RepositoryName, &metric.PRNumber, &metric.PRURL,
			&metric.State, &metric.AIAssisted, &metric.OpenedAt, &metric.MergedAt,
			&metric.LinesChanged, &metric.ReworkLines14d, &metric.AuthorID, &metric.ReviewerID,
			&metric.UpdatedAt); err != nil {
			return nil, err
		}
		out = append(out, metric)
	}
	return out, rows.Err()
}

func (s *Store) codingEvidenceAcceptance(ctx context.Context, workItemID, projectID string) ([]CodingEvidenceAcceptance, error) {
	rows, err := s.pool.Query(ctx, `
SELECT id::text, kind, url, title, sha, test_name, test_status, verdict, note,
       work_item_revision, created_by::text, created_at
FROM work_item_acceptance_evidence
WHERE project_id = $1::uuid AND work_item_id = $2::uuid
ORDER BY created_at DESC, id
LIMIT $3`, projectID, workItemID, codingEvidenceAcceptanceLimit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := make([]CodingEvidenceAcceptance, 0)
	for rows.Next() {
		var evidence CodingEvidenceAcceptance
		if err := rows.Scan(&evidence.ID, &evidence.Kind, &evidence.URL, &evidence.Title,
			&evidence.SHA, &evidence.TestName, &evidence.TestStatus, &evidence.Verdict,
			&evidence.Note, &evidence.WorkItemRevision, &evidence.CreatedBy,
			&evidence.CreatedAt); err != nil {
			return nil, err
		}
		out = append(out, evidence)
	}
	return out, rows.Err()
}

// codingEvidenceCI returns bounded CI checks tied to the item's linked commits
// and pull requests, combining delivery check attempts with provider build events.
func (s *Store) codingEvidenceCI(ctx context.Context, workItemID, projectID string, commits []CodingEvidenceLink) ([]CodingEvidenceCI, error) {
	out := make([]CodingEvidenceCI, 0)
	rows, err := s.pool.Query(ctx, `
SELECT dca.id::text, dca.integration_id::text, i.name, i.integration_type,
       dca.repository_id::text, r.name, dca.pull_request_number, dca.head_sha,
       dca.check_name, dca.check_status, dca.conclusion, dca.details_url,
       dca.provider_run_id, dca.attempt_number, dca.completed_at, dca.updated_at
FROM delivery_check_attempts dca
JOIN integrations i ON i.id = dca.integration_id AND i.project_id = $1::uuid
JOIN repositories r ON r.id = dca.repository_id AND r.project_id = $1::uuid
WHERE EXISTS (
  SELECT 1 FROM git_work_item_links l
  WHERE l.project_id = $1::uuid AND l.work_item_id = $2::uuid
    AND l.integration_id = dca.integration_id
    AND (
      (l.link_type = 'commit' AND lower(l.external_id) = lower(dca.head_sha))
      OR (l.link_type = 'pull_request' AND l.external_id ~ '^[0-9]+$'
          AND l.external_id::bigint = dca.pull_request_number::bigint)
    )
)
ORDER BY dca.updated_at DESC, dca.id
LIMIT $3`, projectID, workItemID, codingEvidenceCILimit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var check CodingEvidenceCI
		check.Source = "check_attempt"
		var prNumber int
		var attempt int64
		if err := rows.Scan(&check.ID, &check.IntegrationID, &check.IntegrationName,
			&check.Provider, &check.RepositoryID, &check.RepositoryName, &prNumber,
			&check.CommitSHA, &check.CheckName, &check.Status, &check.Conclusion,
			&check.DetailsURL, &check.ProviderRunID, &attempt, &check.CompletedAt,
			&check.UpdatedAt); err != nil {
			return nil, err
		}
		check.PullRequestNum = &prNumber
		check.AttemptNumber = &attempt
		out = append(out, check)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	if len(out) >= codingEvidenceCILimit {
		return out, nil
	}
	shas := make([]string, 0, len(commits))
	seen := map[string]bool{}
	for _, commit := range commits {
		sha := strings.ToLower(strings.TrimSpace(commit.ExternalID))
		if len(sha) < 7 || !codingEvidenceHex(sha) || seen[sha] {
			continue
		}
		seen[sha] = true
		shas = append(shas, sha)
	}
	if len(shas) == 0 {
		return out, nil
	}
	patterns := make([]string, 0, len(shas))
	for _, sha := range shas {
		patterns = append(patterns, "%"+sha+"%")
	}
	events, err := s.codingEvidenceCIEvents(ctx, projectID, patterns, seen, codingEvidenceCILimit-len(out))
	if err != nil {
		return nil, err
	}
	return append(out, events...), nil
}

// codingEvidenceCIEvents scans bounded provider build events for the given
// commit SHA patterns and maps matching payloads into CI evidence rows.
func (s *Store) codingEvidenceCIEvents(ctx context.Context, projectID string, patterns []string, seen map[string]bool, remaining int) ([]CodingEvidenceCI, error) {
	eventRows, err := s.pool.Query(ctx, `
SELECT e.id::text, e.integration_id::text, i.name, i.integration_type, e.event_type,
       e.external_id, e.payload, e.created_at
FROM integration_events e
JOIN integrations i ON i.id = e.integration_id AND i.project_id = $1::uuid
WHERE e.event_type IN ('build_started', 'build_completed')
  AND e.payload ILIKE ANY($2::text[])
ORDER BY e.created_at DESC, e.id
LIMIT $3`, projectID, patterns, codingEvidenceCIEventScanLimit)
	if err != nil {
		return nil, err
	}
	defer eventRows.Close()
	out := make([]CodingEvidenceCI, 0)
	for eventRows.Next() && len(out) < remaining {
		var event CodingEvidenceCI
		var eventType, externalID, rawPayload string
		if err := eventRows.Scan(&event.ID, &event.IntegrationID, &event.IntegrationName,
			&event.Provider, &eventType, &externalID, &rawPayload, &event.UpdatedAt); err != nil {
			return nil, err
		}
		var payload map[string]any
		if err := json.Unmarshal([]byte(rawPayload), &payload); err != nil {
			continue
		}
		commit := strings.ToLower(codingEvidenceBuildText(payload, "commit", "head_sha", "sha"))
		if commit == "" || !seen[commit] {
			continue
		}
		codingEvidenceFillCIEvent(&event, eventType, externalID, payload)
		event.CommitSHA = commit
		out = append(out, event)
	}
	return out, eventRows.Err()
}

// codingEvidenceFillCIEvent populates a CI evidence row from a build event payload.
func codingEvidenceFillCIEvent(event *CodingEvidenceCI, eventType, externalID string, payload map[string]any) {
	event.Source = "integration_event"
	event.CheckName = codingEvidenceBuildText(payload, "check_name", "name", "job_name")
	event.Status = codingEvidenceBuildText(payload, "status", "conclusion", "state")
	if event.Status == "" && eventType == "build_started" {
		event.Status = "in_progress"
	}
	if conclusion := codingEvidenceBuildText(payload, "conclusion"); conclusion != "" {
		event.Conclusion = &conclusion
	}
	if branch := codingEvidenceBuildText(payload, "branch", "head_branch", "ref"); branch != "" {
		event.Branch = &branch
	}
	if details := codingEvidenceBuildText(payload, "build_url", "html_url", "url"); details != "" {
		event.DetailsURL = &details
	}
	if externalID != "" {
		runID := externalID
		event.ProviderRunID = &runID
	}
	if name := codingEvidenceBuildText(payload, "check_name", "name"); name != "" {
		event.CheckName = name
	}
}

func codingEvidenceHex(value string) bool {
	for _, char := range value {
		if (char < '0' || char > '9') && (char < 'a' || char > 'f') {
			return false
		}
	}
	return true
}

func codingEvidenceBuildText(payload map[string]any, keys ...string) string {
	for _, key := range keys {
		if value := strings.TrimSpace(integrationText(payload[key])); value != "" {
			return value
		}
	}
	for _, nested := range []string{"build", "workflow_run", "check_run", "scm"} {
		if object := integrationObject(payload[nested]); object != nil {
			if value := codingEvidenceBuildText(object, keys...); value != "" {
				return value
			}
			if inner := integrationObject(object["scm"]); inner != nil {
				if value := codingEvidenceBuildText(inner, keys...); value != "" {
					return value
				}
			}
		}
	}
	return ""
}

func (s *Store) codingEvidenceTestRuns(ctx context.Context, workItemID, projectID string) ([]CodingEvidenceTestRun, error) {
	rows, err := s.pool.Query(ctx, `
SELECT id::text, name, status, summary, started_at, completed_at, updated_at
FROM test_runs
WHERE project_id = $1::uuid AND work_item_id = $2::uuid
ORDER BY updated_at DESC, id
LIMIT $3`, projectID, workItemID, codingEvidenceTestRunLimit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := make([]CodingEvidenceTestRun, 0)
	for rows.Next() {
		var run CodingEvidenceTestRun
		if err := rows.Scan(&run.ID, &run.Name, &run.Status, &run.Summary, &run.StartedAt,
			&run.CompletedAt, &run.UpdatedAt); err != nil {
			return nil, err
		}
		out = append(out, run)
	}
	return out, rows.Err()
}

func (s *Store) codingEvidenceTestResults(ctx context.Context, workItemID, projectID string) ([]CodingEvidenceTestResult, error) {
	rows, err := s.pool.Query(ctx, `
SELECT r.id::text, r.run_id::text, r.work_item_id::text, r.status, r.actual_result,
       r.failure_analysis, r.executed_at, r.updated_at
FROM test_run_results r
JOIN test_runs tr ON tr.id = r.run_id AND tr.project_id = $1::uuid
WHERE r.work_item_id = $2::uuid OR (r.work_item_id IS NULL AND tr.work_item_id = $2::uuid)
ORDER BY r.updated_at DESC, r.id
LIMIT $3`, projectID, workItemID, codingEvidenceTestResultLimit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := make([]CodingEvidenceTestResult, 0)
	for rows.Next() {
		var result CodingEvidenceTestResult
		if err := rows.Scan(&result.ID, &result.RunID, &result.WorkItemID, &result.Status,
			&result.ActualResult, &result.FailureAnalysis, &result.ExecutedAt,
			&result.UpdatedAt); err != nil {
			return nil, err
		}
		out = append(out, result)
	}
	return out, rows.Err()
}

func (s *Store) codingEvidenceDoDChecks(ctx context.Context, workItemID, projectID string) ([]WorkItemDoDCheck, error) {
	rows, err := s.pool.Query(ctx, `
SELECT `+workItemDoDCheckColumns+`
FROM work_item_dod_checks
WHERE project_id = $1::uuid AND work_item_id = $2::uuid
ORDER BY clause_key, id
LIMIT $3`, projectID, workItemID, codingEvidenceDoDCheckLimit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := make([]WorkItemDoDCheck, 0)
	for rows.Next() {
		check, err := scanWorkItemDoDCheck(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, check)
	}
	return out, rows.Err()
}

func codingEvidenceDoDClauses(enabled []string, checks []WorkItemDoDCheck) []CodingEvidenceDoDClause {
	byKey := map[string]WorkItemDoDCheck{}
	for _, check := range checks {
		byKey[check.ClauseKey] = check
	}
	out := make([]CodingEvidenceDoDClause, 0, len(enabled))
	for _, key := range enabled {
		info, found := findDoDClause(key)
		if !found {
			info = DoDClauseInfo{Key: key, Label: key}
		}
		clause := CodingEvidenceDoDClause{
			Key:         key,
			Label:       info.Label,
			Description: info.Description,
			Status:      "missing",
		}
		if check, ok := byKey[key]; ok {
			copyCheck := check
			clause.Check = &copyCheck
			clause.Status = check.Status
		}
		out = append(out, clause)
	}
	return out
}

func codingEvidenceMissing(payload CodingEvidencePayload) []string {
	missing := make([]string, 0)
	hasAcceptance := func(kind string) bool {
		for _, evidence := range payload.AcceptanceEvidence {
			if evidence.Kind == kind {
				return true
			}
		}
		return false
	}
	if len(payload.Branches) == 0 {
		missing = append(missing, "branch")
	}
	if len(payload.Commits) == 0 && !hasAcceptance("commit") {
		missing = append(missing, "commit")
	}
	if len(payload.PullRequests) == 0 && len(payload.PRMetrics) == 0 && !hasAcceptance("pull_request") {
		missing = append(missing, "pull_request")
	}
	if len(payload.CIChecks) == 0 {
		missing = append(missing, "ci")
	}
	if len(payload.TestRuns) == 0 && len(payload.TestResults) == 0 && !hasAcceptance("test_result") {
		missing = append(missing, "test")
	}
	for _, clause := range payload.DoDClauses {
		if clause.Status != "passed" {
			missing = append(missing, "dod:"+clause.Key)
		}
	}
	return missing
}

func codingEvidenceSummary(payload CodingEvidencePayload) CodingEvidenceSummary {
	summary := CodingEvidenceSummary{
		Branches:           len(payload.Branches),
		Commits:            len(payload.Commits),
		PullRequests:       len(payload.PullRequests),
		PRMetrics:          len(payload.PRMetrics),
		CIChecks:           len(payload.CIChecks),
		TestRuns:           len(payload.TestRuns),
		TestResults:        len(payload.TestResults),
		AcceptanceEvidence: len(payload.AcceptanceEvidence),
		DoDChecks:          len(payload.DoDChecks),
		Missing:            len(payload.Missing),
	}
	for _, clause := range payload.DoDClauses {
		if clause.Status == "passed" {
			summary.DoDPassed++
		} else {
			summary.DoDMissing++
		}
	}
	return summary
}
