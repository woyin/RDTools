package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/url"
	"regexp"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/jackc/pgx/v5"
)

// CodingContext is the read-only, bounded bundle assembled for an AI coding
// agent working on one work item. Every section records its source and whether
// content was truncated or redacted.
type CodingContext struct {
	WorkItemID     string                  `json:"work_item_id"`
	ProjectID      *string                 `json:"project_id"`
	Revision       int                     `json:"revision"`
	GeneratedAt    time.Time               `json:"generated_at"`
	WorkItem       CodingContextWorkItem   `json:"work_item"`
	Spec           CodingContextSpec       `json:"spec"`
	Acceptance     CodingContextAcceptance `json:"acceptance"`
	Wiki           CodingContextWiki       `json:"wiki"`
	SharedContexts []CodingContextShared   `json:"shared_contexts"`
	Decisions      []CodingContextShared   `json:"decisions"`
	Defects        []CodingContextDefect   `json:"defects"`
	Sources        []CodingContextSource   `json:"sources"`
	Limits         CodingContextLimits     `json:"limits"`
	Truncated      bool                    `json:"truncated"`
	Redacted       bool                    `json:"redacted"`
}

// CodingContextLimits records the item and character bounds applied to a bundle.
type CodingContextLimits struct {
	MaxItems int `json:"max_items"`
	MaxChars int `json:"max_chars"`
}

// CodingContextSource identifies one provenance entry contributing to a bundle.
type CodingContextSource struct {
	Type  string `json:"type"`
	ID    string `json:"id,omitempty"`
	Title string `json:"title,omitempty"`
	URL   string `json:"url,omitempty"`
}

// CodingContextWorkItem is the sanitized work-item section of a bundle.
type CodingContextWorkItem struct {
	ID          string  `json:"id"`
	Title       string  `json:"title"`
	Description string  `json:"description"`
	Type        string  `json:"type"`
	Status      string  `json:"status"`
	Priority    string  `json:"priority"`
	ProjectID   *string `json:"project_id"`
	Revision    int     `json:"revision"`
	Source      string  `json:"source"`
	Truncated   bool    `json:"truncated"`
	Redacted    bool    `json:"redacted"`
}

// CodingContextSpec is the sanitized spec-gate section of a bundle.
type CodingContextSpec struct {
	Source             string   `json:"source"`
	WorkItemID         string   `json:"work_item_id"`
	ProjectID          string   `json:"project_id"`
	ProblemStatement   string   `json:"problem_statement"`
	AcceptanceCriteria string   `json:"acceptance_criteria"`
	NonGoals           string   `json:"non_goals"`
	SuccessMetrics     string   `json:"success_metrics"`
	ContextLinks       []string `json:"context_links"`
	AIInvolvement      string   `json:"ai_involvement"`
	AIToolUsed         string   `json:"ai_tool_used"`
	MissingFields      []string `json:"missing_fields"`
	Ready              bool     `json:"ready"`
	Revision           int      `json:"revision"`
	Truncated          bool     `json:"truncated"`
	Redacted           bool     `json:"redacted"`
}

// CodingContextEvidence is one acceptance-evidence row in a bundle.
type CodingContextEvidence struct {
	ID         string  `json:"id"`
	Kind       string  `json:"kind"`
	Title      string  `json:"title"`
	URL        *string `json:"url"`
	SHA        *string `json:"sha"`
	TestName   string  `json:"test_name"`
	TestStatus string  `json:"test_status"`
	Verdict    string  `json:"verdict"`
	Note       string  `json:"note"`
	Source     string  `json:"source"`
	CreatedAt  string  `json:"created_at"`
	Truncated  bool    `json:"truncated"`
	Redacted   bool    `json:"redacted"`
}

// CodingContextAcceptance is the acceptance-criteria and evidence section.
type CodingContextAcceptance struct {
	Source            string                  `json:"source"`
	WorkItemCriteria  string                  `json:"work_item_criteria"`
	SpecCriteria      string                  `json:"spec_criteria"`
	AcceptanceItems   any                     `json:"acceptance_items"`
	Evidence          []CodingContextEvidence `json:"evidence"`
	EvidenceTruncated bool                    `json:"evidence_truncated"`
	Truncated         bool                    `json:"truncated"`
	Redacted          bool                    `json:"redacted"`
}

// CodingContextWiki is the wiki-page section of a bundle.
type CodingContextWiki struct {
	Source    string                  `json:"source"`
	Items     []CodingContextWikiItem `json:"items"`
	Links     []string                `json:"links"`
	Truncated bool                    `json:"truncated"`
}

// CodingContextWikiItem is one sanitized wiki page in a bundle.
type CodingContextWikiItem struct {
	ID        string `json:"id"`
	SpaceID   string `json:"space_id"`
	Title     string `json:"title"`
	Content   string `json:"content"`
	URL       string `json:"url,omitempty"`
	Source    string `json:"source"`
	Truncated bool   `json:"truncated"`
	Redacted  bool   `json:"redacted"`
}

// CodingContextShared is one sanitized shared-context or decision entry.
type CodingContextShared struct {
	ID        string  `json:"id"`
	Title     string  `json:"title"`
	Category  string  `json:"category"`
	Content   string  `json:"content"`
	SourceURL string  `json:"source_url"`
	Scope     string  `json:"scope"`
	ProjectID *string `json:"project_id"`
	Version   int     `json:"version"`
	Source    string  `json:"source"`
	Truncated bool    `json:"truncated"`
	Redacted  bool    `json:"redacted"`
}

// CodingContextDefect is one linked defect in a bundle.
type CodingContextDefect struct {
	ID        string `json:"id"`
	Number    *int   `json:"number"`
	Title     string `json:"title"`
	Type      string `json:"type"`
	Status    string `json:"status"`
	Priority  string `json:"priority"`
	LinkType  string `json:"link_type"`
	Source    string `json:"source"`
	Truncated bool   `json:"truncated"`
	Redacted  bool   `json:"redacted"`
}

var (
	codingContextUUIDPattern = regexp.MustCompile(`[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}`)
	codingPrivateKeyPattern  = regexp.MustCompile(`(?s)-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----`)
	codingBearerPattern      = regexp.MustCompile(`(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}`)
	codingJWTPattern         = regexp.MustCompile(`\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b`)
	codingAWSPattern         = regexp.MustCompile(`\b(?:AKIA|ASIA)[0-9A-Z]{16}\b`)
	codingGitHubPattern      = regexp.MustCompile(`\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b`)
	codingOpenAIPattern      = regexp.MustCompile(`\bsk-(?:proj-)?[A-Za-z0-9_-]{16,}\b`)
	codingSlackPattern       = regexp.MustCompile(`\bxox[baprs]-[A-Za-z0-9-]{10,}\b`)
	codingSecretAssign       = regexp.MustCompile(`(?i)\b(password|passwd|pwd|secret|api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|private[_-]?key|token)\b\s*[:=]\s*("[^"]*"|'[^']*'|[^\s,;]+)`)
	codingEmailPattern       = regexp.MustCompile(`[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}`)
	codingPhonePattern       = regexp.MustCompile(`\b1[3-9][0-9]{9}\b`)
	codingIDCardPattern      = regexp.MustCompile(`\b[0-9]{17}[0-9Xx]\b`)
)

func codingContextBounds(limit, maxChars int) (int, int) {
	if limit <= 0 {
		limit = 8
	}
	if limit > 20 {
		limit = 20
	}
	if maxChars <= 0 {
		maxChars = 1500
	}
	if maxChars < 100 {
		maxChars = 100
	}
	if maxChars > 8000 {
		maxChars = 8000
	}
	return limit, maxChars
}

// RedactCodingContextText removes common secret and PII shapes before content
// is returned to an AI coding client.
func RedactCodingContextText(value string) (string, bool) {
	out := value
	redacted := false
	replace := func(pattern *regexp.Regexp, replacement string) {
		if pattern.MatchString(out) {
			out = pattern.ReplaceAllString(out, replacement)
			redacted = true
		}
	}
	replace(codingPrivateKeyPattern, "[REDACTED_PRIVATE_KEY]")
	replace(codingBearerPattern, "Bearer [REDACTED]")
	replace(codingJWTPattern, "[REDACTED_JWT]")
	replace(codingAWSPattern, "[REDACTED_AWS_KEY]")
	replace(codingGitHubPattern, "[REDACTED_GITHUB_TOKEN]")
	replace(codingOpenAIPattern, "[REDACTED_API_KEY]")
	replace(codingSlackPattern, "[REDACTED_SLACK_TOKEN]")
	if codingSecretAssign.MatchString(out) {
		out = codingSecretAssign.ReplaceAllString(out, "${1}=[REDACTED]")
		redacted = true
	}
	replace(codingEmailPattern, "[REDACTED_EMAIL]")
	replace(codingPhonePattern, "[REDACTED_PHONE]")
	replace(codingIDCardPattern, "[REDACTED_ID]")
	return out, redacted
}

func codingContextText(value string, maxChars int) (string, bool, bool) {
	clean, redacted := RedactCodingContextText(value)
	if utf8.RuneCountInString(clean) <= maxChars {
		return clean, false, redacted
	}
	if maxChars <= 1 {
		return "…", true, redacted
	}
	runes := []rune(clean)
	return string(runes[:maxChars-1]) + "…", true, redacted
}

func codingContextSanitizeAny(value any, maxChars int) (any, bool, bool) {
	switch typed := value.(type) {
	case string:
		clean, truncated, redacted := codingContextText(typed, maxChars)
		return clean, truncated, redacted
	case []any:
		out := make([]any, len(typed))
		truncated, redacted := false, false
		for i, entry := range typed {
			clean, t, r := codingContextSanitizeAny(entry, maxChars)
			out[i] = clean
			truncated = truncated || t
			redacted = redacted || r
		}
		return out, truncated, redacted
	case map[string]any:
		out := make(map[string]any, len(typed))
		truncated, redacted := false, false
		for key, entry := range typed {
			cleanKey, _, _ := codingContextText(key, maxChars)
			clean, t, r := codingContextSanitizeAny(entry, maxChars)
			out[cleanKey] = clean
			truncated = truncated || t
			redacted = redacted || r
		}
		return out, truncated, redacted
	default:
		return value, false, false
	}
}

func codingContextLinkIDs(values ...string) ([]string, []string) {
	seenIDs := map[string]bool{}
	seenTokens := map[string]bool{}
	ids := []string{}
	tokens := []string{}
	addToken := func(raw string) {
		raw = strings.TrimSpace(raw)
		if raw == "" {
			return
		}
		lower := strings.ToLower(raw)
		if !seenTokens[lower] {
			seenTokens[lower] = true
			tokens = append(tokens, lower)
		}
	}
	for _, value := range values {
		for _, match := range codingContextUUIDPattern.FindAllString(value, -1) {
			lower := strings.ToLower(match)
			if !seenIDs[lower] {
				seenIDs[lower] = true
				ids = append(ids, lower)
			}
		}
		for _, field := range strings.Fields(value) {
			field = strings.TrimSpace(strings.Trim(field, "<>\"'()[]{}"))
			if field == "" || !strings.Contains(field, "/") {
				continue
			}
			if parsed, err := url.Parse(field); err == nil {
				if parsed.Path != "" {
					segments := strings.Split(strings.Trim(parsed.Path, "/"), "/")
					for _, segment := range segments {
						if segment != "" && !codingContextUUIDPattern.MatchString(segment) {
							addToken(segment)
						}
					}
				}
				if parsed.Host != "" {
					addToken(parsed.Host)
				}
			}
		}
	}
	return ids, tokens
}

// codingContextAccumulator tracks whether any section truncated or redacted content.
type codingContextAccumulator struct {
	truncated bool
	redacted  bool
}

// newCodingContext initializes a bundle with its bounded empty sections.
func newCodingContext(item WorkItem, limit, maxChars int) CodingContext {
	return CodingContext{
		WorkItemID:     item.ID,
		ProjectID:      item.ProjectID,
		Revision:       item.Revision,
		GeneratedAt:    time.Now().UTC(),
		SharedContexts: []CodingContextShared{},
		Decisions:      []CodingContextShared{},
		Defects:        []CodingContextDefect{},
		Sources:        []CodingContextSource{},
		Limits:         CodingContextLimits{MaxItems: limit, MaxChars: maxChars},
		Spec: CodingContextSpec{
			Source: "work_item_spec_gate", WorkItemID: item.ID,
			ContextLinks: []string{}, MissingFields: []string{},
		},
		Acceptance: CodingContextAcceptance{
			Source: "work_item_acceptance_evidence", Evidence: []CodingContextEvidence{},
		},
		Wiki: CodingContextWiki{Source: "wiki_page", Items: []CodingContextWikiItem{}, Links: []string{}},
	}
}

// fillCodingContextWorkItem populates the sanitized work-item section.
func fillCodingContextWorkItem(out *CodingContext, item WorkItem, maxChars int, acc *codingContextAccumulator) {
	title, titleTrunc, titleRed := codingContextText(item.Title, maxChars)
	desc := ""
	descTrunc, descRed := false, false
	if item.Description != nil {
		desc, descTrunc, descRed = codingContextText(*item.Description, maxChars)
	}
	out.WorkItem = CodingContextWorkItem{
		ID: item.ID, Title: title, Description: desc, Type: item.Type, Status: item.Status,
		Priority: item.Priority, ProjectID: item.ProjectID, Revision: item.Revision,
		Source: "work_item", Truncated: titleTrunc || descTrunc, Redacted: titleRed || descRed,
	}
	acc.truncated = acc.truncated || out.WorkItem.Truncated
	acc.redacted = acc.redacted || out.WorkItem.Redacted
	out.Sources = append(out.Sources, CodingContextSource{Type: "work_item", ID: item.ID, Title: title})
}

// loadCodingContextSpec fills the spec-gate section when the item belongs to a project.
func (s *Store) loadCodingContextSpec(ctx context.Context, out *CodingContext, item WorkItem, maxChars int, acc *codingContextAccumulator) error {
	if item.ProjectID == nil {
		return nil
	}
	gate, err := s.GetWorkItemSpecGate(ctx, item.ID)
	if err != nil {
		if errors.Is(err, ErrNotFound) {
			return nil
		}
		return err
	}
	out.Spec.ProjectID = gate.ProjectID
	out.Spec.Revision = gate.Revision
	out.Spec.Ready = gate.Ready
	out.Spec.MissingFields = append([]string{}, gate.MissingFields...)
	out.Spec.AIInvolvement = gate.AIInvolvement
	fields := []struct {
		dst *string
		src string
	}{
		{&out.Spec.ProblemStatement, gate.ProblemStatement},
		{&out.Spec.AcceptanceCriteria, gate.AcceptanceCriteria},
		{&out.Spec.NonGoals, gate.NonGoals},
		{&out.Spec.SuccessMetrics, gate.SuccessMetrics},
		{&out.Spec.AIToolUsed, gate.AIToolUsed},
	}
	for _, field := range fields {
		clean, trunc, red := codingContextText(field.src, maxChars)
		*field.dst = clean
		out.Spec.Truncated = out.Spec.Truncated || trunc
		out.Spec.Redacted = out.Spec.Redacted || red
	}
	for _, link := range gate.ContextLinks {
		clean, trunc, red := codingContextText(link, maxChars)
		out.Spec.ContextLinks = append(out.Spec.ContextLinks, clean)
		out.Spec.Truncated = out.Spec.Truncated || trunc
		out.Spec.Redacted = out.Spec.Redacted || red
	}
	acc.truncated = acc.truncated || out.Spec.Truncated
	acc.redacted = acc.redacted || out.Spec.Redacted
	out.Sources = append(out.Sources, CodingContextSource{Type: "work_item_spec_gate", ID: item.ID, Title: "spec gate"})
	return nil
}

// loadCodingContextAcceptance fills criteria, items and evidence for the item.
func (s *Store) loadCodingContextAcceptance(ctx context.Context, out *CodingContext, item WorkItem, limit, maxChars int, acc *codingContextAccumulator) error {
	if item.AcceptanceCriteria != nil {
		clean, trunc, red := codingContextText(*item.AcceptanceCriteria, maxChars)
		out.Acceptance.WorkItemCriteria = clean
		out.Acceptance.Truncated = out.Acceptance.Truncated || trunc
		out.Acceptance.Redacted = out.Acceptance.Redacted || red
	}
	out.Acceptance.SpecCriteria = out.Spec.AcceptanceCriteria
	if len(item.AcceptanceItems) > 0 && string(item.AcceptanceItems) != "null" {
		var parsed any
		if err := json.Unmarshal(item.AcceptanceItems, &parsed); err == nil {
			clean, trunc, red := codingContextSanitizeAny(parsed, maxChars)
			out.Acceptance.AcceptanceItems = clean
			out.Acceptance.Truncated = out.Acceptance.Truncated || trunc
			out.Acceptance.Redacted = out.Acceptance.Redacted || red
		}
	}
	if item.ProjectID != nil {
		if err := s.loadCodingContextEvidence(ctx, out, item, limit, maxChars); err != nil {
			return err
		}
	}
	acc.truncated = acc.truncated || out.Acceptance.Truncated || out.Acceptance.EvidenceTruncated
	acc.redacted = acc.redacted || out.Acceptance.Redacted
	return nil
}

// scanCodingContextEvidence scans and sanitizes one acceptance-evidence row.
func scanCodingContextEvidence(row pgx.Row, maxChars int) (CodingContextEvidence, error) {
	var ev CodingContextEvidence
	var createdAt time.Time
	var rawURL, rawSHA string
	if err := row.Scan(&ev.ID, &ev.Kind, &rawURL, &ev.Title, &rawSHA, &ev.TestName, &ev.TestStatus, &ev.Verdict, &ev.Note, &createdAt); err != nil {
		return ev, err
	}
	ev.Source = "work_item_acceptance_evidence"
	ev.CreatedAt = createdAt.UTC().Format(time.RFC3339)
	texts := []struct {
		dst *string
		src string
	}{
		{&ev.Title, ev.Title}, {&ev.TestName, ev.TestName}, {&ev.TestStatus, ev.TestStatus},
		{&ev.Verdict, ev.Verdict}, {&ev.Note, ev.Note},
	}
	for _, field := range texts {
		clean, trunc, red := codingContextText(field.src, maxChars)
		*field.dst = clean
		ev.Truncated = ev.Truncated || trunc
		ev.Redacted = ev.Redacted || red
	}
	if rawURL != "" {
		clean, trunc, red := codingContextText(rawURL, maxChars)
		ev.URL = &clean
		ev.Truncated = ev.Truncated || trunc
		ev.Redacted = ev.Redacted || red
	}
	if rawSHA != "" {
		clean, trunc, red := codingContextText(rawSHA, maxChars)
		ev.SHA = &clean
		ev.Truncated = ev.Truncated || trunc
		ev.Redacted = ev.Redacted || red
	}
	return ev, nil
}

// loadCodingContextEvidence fills bounded acceptance evidence scoped to the project.
func (s *Store) loadCodingContextEvidence(ctx context.Context, out *CodingContext, item WorkItem, limit, maxChars int) error {
	rows, err := s.pool.Query(ctx, `
SELECT e.id::text, e.kind, COALESCE(e.url,''), COALESCE(e.title,''), COALESCE(e.sha,''),
       COALESCE(e.test_name,''), COALESCE(e.test_status,''), COALESCE(e.verdict,''),
       COALESCE(e.note,''), e.created_at
FROM work_item_acceptance_evidence e
JOIN work_items w ON w.id=e.work_item_id
WHERE e.work_item_id=$1::uuid AND w.project_id=$2::uuid
ORDER BY e.created_at DESC, e.id DESC
LIMIT $3`, item.ID, *item.ProjectID, limit)
	if err != nil {
		return err
	}
	defer rows.Close()
	for rows.Next() {
		ev, err := scanCodingContextEvidence(rows, maxChars)
		if err != nil {
			return err
		}
		out.Acceptance.Evidence = append(out.Acceptance.Evidence, ev)
		out.Acceptance.Truncated = out.Acceptance.Truncated || ev.Truncated
		out.Acceptance.Redacted = out.Acceptance.Redacted || ev.Redacted
	}
	if err := rows.Err(); err != nil {
		return err
	}
	if len(out.Acceptance.Evidence) == limit {
		out.Acceptance.EvidenceTruncated = true
	}
	return nil
}

// scanCodingContextWikiPage scans and sanitizes one wiki-page row.
func scanCodingContextWikiPage(row pgx.Row, maxChars int, links []string) (CodingContextWikiItem, error) {
	var page CodingContextWikiItem
	if err := row.Scan(&page.ID, &page.SpaceID, &page.Title, &page.Content); err != nil {
		return page, err
	}
	page.Source = "wiki_page"
	cleanTitle, truncTitle, redTitle := codingContextText(page.Title, maxChars)
	cleanContent, truncContent, redContent := codingContextText(page.Content, maxChars)
	page.Title = cleanTitle
	page.Content = cleanContent
	page.Truncated = truncTitle || truncContent
	page.Redacted = redTitle || redContent
	for _, link := range links {
		if strings.Contains(strings.ToLower(link), strings.ToLower(page.ID)) {
			clean, _, _ := codingContextText(link, maxChars)
			page.URL = clean
			break
		}
	}
	return page, nil
}

// loadCodingContextWiki fills wiki pages linked to the item within its project.
func (s *Store) loadCodingContextWiki(ctx context.Context, out *CodingContext, item WorkItem, limit, maxChars int, acc *codingContextAccumulator) error {
	out.Wiki.Links = append(out.Wiki.Links, out.Spec.ContextLinks...)
	if item.ProjectID == nil {
		return nil
	}
	values := []string{out.Spec.ProblemStatement, out.Spec.AcceptanceCriteria, out.Spec.NonGoals, out.Spec.SuccessMetrics}
	values = append(values, out.Spec.ContextLinks...)
	if item.Description != nil {
		values = append(values, *item.Description)
	}
	if item.AcceptanceCriteria != nil {
		values = append(values, *item.AcceptanceCriteria)
	}
	values = append(values, item.Title)
	ids, tokens := codingContextLinkIDs(values...)
	if len(tokens) == 0 {
		tokens = []string{strings.ToLower(strings.TrimSpace(item.Title))}
	}
	rows, err := s.pool.Query(ctx, `
SELECT p.id::text, p.space_id::text, p.title, COALESCE(p.content,'')
FROM wiki_pages p
JOIN wiki_spaces s ON s.id=p.space_id
WHERE s.project_id=$1::uuid AND NOT p.is_archived
  AND (p.id::text = ANY($2::text[]) OR lower(p.title) = ANY($3::text[]))
ORDER BY p.updated_at DESC, p.id DESC
LIMIT $4`, *item.ProjectID, ids, tokens, limit)
	if err != nil {
		return err
	}
	defer rows.Close()
	for rows.Next() {
		page, err := scanCodingContextWikiPage(rows, maxChars, out.Wiki.Links)
		if err != nil {
			return err
		}
		out.Wiki.Items = append(out.Wiki.Items, page)
		out.Wiki.Truncated = out.Wiki.Truncated || page.Truncated
		acc.truncated = acc.truncated || page.Truncated
		acc.redacted = acc.redacted || page.Redacted
		out.Sources = append(out.Sources, CodingContextSource{Type: "wiki_page", ID: page.ID, Title: page.Title, URL: page.URL})
	}
	if err := rows.Err(); err != nil {
		return err
	}
	if len(out.Wiki.Items) == limit {
		out.Wiki.Truncated = true
		acc.truncated = true
	}
	return nil
}

// codingContextPortfolioID resolves the item's effective portfolio, preferring an explicit item value.
func (s *Store) codingContextPortfolioID(ctx context.Context, item WorkItem) (string, error) {
	portfolioID := ""
	if item.ProjectID != nil {
		err := s.pool.QueryRow(ctx, `SELECT COALESCE(portfolio_id::text,'') FROM projects WHERE id=$1::uuid`, *item.ProjectID).Scan(&portfolioID)
		if err != nil && !errors.Is(err, pgx.ErrNoRows) {
			return "", err
		}
	}
	if item.PortfolioID != nil && *item.PortfolioID != "" {
		portfolioID = *item.PortfolioID
	}
	return portfolioID, nil
}

// codingContextSharedQuery builds the shared-context visibility query and arguments.
func codingContextSharedQuery(item WorkItem, portfolioID string, limit int) (string, []any) {
	query := `SELECT ` + sharedContextColumns + ` FROM shared_contexts WHERE is_active=true`
	args := []any{}
	conds := []string{}
	if item.ProjectID != nil {
		args = append(args, *item.ProjectID)
		conds = append(conds, fmt.Sprintf("project_id=$%d::uuid", len(args)))
	}
	if portfolioID != "" {
		args = append(args, portfolioID)
		conds = append(conds, fmt.Sprintf("(portfolio_id=$%d::uuid AND project_id IS NULL)", len(args)))
	}
	conds = append(conds, "(project_id IS NULL AND portfolio_id IS NULL)")
	query += " AND (" + strings.Join(conds, " OR ") + ")"
	args = append(args, limit)
	query += fmt.Sprintf(" ORDER BY updated_at DESC, id DESC LIMIT $%d", len(args))
	return query, args
}

// codingContextSharedScope classifies a shared context as project, portfolio or global.
func codingContextSharedScope(sc SharedContext, item WorkItem, portfolioID string) string {
	if sc.ProjectID != nil && item.ProjectID != nil && *sc.ProjectID == *item.ProjectID {
		return "project"
	}
	if sc.ProjectID == nil && sc.PortfolioID != nil && portfolioID != "" && *sc.PortfolioID == portfolioID {
		return "portfolio"
	}
	return "global"
}

// codingContextSharedEntry sanitizes one shared-context row into a bundle entry.
func codingContextSharedEntry(sc SharedContext, item WorkItem, portfolioID string, maxChars int) CodingContextShared {
	cleanTitle, truncTitle, redTitle := codingContextText(sc.Title, maxChars)
	cleanContent, truncContent, redContent := codingContextText(sc.Content, maxChars)
	cleanURL, truncURL, redURL := codingContextText(sc.SourceURL, maxChars)
	cleanCategory, _, _ := codingContextText(sc.Category, maxChars)
	return CodingContextShared{
		ID: sc.ID, Title: cleanTitle, Category: cleanCategory, Content: cleanContent,
		SourceURL: cleanURL, Scope: codingContextSharedScope(sc, item, portfolioID), ProjectID: sc.ProjectID, Version: sc.Version,
		Source:    "shared_context",
		Truncated: truncTitle || truncContent || truncURL,
		Redacted:  redTitle || redContent || redURL,
	}
}

// loadCodingContextShared fills shared contexts and decisions visible to the item's project scope.
func (s *Store) loadCodingContextShared(ctx context.Context, out *CodingContext, item WorkItem, limit, maxChars int, acc *codingContextAccumulator) error {
	portfolioID, err := s.codingContextPortfolioID(ctx, item)
	if err != nil {
		return err
	}
	query, args := codingContextSharedQuery(item, portfolioID, limit)
	rows, err := s.pool.Query(ctx, query, args...)
	if err != nil {
		return err
	}
	defer rows.Close()
	for rows.Next() {
		sc, err := scanSharedContext(rows)
		if err != nil {
			return err
		}
		entry := codingContextSharedEntry(sc, item, portfolioID, maxChars)
		out.SharedContexts = append(out.SharedContexts, entry)
		if entry.Category == "architecture" || entry.Category == "api_contract" || entry.Category == "decision" || entry.Category == "tech_decision" {
			out.Decisions = append(out.Decisions, entry)
		}
		out.Sources = append(out.Sources, CodingContextSource{Type: "shared_context", ID: entry.ID, Title: entry.Title, URL: entry.SourceURL})
		acc.truncated = acc.truncated || entry.Truncated
		acc.redacted = acc.redacted || entry.Redacted
	}
	if err := rows.Err(); err != nil {
		return err
	}
	if len(out.SharedContexts) == limit {
		acc.truncated = true
	}
	return nil
}

// loadCodingContextDefects fills linked defects in the item's project, filtered by visibility.
func (s *Store) loadCodingContextDefects(ctx context.Context, out *CodingContext, item WorkItem, viewerID string, isAdmin bool, limit, maxChars int, acc *codingContextAccumulator) error {
	if item.ProjectID == nil {
		return nil
	}
	args := []any{item.ID, *item.ProjectID}
	visibility := ""
	if !isAdmin {
		args = append(args, viewerID)
		visibility = " AND " + visibilityClauseForAlias("w", fmt.Sprintf("$%d", len(args)))
	}
	args = append(args, limit)
	query := fmt.Sprintf(`
SELECT w.id::text, w.number, w.title, w.type, w.status, w.priority, l.link_type
FROM work_item_links l
JOIN work_items w ON w.id = CASE WHEN l.source_id=$1::uuid THEN l.target_id ELSE l.source_id END
WHERE (l.source_id=$1::uuid OR l.target_id=$1::uuid)
  AND w.id <> $1::uuid
  AND w.project_id=$2::uuid
  AND w.type IN ('bug','defect')%s
ORDER BY w.created_at DESC, w.id DESC
LIMIT $%d`, visibility, len(args))
	rows, err := s.pool.Query(ctx, query, args...)
	if err != nil {
		return err
	}
	defer rows.Close()
	for rows.Next() {
		var defect CodingContextDefect
		var titleValue string
		if err := rows.Scan(&defect.ID, &defect.Number, &titleValue, &defect.Type, &defect.Status, &defect.Priority, &defect.LinkType); err != nil {
			return err
		}
		clean, trunc, red := codingContextText(titleValue, maxChars)
		defect.Title = clean
		defect.Source = "work_item_link"
		defect.Truncated = trunc
		defect.Redacted = red
		out.Defects = append(out.Defects, defect)
		out.Sources = append(out.Sources, CodingContextSource{Type: "work_item_link", ID: defect.ID, Title: defect.Title})
		acc.truncated = acc.truncated || defect.Truncated
		acc.redacted = acc.redacted || defect.Redacted
	}
	if err := rows.Err(); err != nil {
		return err
	}
	if len(out.Defects) == limit {
		acc.truncated = true
	}
	return nil
}

// CodingContext assembles bounded context for one already-authorized work item.
// The caller must have checked work-item view access; this function still
// scopes every query to the item's project and visibility rules.
func (s *Store) CodingContext(ctx context.Context, item WorkItem, viewerID string, isAdmin bool, limit, maxChars int) (CodingContext, error) {
	limit, maxChars = codingContextBounds(limit, maxChars)
	out := newCodingContext(item, limit, maxChars)
	acc := &codingContextAccumulator{}
	fillCodingContextWorkItem(&out, item, maxChars, acc)
	if err := s.loadCodingContextSpec(ctx, &out, item, maxChars, acc); err != nil {
		return CodingContext{}, err
	}
	if err := s.loadCodingContextAcceptance(ctx, &out, item, limit, maxChars, acc); err != nil {
		return CodingContext{}, err
	}
	out.Sources = append(out.Sources, CodingContextSource{Type: "work_item_acceptance_evidence", ID: item.ID, Title: "acceptance"})
	if err := s.loadCodingContextWiki(ctx, &out, item, limit, maxChars, acc); err != nil {
		return CodingContext{}, err
	}
	if err := s.loadCodingContextShared(ctx, &out, item, limit, maxChars, acc); err != nil {
		return CodingContext{}, err
	}
	if err := s.loadCodingContextDefects(ctx, &out, item, viewerID, isAdmin, limit, maxChars, acc); err != nil {
		return CodingContext{}, err
	}
	out.Truncated = acc.truncated
	out.Redacted = acc.redacted
	return out, nil
}

// visibilityClauseForAlias mirrors authz.VisibilityClause for a table alias.
func visibilityClauseForAlias(alias, ref string) string {
	return "(" + alias + ".reporter_id = " + ref + "::uuid OR " + alias + ".project_id IN " +
		"(SELECT pr.id FROM projects pr WHERE pr.owner_id = " + ref + "::uuid) OR " +
		alias + ".project_id IN (SELECT pm.project_id FROM project_members pm WHERE pm.user_id = " +
		ref + "::uuid))"
}
