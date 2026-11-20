package store

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"strings"
	"time"
)

// SearchHit is one cross-entity search result.
type SearchHit struct {
	EntityType    string
	EntityID      string
	Title         string
	SourceVersion *string
	Snippet       *string
	ProjectID     *string
	Status        *string
	UpdatedAt     *time.Time
	Score         float64
}

// SearchWorkItemsRQL runs a compiled RQL query page and returns the total count.
func (s *Store) SearchWorkItemsRQL(
	ctx context.Context, where string, args []any, order string, limit, offset int,
) (int, []WorkItem, error) {
	countSQL := `SELECT count(*) FROM (SELECT w.id FROM work_items w LEFT JOIN projects p ON p.id = w.project_id WHERE ` + where + `) sub`
	var total int
	if err := s.pool.QueryRow(ctx, countSQL, args...).Scan(&total); err != nil {
		return 0, nil, err
	}
	pageArgs := append(append([]any{}, args...), limit, offset)
	query := workItemSelect + ` WHERE ` + where + order +
		fmt.Sprintf(` LIMIT $%d OFFSET $%d`, len(args)+1, len(args)+2)
	rows, err := s.pool.Query(ctx, query, pageArgs...)
	if err != nil {
		return 0, nil, err
	}
	defer rows.Close()
	items := []WorkItem{}
	for rows.Next() {
		var item WorkItem
		if err := rows.Scan(&item.ID, &item.Title, &item.Description, &item.Type, &item.Status,
			&item.Revision, &item.Priority, &item.PortfolioID, &item.TeamID, &item.ProjectID,
			&item.MilestoneID, &item.ParentID, &item.OwnerID, &item.ReporterID, &item.ProjectKey,
			&item.Number, &item.Rank, &item.AcceptanceCriteria, &item.AcceptanceItems,
			&item.ExecutionConstraints, &item.Clarifications, &item.Risk, &item.Tags,
			&item.DueDate, &item.SourceSummary, &item.StartDate, &item.OriginalEstimate,
			&item.RemainingEstimate, &item.CompletionPercentage, &item.StoryPoints,
			&item.Resolution, &item.RequirementKind, &item.BusinessValue, &item.ValueOutcome,
			&item.ValueMetric, &item.Stakeholder, &item.CreatedAt, &item.UpdatedAt,
			&item.Labels); err != nil {
			return 0, nil, err
		}
		items = append(items, item)
	}
	return total, items, rows.Err()
}

// SearchRQLCSV streams the CSV body for an RQL query (export endpoint).
func (s *Store) SearchRQLCSV(ctx context.Context, where string, args []any, order string, limit int) (string, error) {
	pageArgs := append(append([]any{}, args...), limit)
	query := `SELECT w.id::text, p.key, w.number, w.title, w.type, w.status, w.priority, w.story_points,
       w.created_at, w.updated_at` + workItemFrom + ` WHERE ` + where + order +
		fmt.Sprintf(` LIMIT $%d`, len(args)+1)
	rows, err := s.pool.Query(ctx, query, pageArgs...)
	if err != nil {
		return "", err
	}
	defer rows.Close()
	buffer := &strings.Builder{}
	buffer.WriteString("key,title,type,status,priority,story_points,created_at,updated_at\r\n")
	for rows.Next() {
		var (
			id          string
			projectKey  *string
			number      *int
			title       string
			itemType    string
			status      string
			priority    *string
			storyPoints *float64
			createdAt   time.Time
			updatedAt   time.Time
		)
		if err := rows.Scan(&id, &projectKey, &number, &title, &itemType, &status, &priority,
			&storyPoints, &createdAt, &updatedAt); err != nil {
			return "", err
		}
		key := ""
		if projectKey != nil && number != nil {
			key = fmt.Sprintf("%s-%d", *projectKey, *number)
		}
		points := ""
		if storyPoints != nil {
			points = floatText(*storyPoints)
		}
		fields := []string{
			key, title, itemType, status,
			deref(priority), points, pythonTimestamp(createdAt), pythonTimestamp(updatedAt),
		}
		buffer.WriteString(csvRow(fields))
	}
	return buffer.String(), rows.Err()
}

// workItemFrom is the FROM clause shared by read-only queries on work_items.
const workItemFrom = ` FROM work_items w LEFT JOIN projects p ON p.id = w.project_id`

func deref(value *string) string {
	if value == nil {
		return ""
	}
	return *value
}

// floatText renders a float the way Python's str(float) does (3.0, not 3).
func floatText(value float64) string {
	text := fmt.Sprintf("%g", value)
	if !strings.ContainsAny(text, ".eE") {
		text += ".0"
	}
	return text
}

func pythonTimestamp(value time.Time) string {
	if value.Nanosecond() == 0 {
		return value.Format("2006-01-02T15:04:05")
	}
	return value.Format("2006-01-02T15:04:05.000000")
}

func csvRow(fields []string) string {
	cells := make([]string, 0, len(fields))
	for _, field := range fields {
		if strings.ContainsAny(field, ",\"\r\n") {
			cells = append(cells, `"`+strings.ReplaceAll(field, `"`, `""`)+`"`)
			continue
		}
		cells = append(cells, field)
	}
	return strings.Join(cells, ",") + "\r\n"
}

// GlobalSearch ports search.service.global_search across project entities.
func (s *Store) GlobalSearch(
	ctx context.Context, query string, entityTypes []string, projectID string, limit int,
) ([]SearchHit, int, error) {
	types := map[string]bool{}
	for _, candidate := range entityTypes {
		types[candidate] = true
	}
	titleScore, bodyScore := 3.0, 1.5
	if !hasLongWord(query) {
		titleScore, bodyScore = 2.0, 1.0
	}
	hits := []SearchHit{}
	if types["work_item"] {
		found, err := s.searchWorkItems(ctx, query, projectID, limit, titleScore, bodyScore)
		if err != nil {
			return nil, 0, err
		}
		hits = append(hits, found...)
	}
	if types["requirement"] {
		found, err := s.searchRequirements(ctx, query, projectID, limit, titleScore, bodyScore)
		if err != nil {
			return nil, 0, err
		}
		hits = append(hits, found...)
	}
	if types["issue"] {
		found, err := s.searchDefects(ctx, query, projectID, limit, titleScore, bodyScore)
		if err != nil {
			return nil, 0, err
		}
		hits = append(hits, found...)
	}
	if types["wiki_page"] {
		found, err := s.searchWikiPages(ctx, query, projectID, limit, titleScore, bodyScore)
		if err != nil {
			return nil, 0, err
		}
		hits = append(hits, found...)
	}
	if types["comment"] {
		found, err := s.searchComments(ctx, query, projectID, limit)
		if err != nil {
			return nil, 0, err
		}
		hits = append(hits, found...)
	}
	total := len(hits)
	sortHits(hits)
	if len(hits) > limit {
		hits = hits[:limit]
	}
	return hits, total, nil
}

func hasLongWord(query string) bool {
	for _, word := range strings.Fields(query) {
		if len([]rune(word)) > 1 {
			return true
		}
	}
	return false
}

func sortHits(hits []SearchHit) {
	for i := 1; i < len(hits); i++ {
		for j := i; j > 0; j-- {
			if !hits[j].outranks(hits[j-1]) {
				break
			}
			hits[j], hits[j-1] = hits[j-1], hits[j]
		}
	}
}

func (h SearchHit) outranks(other SearchHit) bool {
	if h.Score != other.Score {
		return h.Score > other.Score
	}
	left, right := time.Time{}, time.Time{}
	if h.UpdatedAt != nil {
		left = *h.UpdatedAt
	}
	if other.UpdatedAt != nil {
		right = *other.UpdatedAt
	}
	return left.After(right)
}

func (s *Store) searchWorkItems(
	ctx context.Context, query, projectID string, limit int, titleScore, bodyScore float64,
) ([]SearchHit, error) {
	pattern := "%" + query + "%"
	trimmed := strings.TrimSpace(query)
	conditions := []string{
		`(w.title ILIKE $1 OR w.description ILIKE $1 OR w.acceptance_criteria ILIKE $1 OR ` + keyMatch(trimmed) + `)`,
	}
	rows, err := s.querySearchRows(ctx, `w.id::text, w.title, w.description, w.revision, w.project_id::text, w.status, w.updated_at`,
		conditions, []any{pattern, trimmed}, projectID, limit)
	if err != nil {
		return nil, err
	}
	hits := make([]SearchHit, 0, len(rows))
	for _, row := range rows {
		score := bodyScore
		if strings.Contains(strings.ToLower(row.title), strings.ToLower(query)) {
			score = titleScore
		}
		revision := row.revision
		sourceVersion := fmt.Sprintf("revision:%d", revision)
		hits = append(hits, SearchHit{
			EntityType: "work_item", EntityID: row.id, Title: row.title,
			SourceVersion: &sourceVersion, Snippet: snippet(row.description, query),
			ProjectID: row.projectID, Status: row.status, UpdatedAt: row.updatedAt, Score: score,
		})
	}
	return hits, nil
}

// keyMatch adds the canonical-key and alias match used by keyword search.
func keyMatch(trimmed string) string {
	return `(w.id IN (SELECT wi.id FROM work_items wi JOIN projects pj ON pj.id = wi.project_id WHERE pj.key = split_part($2, '-', 1) AND wi.number::text = split_part($2, '-', 2)) OR w.id IN (SELECT a.work_item_id FROM work_item_key_aliases a WHERE a.key = $2))`
}

func (s *Store) searchRequirements(
	ctx context.Context, query, projectID string, limit int, titleScore, bodyScore float64,
) ([]SearchHit, error) {
	pattern := "%" + query + "%"
	rows, err := s.querySearchRows(ctx, `w.id::text, w.title, w.description, w.revision, w.project_id::text, w.status, w.updated_at`,
		[]string{`(w.requirement_kind IS NOT NULL AND (w.title ILIKE $1 OR w.description ILIKE $1))`},
		[]any{pattern}, projectID, limit)
	if err != nil {
		return nil, err
	}
	hits := make([]SearchHit, 0, len(rows))
	for _, row := range rows {
		score := bodyScore
		if strings.Contains(strings.ToLower(row.title), strings.ToLower(query)) {
			score = titleScore
		}
		sourceVersion := contentVersion("requirement", row.title, row.description)
		hits = append(hits, SearchHit{
			EntityType: "requirement", EntityID: row.id, Title: row.title,
			SourceVersion: &sourceVersion, Snippet: snippet(row.description, query),
			ProjectID: row.projectID, Status: row.status, UpdatedAt: row.updatedAt, Score: score,
		})
	}
	return hits, nil
}

func (s *Store) searchDefects(
	ctx context.Context, query, projectID string, limit int, titleScore, bodyScore float64,
) ([]SearchHit, error) {
	pattern := "%" + query + "%"
	rows, err := s.querySearchRows(ctx, `w.id::text, w.title, w.description, w.revision, w.project_id::text, w.status, w.updated_at`,
		[]string{`(w.type = 'bug' AND (w.title ILIKE $1 OR w.description ILIKE $1))`},
		[]any{pattern}, projectID, limit)
	if err != nil {
		return nil, err
	}
	hits := make([]SearchHit, 0, len(rows))
	for _, row := range rows {
		score := bodyScore
		if strings.Contains(strings.ToLower(row.title), strings.ToLower(query)) {
			score = titleScore
		}
		sourceVersion := contentVersion("work_item", row.title, row.description)
		hits = append(hits, SearchHit{
			EntityType: "work_item", EntityID: row.id, Title: row.title,
			SourceVersion: &sourceVersion, Snippet: snippet(row.description, query),
			ProjectID: row.projectID, Status: row.status, UpdatedAt: row.updatedAt, Score: score,
		})
	}
	return hits, nil
}

type searchRow struct {
	id          string
	title       string
	description *string
	revision    int
	projectID   *string
	status      *string
	updatedAt   *time.Time
}

func (s *Store) querySearchRows(
	ctx context.Context, columns string, conditions []string, args []any, projectID string, limit int,
) ([]searchRow, error) {
	clauses := append([]string{}, conditions...)
	allArgs := append([]any{}, args...)
	if projectID != "" {
		allArgs = append(allArgs, projectID)
		clauses = append(clauses, fmt.Sprintf("w.project_id = $%d::uuid", len(allArgs)))
	}
	allArgs = append(allArgs, limit)
	query := `SELECT ` + columns + workItemFrom + ` WHERE ` + strings.Join(clauses, " AND ") +
		` ORDER BY w.updated_at DESC` + fmt.Sprintf(` LIMIT $%d`, len(allArgs))
	rows, err := s.pool.Query(ctx, query, allArgs...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	found := []searchRow{}
	for rows.Next() {
		var row searchRow
		if err := rows.Scan(&row.id, &row.title, &row.description, &row.revision, &row.projectID,
			&row.status, &row.updatedAt); err != nil {
			return nil, err
		}
		found = append(found, row)
	}
	return found, rows.Err()
}

// QuickSearch ports search.service.quick_search (work items then requirements).
func (s *Store) QuickSearch(ctx context.Context, query, projectID string, limit int) ([]SearchHit, error) {
	pattern := "%" + query + "%"
	hits := []SearchHit{}
	rows, err := s.querySearchRows(ctx,
		`w.id::text, w.title, w.description, w.revision, w.project_id::text, w.status, w.updated_at`,
		[]string{`w.title ILIKE $1`}, []any{pattern}, projectID, 5)
	if err != nil {
		return nil, err
	}
	for _, row := range rows {
		revision := row.revision
		sourceVersion := fmt.Sprintf("revision:%d", revision)
		hits = append(hits, SearchHit{
			EntityType: "work_item", EntityID: row.id, Title: row.title,
			SourceVersion: &sourceVersion, ProjectID: row.projectID, Status: row.status,
			UpdatedAt: row.updatedAt, Score: 2.0,
		})
	}
	rows, err = s.querySearchRows(ctx,
		`w.id::text, w.title, w.description, w.revision, w.project_id::text, w.status, w.updated_at`,
		[]string{`(w.requirement_kind IS NOT NULL AND w.title ILIKE $1)`}, []any{pattern}, projectID, 3)
	if err != nil {
		return nil, err
	}
	for _, row := range rows {
		sourceVersion := contentVersion("requirement", row.title, row.description)
		hits = append(hits, SearchHit{
			EntityType: "requirement", EntityID: row.id, Title: row.title,
			SourceVersion: &sourceVersion, ProjectID: row.projectID, Status: row.status,
			UpdatedAt: row.updatedAt, Score: 2.0,
		})
	}
	for i := 1; i < len(hits); i++ {
		for j := i; j > 0; j-- {
			if !hits[j].outranks(hits[j-1]) {
				break
			}
			hits[j], hits[j-1] = hits[j-1], hits[j]
		}
	}
	if len(hits) > limit {
		hits = hits[:limit]
	}
	return hits, nil
}

// contentVersion reproduces search.service._content_version.
func contentVersion(entityType, title string, body *string) string {
	text := ""
	if body != nil {
		text = *body
	}
	payload := map[string]string{"entity_type": entityType, "title": title, "body": text}
	encoded := encodeOrderedJSON(payload)
	digest := sha256.Sum256([]byte(encoded))
	return "sha256:" + hex.EncodeToString(digest[:])
}

type orderedEntry struct {
	key   string
	value string
}

// encodeOrderedJSON writes a JSON object with sorted keys and no spaces, the
// way Python's json.dumps(sort_keys=True, separators=(",", ":")) does.
func encodeOrderedJSON(payload map[string]string) string {
	buffer := &bytes.Buffer{}
	buffer.WriteString("{")
	keys := []string{"body", "entity_type", "title"}
	for index, key := range keys {
		if index > 0 {
			buffer.WriteString(",")
		}
		encodedKey := encodeJSONString(key)
		encodedValue := encodeJSONString(payload[key])
		buffer.WriteString(encodedKey + ":" + encodedValue)
	}
	buffer.WriteString("}")
	return buffer.String()
}

func encodeJSONString(value string) string {
	buffer := &bytes.Buffer{}
	encoding := json.NewEncoder(buffer)
	encoding.SetEscapeHTML(false)
	if err := encoding.Encode(value); err != nil {
		return `""`
	}
	return strings.TrimRight(buffer.String(), "\n")
}

// snippet reproduces search.service._snippet.
func snippet(text *string, query string) *string {
	if text == nil || *text == "" {
		return nil
	}
	content := *text
	index := strings.Index(strings.ToLower(content), strings.ToLower(query))
	if index < 0 {
		truncated := truncate(content, 200)
		if runeLength(content) > 200 {
			truncated += "..."
		}
		return &truncated
	}
	start := index - 60
	if start < 0 {
		start = 0
	}
	end := index + len(query) + 140
	if end > len(content) {
		end = len(content)
	}
	if start > len(content) {
		start = len(content)
	}
	if end < start {
		end = start
	}
	value := content[start:end]
	if start > 0 {
		value = "..." + value
	}
	if end < len(content) {
		value += "..."
	}
	return &value
}

func runeLength(value string) int { return len([]rune(value)) }

func truncate(value string, limit int) string {
	runes := []rune(value)
	if len(runes) <= limit {
		return value
	}
	return string(runes[:limit])
}
