package store

// F2 (§4.2): render one Work Item as a Markdown task book.
//
// The template, the source mapping and every ordering rule are copied from
// backend/app/work_items/task_book.py, and the byte-for-byte reference is
// backend/tests/fixtures/task_book/expected.md. Rendering is pure: the loader
// below fills TaskBook, so the renderer can be compared without a database.

import (
	"context"
	"encoding/json"
	"errors"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
)

// taskBookUnknown is the single placeholder for a missing or empty value.
const taskBookUnknown = "未知"

// taskBookLinkOrder fixes the dependency section order: blocks first.
var taskBookLinkOrder = [2]string{"blocks", "blocked_by"}

// TaskBookRef is one parent or dependency reference.
type TaskBookRef struct {
	Key         *string
	Title       string
	SameProject bool
}

// TaskBookAcceptanceItem is one structured acceptance checklist entry.
type TaskBookAcceptanceItem struct {
	ID   *string
	Text string
}

// TaskBook holds every value the template renders.
type TaskBook struct {
	Key                  *string
	Title                string
	Revision             int
	Type                 string
	Status               string
	Priority             string
	Owner                *string
	SprintName           *string
	SprintStart          *time.Time
	SprintEnd            *time.Time
	Parent               *TaskBookRef
	Labels               []string
	Description          *string
	ExecutionConstraints *string
	AcceptanceCriteria   *string
	AcceptanceItems      []TaskBookAcceptanceItem
	Questions            []string
	Blocks               []TaskBookRef
	BlockedBy            []TaskBookRef
}

func taskBookValue(value *string) string {
	if value == nil || *value == "" {
		return taskBookUnknown
	}
	return *value
}

// taskBookBody embeds body text verbatim, minus trailing newlines that would
// disturb the fixed block spacing.
func taskBookBody(value *string) string {
	if value == nil || *value == "" {
		return taskBookUnknown
	}
	return strings.TrimRight(*value, "\n")
}

func taskBookDay(value *time.Time) string {
	if value == nil {
		return taskBookUnknown
	}
	return value.Format("2006-01-02")
}

func taskBookKey(ref *TaskBookRef) string {
	if ref.Key == nil || *ref.Key == "" {
		return taskBookUnknown
	}
	return *ref.Key
}

func taskBookReference(ref TaskBookRef) string {
	key := taskBookKey(&ref)
	if ref.SameProject {
		return key + " " + ref.Title
	}
	return key
}

func taskBookItemKey(key *string) string {
	if key == nil || *key == "" {
		return taskBookUnknown
	}
	return *key
}

func taskBookSprint(book TaskBook) string {
	if book.SprintName == nil {
		return taskBookUnknown
	}
	return *book.SprintName + " (" + taskBookDay(book.SprintStart) + " ~ " + taskBookDay(book.SprintEnd) + ")"
}

func taskBookParent(book TaskBook) string {
	if book.Parent == nil {
		return taskBookUnknown
	}
	return taskBookReference(*book.Parent)
}

func taskBookLabels(book TaskBook) string {
	seen := map[string]bool{}
	names := []string{}
	for _, name := range book.Labels {
		if !seen[name] {
			seen[name] = true
			names = append(names, name)
		}
	}
	if len(names) == 0 {
		return taskBookUnknown
	}
	sort.Strings(names)
	return strings.Join(names, ", ")
}

// taskBookAcceptanceOrders entries with an id by id, id-less entries last in
// stored order.
func taskBookAcceptanceLines(book TaskBook) []string {
	identified := make([][2]string, 0, len(book.AcceptanceItems))
	unidentified := []string{}
	for _, entry := range book.AcceptanceItems {
		id := taskBookItemKey(entry.ID)
		line := "- [" + id + "] " + taskBookValue(&entry.Text)
		if entry.ID == nil || *entry.ID == "" {
			unidentified = append(unidentified, line)
			continue
		}
		identified = append(identified, [2]string{*entry.ID, line})
	}
	sort.SliceStable(identified, func(i, j int) bool { return identified[i][0] < identified[j][0] })
	lines := make([]string, 0, len(identified)+len(unidentified))
	for _, entry := range identified {
		lines = append(lines, entry[1])
	}
	return append(lines, unidentified...)
}

func taskBookQuestionLines(book TaskBook) []string {
	lines := make([]string, 0, len(book.Questions))
	for _, question := range book.Questions {
		value := question
		lines = append(lines, "- "+taskBookValue(&value))
	}
	return lines
}

func taskBookDependencyLines(book TaskBook) []string {
	groups := map[string][]TaskBookRef{
		"blocks":     book.Blocks,
		"blocked_by": book.BlockedBy,
	}
	lines := []string{}
	for _, linkType := range taskBookLinkOrder {
		refs := append([]TaskBookRef(nil), groups[linkType]...)
		sort.SliceStable(refs, func(i, j int) bool {
			left, right := taskBookKey(&refs[i]), taskBookKey(&refs[j])
			if left != right {
				return left < right
			}
			return taskBookReference(refs[i]) < taskBookReference(refs[j])
		})
		for _, ref := range refs {
			lines = append(lines, "- "+linkType+": "+taskBookReference(ref))
		}
	}
	return lines
}

func taskBookSection(heading string, lines []string) string {
	body := taskBookUnknown
	if len(lines) > 0 {
		body = strings.Join(lines, "\n")
	}
	return heading + "\n\n" + body
}

// RenderTaskBook renders the frozen Markdown template (§4.2).
func RenderTaskBook(book TaskBook) string {
	key := taskBookItemKey(book.Key)
	meta := []string{
		"- key: " + key,
		"- revision: " + strconv.Itoa(book.Revision),
		"- type: " + book.Type,
		"- status: " + book.Status,
		"- priority: " + book.Priority,
		"- owner: " + taskBookValue(book.Owner),
		"- sprint: " + taskBookSprint(book),
		"- parent: " + taskBookParent(book),
		"- labels: " + taskBookLabels(book),
	}
	blocks := []string{
		"# " + key + " " + book.Title,
		strings.Join(meta, "\n"),
		"## 目标\n\n" + taskBookBody(book.Description),
		"## 来源范围与约束\n\n" + taskBookBody(book.ExecutionConstraints),
		"## 验收标准\n\n" + taskBookBody(book.AcceptanceCriteria) + "\n\n" +
			taskBookSection("### 验收项", taskBookAcceptanceLines(book)),
		taskBookSection("## 未决问题", taskBookQuestionLines(book)),
		taskBookSection("## 依赖", taskBookDependencyLines(book)),
	}
	return strings.Join(blocks, "\n\n") + "\n"
}

// --- loader ---

const taskBookItemSelect = `
SELECT w.id::text, w.title, w.revision, w.type, w.status, w.priority, w.description,
       w.execution_constraints, w.acceptance_criteria, w.acceptance_items,
       w.clarification_questions, w.parent_id::text, w.owner_id::text, w.project_id::text,
       p.key, w.number
FROM work_items w LEFT JOIN projects p ON p.id = w.project_id
WHERE w.id = $1`

// LoadTaskBook reads every value the template needs for one work item.
func (s *Store) LoadTaskBook(ctx context.Context, workItemID string) (TaskBook, error) {
	var book TaskBook
	var rowID string
	var projectID, parentID, ownerID *string
	var projectKey *string
	var number *int
	var acceptanceItems, questions json.RawMessage
	row := s.pool.QueryRow(ctx, taskBookItemSelect, workItemID)
	err := row.Scan(&rowID, &book.Title, &book.Revision, &book.Type, &book.Status,
		&book.Priority, &book.Description, &book.ExecutionConstraints, &book.AcceptanceCriteria,
		&acceptanceItems, &questions, &parentID, &ownerID, &projectID, &projectKey, &number)
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return TaskBook{}, ErrNotFound
		}
		return TaskBook{}, err
	}
	if projectKey != nil && number != nil {
		composed := *projectKey + "-" + strconv.Itoa(*number)
		book.Key = &composed
	}

	if ownerID != nil {
		var owner *string
		if err := s.pool.QueryRow(ctx,
			`SELECT COALESCE(NULLIF(full_name, ''), username) FROM users WHERE id = $1`,
			*ownerID).Scan(&owner); err != nil && !errors.Is(err, pgx.ErrNoRows) {
			return TaskBook{}, err
		}
		book.Owner = owner
	}

	var sprintName *string
	var sprintStart, sprintEnd *time.Time
	if err := s.pool.QueryRow(ctx,
		`SELECT s.name, s.start_date, s.end_date FROM sprint_items si
		 JOIN sprints s ON s.id = si.sprint_id
		 WHERE si.work_item_id = $1 AND s.status IN ('planning', 'active')
		 ORDER BY s.name, s.id LIMIT 1`, workItemID).Scan(&sprintName, &sprintStart, &sprintEnd); err != nil {
		if !errors.Is(err, pgx.ErrNoRows) {
			return TaskBook{}, err
		}
	} else {
		book.SprintName = sprintName
		book.SprintStart = sprintStart
		book.SprintEnd = sprintEnd
	}

	if parentID != nil {
		refs, err := s.taskBookRefs(ctx, []string{*parentID}, projectID)
		if err != nil {
			return TaskBook{}, err
		}
		if ref, ok := refs[*parentID]; ok {
			book.Parent = &ref
		}
	}

	labelRows, err := s.pool.Query(ctx,
		`SELECT l.name FROM work_item_labels wil JOIN labels l ON l.id = wil.label_id
		 WHERE wil.work_item_id = $1`, workItemID)
	if err != nil {
		return TaskBook{}, err
	}
	defer labelRows.Close()
	for labelRows.Next() {
		var name string
		if err := labelRows.Scan(&name); err != nil {
			return TaskBook{}, err
		}
		book.Labels = append(book.Labels, name)
	}
	if err := labelRows.Err(); err != nil {
		return TaskBook{}, err
	}

	if len(acceptanceItems) > 0 {
		var entries []struct {
			ID   *string `json:"id"`
			Text string  `json:"text"`
		}
		if err := json.Unmarshal(acceptanceItems, &entries); err != nil {
			return TaskBook{}, err
		}
		for _, entry := range entries {
			book.AcceptanceItems = append(book.AcceptanceItems, TaskBookAcceptanceItem{ID: entry.ID, Text: entry.Text})
		}
	}
	if len(questions) > 0 {
		var entries []struct {
			Question *string `json:"question"`
		}
		if err := json.Unmarshal(questions, &entries); err != nil {
			return TaskBook{}, err
		}
		for _, entry := range entries {
			book.Questions = append(book.Questions, taskBookValue(entry.Question))
		}
	}

	book.Blocks, book.BlockedBy, err = s.taskBookDependencies(ctx, workItemID, projectID)
	if err != nil {
		return TaskBook{}, err
	}
	return book, nil
}

// taskBookRefs loads the reference fields for the given work item ids.
func (s *Store) taskBookRefs(ctx context.Context, ids []string, sameProjectAs *string) (map[string]TaskBookRef, error) {
	refs := map[string]TaskBookRef{}
	if len(ids) == 0 {
		return refs, nil
	}
	rows, err := s.pool.Query(ctx,
		`SELECT w.id::text, w.title, w.project_id::text, p.key, w.number
		 FROM work_items w LEFT JOIN projects p ON p.id = w.project_id
		 WHERE w.id = ANY($1::uuid[])`, ids)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var id, title string
		var counterpartProject *string
		var projectKey *string
		var number *int
		if err := rows.Scan(&id, &title, &counterpartProject, &projectKey, &number); err != nil {
			return nil, err
		}
		var key *string
		if projectKey != nil && number != nil {
			composed := *projectKey + "-" + strconv.Itoa(*number)
			key = &composed
		}
		refs[id] = TaskBookRef{
			Key:         key,
			Title:       title,
			SameProject: sameProjectAs != nil && counterpartProject != nil && *sameProjectAs == *counterpartProject,
		}
	}
	return refs, rows.Err()
}

// taskBookDependencies splits the item's edges into blocks and blocked_by.
func (s *Store) taskBookDependencies(ctx context.Context, workItemID string, projectID *string) ([]TaskBookRef, []TaskBookRef, error) {
	rows, err := s.pool.Query(ctx,
		`SELECT source_id::text, target_id::text, link_type FROM work_item_links
		 WHERE link_type IN ('blocks', 'blocked_by') AND (source_id = $1 OR target_id = $1)`, workItemID)
	if err != nil {
		return nil, nil, err
	}
	defer rows.Close()
	blockIDs := []string{}
	blockedByIDs := []string{}
	for rows.Next() {
		var sourceID, targetID, linkType string
		if err := rows.Scan(&sourceID, &targetID, &linkType); err != nil {
			return nil, nil, err
		}
		blockerID, blockedID := sourceID, targetID
		if linkType == "blocked_by" {
			blockerID, blockedID = targetID, sourceID
		}
		switch workItemID {
		case blockerID:
			blockIDs = append(blockIDs, blockedID)
		case blockedID:
			blockedByIDs = append(blockedByIDs, blockerID)
		}
	}
	if err := rows.Err(); err != nil {
		return nil, nil, err
	}
	ids := append(append([]string{}, blockIDs...), blockedByIDs...)
	refs, err := s.taskBookRefs(ctx, ids, projectID)
	if err != nil {
		return nil, nil, err
	}
	blocks := []TaskBookRef{}
	for _, id := range blockIDs {
		if ref, ok := refs[id]; ok {
			blocks = append(blocks, ref)
		}
	}
	blockedBy := []TaskBookRef{}
	for _, id := range blockedByIDs {
		if ref, ok := refs[id]; ok {
			blockedBy = append(blockedBy, ref)
		}
	}
	return blocks, blockedBy, nil
}
