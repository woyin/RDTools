package store

import (
	"context"
	"encoding/json"
	"errors"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

const traceabilityNodeLimit = 500

// TraceabilityCriterion is one acceptance criterion parsed from a requirement work item.
type TraceabilityCriterion struct {
	ID            string `json:"id"`
	RequirementID string `json:"requirement_id"`
	WorkItemID    string `json:"work_item_id"`
	Index         int    `json:"index"`
	Text          string `json:"text"`
}

// TraceabilityChange is one git branch, commit or pull request linked to a requirement.
type TraceabilityChange struct {
	ID            string    `json:"id"`
	RequirementID string    `json:"requirement_id"`
	WorkItemID    string    `json:"work_item_id"`
	Kind          string    `json:"kind"`
	ExternalID    string    `json:"external_id"`
	Title         string    `json:"title"`
	URL           *string   `json:"url"`
	Branch        *string   `json:"branch"`
	Author        *string   `json:"author"`
	Provider      string    `json:"provider"`
	CreatedAt     time.Time `json:"created_at"`
}

// TraceabilityTestCase is one test case covering a requirement.
type TraceabilityTestCase struct {
	ID                     string   `json:"id"`
	RequirementID          string   `json:"requirement_id"`
	WorkItemID             *string  `json:"work_item_id"`
	Title                  string   `json:"title"`
	Priority               string   `json:"priority"`
	Status                 string   `json:"status"`
	Type                   string   `json:"type"`
	ResultCount            int      `json:"result_count"`
	FailedOrBlockedResults int      `json:"failed_or_blocked_results"`
	BugIDs                 []string `json:"bug_ids"`
}

// TraceabilityDefect is one defect linked to a requirement directly or through a test result.
type TraceabilityDefect struct {
	ID            string   `json:"id"`
	RequirementID string   `json:"requirement_id"`
	WorkItemID    string   `json:"work_item_id"`
	Title         string   `json:"title"`
	Status        string   `json:"status"`
	Priority      string   `json:"priority"`
	LinkType      string   `json:"link_type"`
	Source        string   `json:"source"`
	TestCaseIDs   []string `json:"test_case_ids"`
}

// TraceabilityLink is one directed edge in the traceability graph. Consumers
// traverse it in either direction for bidirectional drill-down.
type TraceabilityLink struct {
	FromKind string `json:"from_kind"`
	FromID   string `json:"from_id"`
	ToKind   string `json:"to_kind"`
	ToID     string `json:"to_id"`
	Source   string `json:"source"`
}

// TraceabilityMatrix is the project-level four-kind traceability graph.
type TraceabilityMatrix struct {
	ProjectID          string                  `json:"project_id"`
	Requirements       json.RawMessage         `json:"requirements"`
	AcceptanceCriteria []TraceabilityCriterion `json:"acceptance_criteria"`
	Changes            []TraceabilityChange    `json:"changes"`
	TestCases          []TraceabilityTestCase  `json:"test_cases"`
	Defects            []TraceabilityDefect    `json:"defects"`
	Links              []TraceabilityLink      `json:"links"`
}

// traceabilityOrgScope resolves the strict organization filter and verifies the
// project is visible to the caller (404 when another strict organization owns it).
func (s *Store) traceabilityOrgScope(ctx context.Context, project string, p authz.Principal) (string, error) {
	var organization *string
	err := s.pool.QueryRow(ctx, `SELECT organization_id::text FROM projects WHERE id=$1::uuid`, project).Scan(&organization)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", RuleError{Status: 404, Detail: "项目不存在"}
	}
	if err != nil {
		return "", err
	}
	scope, err := authz.OrganizationScope(ctx, s.pool, p)
	if err != nil {
		return "", err
	}
	if scope != "" && (organization == nil || *organization != scope) {
		return "", RuleError{Status: 404, Detail: "项目不存在"}
	}
	return scope, nil
}

func traceabilityScope(project, organization string) (string, []any) {
	if organization == "" {
		return "", []any{project}
	}
	return " AND " + authz.OrganizationClause("pr.organization_id", "$2"), []any{project, organization}
}

// RequirementTraceability returns the per-requirement coverage JSON of one
// project without row-level organization filtering (administrator scope).
func (s *Store) RequirementTraceability(ctx context.Context, project string) (json.RawMessage, error) {
	return s.RequirementTraceabilityScoped(ctx, project, authz.Principal{IsAdmin: true})
}

// RequirementTraceabilityScoped returns the per-requirement coverage JSON of
// one project, applying strict organization isolation for the caller.
func (s *Store) RequirementTraceabilityScoped(ctx context.Context, project string, p authz.Principal) (json.RawMessage, error) {
	organization, err := s.traceabilityOrgScope(ctx, project, p)
	if err != nil {
		return nil, err
	}
	clause, args := traceabilityScope(project, organization)
	var result json.RawMessage
	query := `WITH req AS (
 SELECT w.id, w.title, w.requirement_kind AS type, w.status, w.priority, w.rank, w.created_at
 FROM work_items w JOIN projects pr ON pr.id=w.project_id
 WHERE w.project_id=$1::uuid AND w.requirement_kind IS NOT NULL` + clause + `
 ), cases AS (
 SELECT c.id,c.work_item_id FROM test_cases c JOIN req ON req.id=c.work_item_id
 ), case_counts AS (
 SELECT work_item_id,count(*) AS n FROM cases GROUP BY work_item_id
 ), results AS (
 SELECT c.work_item_id,count(*) AS n,count(*) FILTER(WHERE r.status IN ('failed','blocked')) AS failed
 FROM cases c JOIN test_run_results r ON r.test_case_id=c.id GROUP BY c.work_item_id
 ), defects AS (
 SELECT l.target_id,count(*) AS n FROM work_item_links l
 JOIN work_items bug ON bug.id=l.source_id AND bug.project_id=$1::uuid AND bug.type='bug'
 JOIN req ON req.id=l.target_id WHERE l.link_type='relates_to' GROUP BY l.target_id
 ) SELECT coalesce((SELECT json_agg(json_build_object(
 'requirement_id', req.id,'work_item_id',req.id,'title',req.title,'type',req.type,'status',req.status,'priority',req.priority,
 'test_case_count',coalesce(c.n,0),'issue_count',coalesce(d.n,0),'test_result_count',coalesce(r.n,0),
 'failed_or_blocked_results',coalesce(r.failed,0),'coverage_status',CASE WHEN r.failed>0 OR d.n>0 THEN 'at_risk' WHEN c.n>0 THEN 'covered' ELSE 'uncovered' END
 ) ORDER BY req.rank,req.created_at) FROM req LEFT JOIN case_counts c ON c.work_item_id=req.id
 LEFT JOIN results r ON r.work_item_id=req.id LEFT JOIN defects d ON d.target_id=req.id),'[]')`
	err = s.pool.QueryRow(ctx, query, args...).Scan(&result)
	return result, err
}

// TraceabilityMatrix returns the four-kind bidirectional traceability graph of
// one project: acceptance criteria, changes, test cases and defects plus links.
func (s *Store) TraceabilityMatrix(ctx context.Context, project string, p authz.Principal) (TraceabilityMatrix, error) {
	organization, err := s.traceabilityOrgScope(ctx, project, p)
	if err != nil {
		return TraceabilityMatrix{}, err
	}
	requirements, err := s.RequirementTraceabilityScoped(ctx, project, p)
	if err != nil {
		return TraceabilityMatrix{}, err
	}
	matrix := TraceabilityMatrix{
		ProjectID:          project,
		Requirements:       requirements,
		AcceptanceCriteria: []TraceabilityCriterion{},
		Changes:            []TraceabilityChange{},
		TestCases:          []TraceabilityTestCase{},
		Defects:            []TraceabilityDefect{},
		Links:              []TraceabilityLink{},
	}
	if matrix.AcceptanceCriteria, err = s.traceabilityCriteria(ctx, project, organization); err != nil {
		return matrix, err
	}
	if matrix.Changes, err = s.traceabilityChanges(ctx, project, organization); err != nil {
		return matrix, err
	}
	if matrix.TestCases, err = s.traceabilityTestCases(ctx, project, organization); err != nil {
		return matrix, err
	}
	if matrix.Defects, err = s.traceabilityDefects(ctx, project, organization); err != nil {
		return matrix, err
	}
	matrix.Links = traceabilityLinks(matrix)
	return matrix, nil
}

// traceabilityCriteria parses each requirement's free-text acceptance criteria into indexed nodes.
func (s *Store) traceabilityCriteria(ctx context.Context, project, organization string) ([]TraceabilityCriterion, error) {
	clause, args := traceabilityScope(project, organization)
	rows, err := s.pool.Query(ctx, `SELECT w.id::text,w.acceptance_criteria
 FROM work_items w JOIN projects pr ON pr.id=w.project_id
 WHERE w.project_id=$1::uuid AND w.requirement_kind IS NOT NULL AND btrim(coalesce(w.acceptance_criteria,'')) <> ''`+clause+`
 ORDER BY w.rank,w.created_at,w.id`, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []TraceabilityCriterion{}
	for rows.Next() {
		var workItem, text string
		if err := rows.Scan(&workItem, &text); err != nil {
			return nil, err
		}
		index := 0
		for _, line := range strings.Split(strings.ReplaceAll(text, "\r\n", "\n"), "\n") {
			trimmed := strings.TrimSpace(line)
			if trimmed == "" {
				continue
			}
			out = append(out, TraceabilityCriterion{ID: workItem + ":" + strconv.Itoa(index), RequirementID: workItem, WorkItemID: workItem, Index: index, Text: trimmed})
			index++
		}
	}
	return out, rows.Err()
}

// traceabilityChanges returns git branch, commit and pull-request links of requirement work items.
func (s *Store) traceabilityChanges(ctx context.Context, project, organization string) ([]TraceabilityChange, error) {
	clause, args := traceabilityScope(project, organization)
	rows, err := s.pool.Query(ctx, `SELECT l.id::text,l.work_item_id::text,l.link_type,l.external_id,l.title,l.url,l.branch,l.author,i.integration_type,l.created_at
 FROM git_work_item_links l
 JOIN integrations i ON i.id=l.integration_id AND i.project_id=$1::uuid
 JOIN work_items w ON w.id=l.work_item_id AND w.project_id=$1::uuid AND w.requirement_kind IS NOT NULL
 JOIN projects pr ON pr.id=w.project_id
 WHERE l.project_id=$1::uuid AND l.link_type IN ('branch','commit','pull_request')`+clause+`
 ORDER BY l.created_at DESC,l.id LIMIT $`+strconv.Itoa(len(args)+1), append(args, traceabilityNodeLimit)...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []TraceabilityChange{}
	for rows.Next() {
		var change TraceabilityChange
		if err := rows.Scan(&change.ID, &change.WorkItemID, &change.Kind, &change.ExternalID, &change.Title, &change.URL, &change.Branch, &change.Author, &change.Provider, &change.CreatedAt); err != nil {
			return nil, err
		}
		change.RequirementID = change.WorkItemID
		out = append(out, change)
	}
	return out, rows.Err()
}

// traceabilityTestCases returns test cases of requirement work items with real result and bug aggregates.
func (s *Store) traceabilityTestCases(ctx context.Context, project, organization string) ([]TraceabilityTestCase, error) {
	clause, args := traceabilityScope(project, organization)
	limitRef := "$" + strconv.Itoa(len(args)+1)
	rows, err := s.pool.Query(ctx, `SELECT c.id::text,c.work_item_id::text,c.title,c.priority,c.status,c.type,
 coalesce(r.n,0),coalesce(r.failed,0),coalesce(r.bugs,'[]')
 FROM test_cases c
 JOIN work_items w ON w.id=c.work_item_id AND w.project_id=$1::uuid AND w.requirement_kind IS NOT NULL
 JOIN projects pr ON pr.id=w.project_id
 LEFT JOIN LATERAL (
  SELECT count(*) AS n,
         count(*) FILTER (WHERE trr.status IN ('failed','blocked')) AS failed,
         coalesce(json_agg(DISTINCT trr.bug_work_item_id::text) FILTER (WHERE trr.bug_work_item_id IS NOT NULL),'[]'::json)::text AS bugs
  FROM test_run_results trr JOIN test_runs tr ON tr.id=trr.run_id AND tr.project_id=$1::uuid
  WHERE trr.test_case_id=c.id
 ) r ON true
 WHERE c.project_id=$1::uuid`+clause+`
 ORDER BY c.created_at,c.id LIMIT `+limitRef, append(args, traceabilityNodeLimit)...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []TraceabilityTestCase{}
	for rows.Next() {
		var item TraceabilityTestCase
		var bugsJSON string
		if err := rows.Scan(&item.ID, &item.WorkItemID, &item.Title, &item.Priority, &item.Status, &item.Type, &item.ResultCount, &item.FailedOrBlockedResults, &bugsJSON); err != nil {
			return nil, err
		}
		if item.WorkItemID != nil {
			item.RequirementID = *item.WorkItemID
		}
		item.BugIDs = []string{}
		if err := json.Unmarshal([]byte(bugsJSON), &item.BugIDs); err != nil {
			return nil, err
		}
		out = append(out, item)
	}
	return out, rows.Err()
}

// traceabilityDefects merges direct work-item bug links and test-result bug links into requirement defects.
func (s *Store) traceabilityDefects(ctx context.Context, project, organization string) ([]TraceabilityDefect, error) {
	byKey := map[string]*TraceabilityDefect{}
	if err := s.traceabilityLinkedDefects(ctx, project, organization, byKey); err != nil {
		return nil, err
	}
	if err := s.traceabilityResultDefects(ctx, project, organization, byKey); err != nil {
		return nil, err
	}
	keys := make([]string, 0, len(byKey))
	for key := range byKey {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	out := make([]TraceabilityDefect, 0, len(keys))
	for _, key := range keys {
		defect := byKey[key]
		sort.Strings(defect.TestCaseIDs)
		out = append(out, *defect)
	}
	return out, nil
}

func (s *Store) traceabilityLinkedDefects(ctx context.Context, project, organization string, byKey map[string]*TraceabilityDefect) error {
	clause, args := traceabilityScope(project, organization)
	limitRef := "$" + strconv.Itoa(len(args)+1)
	rows, err := s.pool.Query(ctx, `SELECT bug.id::text,req.id::text,bug.title,bug.status,bug.priority,l.link_type
 FROM work_item_links l
 JOIN work_items bug ON bug.id=l.source_id AND bug.project_id=$1::uuid AND bug.type='bug'
 JOIN work_items req ON req.id=l.target_id AND req.project_id=$1::uuid AND req.requirement_kind IS NOT NULL
 JOIN projects pr ON pr.id=req.project_id
 WHERE true`+clause+`
 ORDER BY bug.created_at,bug.id,l.link_type LIMIT `+limitRef, append(args, traceabilityNodeLimit)...)
	if err != nil {
		return err
	}
	defer rows.Close()
	for rows.Next() {
		var defect TraceabilityDefect
		if err := rows.Scan(&defect.ID, &defect.RequirementID, &defect.Title, &defect.Status, &defect.Priority, &defect.LinkType); err != nil {
			return err
		}
		defect.WorkItemID = defect.ID
		defect.Source = "work_item_link"
		defect.TestCaseIDs = []string{}
		byKey[defect.RequirementID+"|"+defect.ID] = &defect
	}
	return rows.Err()
}

func (s *Store) traceabilityResultDefects(ctx context.Context, project, organization string, byKey map[string]*TraceabilityDefect) error {
	clause, args := traceabilityScope(project, organization)
	limitRef := "$" + strconv.Itoa(len(args)+1)
	rows, err := s.pool.Query(ctx, `SELECT DISTINCT bug.id::text,req.id::text,bug.title,bug.status,bug.priority,trr.test_case_id::text
 FROM test_run_results trr
 JOIN test_runs tr ON tr.id=trr.run_id AND tr.project_id=$1::uuid
 JOIN work_items bug ON bug.id=trr.bug_work_item_id AND bug.project_id=$1::uuid
 JOIN test_cases c ON c.id=trr.test_case_id AND c.project_id=$1::uuid
 JOIN work_items req ON req.id=c.work_item_id AND req.project_id=$1::uuid AND req.requirement_kind IS NOT NULL
 JOIN projects pr ON pr.id=req.project_id
 WHERE true`+clause+`
 ORDER BY 1,2,6 LIMIT `+limitRef, append(args, traceabilityNodeLimit)...)
	if err != nil {
		return err
	}
	defer rows.Close()
	for rows.Next() {
		var defect TraceabilityDefect
		var caseID string
		if err := rows.Scan(&defect.ID, &defect.RequirementID, &defect.Title, &defect.Status, &defect.Priority, &caseID); err != nil {
			return err
		}
		key := defect.RequirementID + "|" + defect.ID
		existing, found := byKey[key]
		if !found {
			defect.WorkItemID = defect.ID
			defect.LinkType = "test_result"
			defect.Source = "test_run_result"
			defect.TestCaseIDs = []string{caseID}
			byKey[key] = &defect
			continue
		}
		existing.Source = "work_item_link+test_run_result"
		existing.TestCaseIDs = appendUnique(existing.TestCaseIDs, caseID)
	}
	return rows.Err()
}

func appendUnique(values []string, value string) []string {
	for _, existing := range values {
		if existing == value {
			return values
		}
	}
	return append(values, value)
}

// traceabilityLinks builds deterministic directed edges between the four node kinds and requirements.
func traceabilityLinks(matrix TraceabilityMatrix) []TraceabilityLink {
	links := []TraceabilityLink{}
	for _, criterion := range matrix.AcceptanceCriteria {
		links = append(links, TraceabilityLink{FromKind: "requirement", FromID: criterion.RequirementID, ToKind: "acceptance_criterion", ToID: criterion.ID, Source: "work_item_acceptance_criteria"})
	}
	for _, change := range matrix.Changes {
		links = append(links, TraceabilityLink{FromKind: "requirement", FromID: change.RequirementID, ToKind: "change", ToID: change.ID, Source: "git_work_item_link"})
	}
	for _, testCase := range matrix.TestCases {
		links = append(links, TraceabilityLink{FromKind: "requirement", FromID: testCase.RequirementID, ToKind: "test_case", ToID: testCase.ID, Source: "test_case_work_item"})
	}
	for _, defect := range matrix.Defects {
		links = append(links, TraceabilityLink{FromKind: "requirement", FromID: defect.RequirementID, ToKind: "defect", ToID: defect.ID, Source: defect.Source})
		for _, caseID := range defect.TestCaseIDs {
			links = append(links, TraceabilityLink{FromKind: "test_case", FromID: caseID, ToKind: "defect", ToID: defect.ID, Source: "test_run_result"})
		}
	}
	sort.Slice(links, func(i, j int) bool {
		a, b := links[i], links[j]
		if a.FromKind != b.FromKind {
			return a.FromKind < b.FromKind
		}
		if a.FromID != b.FromID {
			return a.FromID < b.FromID
		}
		if a.ToKind != b.ToKind {
			return a.ToKind < b.ToKind
		}
		if a.ToID != b.ToID {
			return a.ToID < b.ToID
		}
		return a.Source < b.Source
	})
	return links
}
