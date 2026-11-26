package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strconv"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"

	"github.com/woyin/RDTools/backend-go/internal/rql"
)

// ErrFilterNotFound marks a missing saved filter.
var ErrFilterNotFound = errors.New("saved filter not found")

// FilterCondition is one legacy filter condition.
type FilterCondition struct {
	Field    string `json:"field"`
	Operator string `json:"operator"`
	Value    any    `json:"value"`
}

// SavedFilter is one stored filter row.
type SavedFilter struct {
	ID         string
	Name       string
	OwnerID    string
	ProjectID  *string
	IsShared   bool
	Favorite   bool
	RQL        *string
	Conditions string
	Sort       *string
	CreatedAt  time.Time
	UpdatedAt  time.Time
}

// SavedFilterInput is the create payload.
type SavedFilterInput struct {
	Name       string
	ProjectID  *string
	IsShared   bool
	Favorite   bool
	RQL        *string
	Conditions []FilterCondition
	Sort       map[string]any
}

// FilterSearchRow is one row of the legacy filter search.
type FilterSearchRow struct {
	ID        string
	Title     string
	Type      string
	Status    string
	Priority  *string
	ProjectID *string
	OwnerID   *string
	CreatedAt time.Time
}

const savedFilterSelect = `SELECT id::text, name, owner_id::text, project_id::text, is_shared, favorite,
       rql, conditions, sort, created_at, updated_at FROM saved_filters`

func scanSavedFilter(row pgx.Row) (SavedFilter, error) {
	var saved SavedFilter
	err := row.Scan(&saved.ID, &saved.Name, &saved.OwnerID, &saved.ProjectID, &saved.IsShared,
		&saved.Favorite, &saved.RQL, &saved.Conditions, &saved.Sort, &saved.CreatedAt, &saved.UpdatedAt)
	return saved, err
}

// CreateSavedFilter inserts one saved filter.
func (s *Store) CreateSavedFilter(ctx context.Context, ownerID string, input SavedFilterInput) (SavedFilter, error) {
	var sortJSON *string
	if input.Sort != nil {
		encoded, err := json.Marshal(input.Sort)
		if err != nil {
			return SavedFilter{}, err
		}
		value := string(encoded)
		sortJSON = &value
	}
	conditionsJSON := encodeConditions(input.Conditions)
	var createdID string
	if err := s.pool.QueryRow(ctx,
		`INSERT INTO saved_filters (id, name, owner_id, project_id, is_shared, favorite, rql, conditions, sort, created_at, updated_at)
VALUES (gen_random_uuid(), $1, $2::uuid, $3::uuid, $4, $5, $6, $7, $8, now(), now())
RETURNING id::text`,
		input.Name, ownerID, input.ProjectID, input.IsShared, input.Favorite, input.RQL,
		conditionsJSON, sortJSON).Scan(&createdID); err != nil {
		return SavedFilter{}, err
	}
	return s.SavedFilterByID(ctx, createdID)
}

// SavedFilterByID loads one filter or returns ErrFilterNotFound.
func (s *Store) SavedFilterByID(ctx context.Context, id string) (SavedFilter, error) {
	saved, err := scanSavedFilter(s.pool.QueryRow(ctx, savedFilterSelect+` WHERE id = $1::uuid`, id))
	if errors.Is(err, pgx.ErrNoRows) {
		return SavedFilter{}, ErrFilterNotFound
	}
	return saved, err
}

// ListSavedFilters ports filters.list_saved_filters (own + shared, newest first).
func (s *Store) ListSavedFilters(ctx context.Context, userID string, projectID *string) ([]SavedFilter, error) {
	query := savedFilterSelect + ` WHERE (owner_id = $1::uuid OR is_shared = true)`
	args := []any{userID}
	if projectID != nil {
		args = append(args, *projectID)
		query += fmt.Sprintf(` AND project_id = $%d::uuid`, len(args))
	}
	query += ` ORDER BY created_at DESC`
	rows, err := s.pool.Query(ctx, query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	filters := []SavedFilter{}
	for rows.Next() {
		saved, err := scanSavedFilter(rows)
		if err != nil {
			return nil, err
		}
		filters = append(filters, saved)
	}
	return filters, rows.Err()
}

// UpdateSavedFilter applies the provided columns (set-only semantics).
func (s *Store) UpdateSavedFilter(ctx context.Context, id string, fields map[string]any) (SavedFilter, error) {
	if len(fields) > 0 {
		columns := make([]string, 0, len(fields)+1)
		args := []any{}
		names := make([]string, 0, len(fields))
		for name := range fields {
			names = append(names, name)
		}
		sortStrings(names)
		for index, name := range names {
			columns = append(columns, fmt.Sprintf("%s = $%d", name, index+1))
			args = append(args, fields[name])
		}
		columns = append(columns, "updated_at = now()")
		args = append(args, id)
		query := fmt.Sprintf(`UPDATE saved_filters SET %s WHERE id = $%d::uuid`, strings.Join(columns, ", "), len(args))
		if _, err := s.pool.Exec(ctx, query, args...); err != nil {
			return SavedFilter{}, err
		}
	}
	return s.SavedFilterByID(ctx, id)
}

// DeleteSavedFilter removes one filter.
func (s *Store) DeleteSavedFilter(ctx context.Context, id string) error {
	if _, err := s.pool.Exec(ctx, `DELETE FROM saved_filters WHERE id = $1::uuid`, id); err != nil {
		return err
	}
	return nil
}

func sortStrings(values []string) {
	for i := 1; i < len(values); i++ {
		for j := i; j > 0 && values[j] < values[j-1]; j-- {
			values[j], values[j-1] = values[j-1], values[j]
		}
	}
}

func encodeConditions(conditions []FilterCondition) string {
	if len(conditions) == 0 {
		return "[]"
	}
	encoded, err := json.Marshal(conditions)
	if err != nil {
		return "[]"
	}
	return string(encoded)
}

var filterColumns = map[string]string{
	"title": "w.title", "description": "w.description", "type": "w.type",
	"status": "w.status", "priority": "w.priority", "owner_id": "w.owner_id",
	"project_id": "w.project_id", "team_id": "w.team_id", "portfolio_id": "w.portfolio_id",
	"parent_id": "w.parent_id", "tags": "w.tags", "due_date": "w.due_date",
	"start_date": "w.start_date", "completion_percentage": "w.completion_percentage",
	"original_estimate": "w.original_estimate", "remaining_estimate": "w.remaining_estimate",
	"created_at": "w.created_at", "updated_at": "w.updated_at",
}

func filterColumn(field string) string {
	if column, ok := filterColumns[field]; ok {
		return column
	}
	return "w.title"
}

// SearchByConditions ports filters.service.SearchService.search.
func (s *Store) SearchByConditions(
	ctx context.Context, conditions []FilterCondition, projectID *string,
	sort *map[string]any, limit int,
) ([]FilterSearchRow, error) {
	clauses := []string{}
	args := []any{}
	bind := func(value any) string {
		args = append(args, value)
		return fmt.Sprintf("$%d", len(args))
	}
	if projectID != nil {
		clauses = append(clauses, "w.project_id = "+bind(*projectID)+"::uuid")
	}
	for _, condition := range conditions {
		clause, ok, err := conditionClause(condition, bind)
		if err != nil {
			return nil, err
		}
		if ok {
			clauses = append(clauses, clause)
		}
	}
	order := "w.created_at DESC"
	if sort != nil {
		field, _ := (*sort)["field"].(string)
		if field == "" {
			field = "created_at"
		}
		direction, _ := (*sort)["direction"].(string)
		clause := filterColumn(field)
		if direction == "asc" {
			clause += " ASC"
		} else {
			clause += " DESC"
		}
		order = clause + ", " + order
	}
	where := "TRUE"
	if len(clauses) > 0 {
		where = strings.Join(clauses, " AND ")
	}
	args = append(args, limit)
	query := `SELECT w.id::text, w.title, w.type, w.status, w.priority, w.project_id::text,
       w.owner_id::text, w.created_at` + workItemFrom + ` WHERE ` + where +
		` ORDER BY ` + order + fmt.Sprintf(` LIMIT $%d`, len(args))
	rows, err := s.pool.Query(ctx, query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	found := []FilterSearchRow{}
	for rows.Next() {
		var row FilterSearchRow
		if err := rows.Scan(&row.ID, &row.Title, &row.Type, &row.Status, &row.Priority,
			&row.ProjectID, &row.OwnerID, &row.CreatedAt); err != nil {
			return nil, err
		}
		found = append(found, row)
	}
	return found, rows.Err()
}

func conditionClause(condition FilterCondition, bind func(any) string) (string, bool, error) {
	column := filterColumn(condition.Field)
	switch condition.Operator {
	case "eq":
		return column + " = " + bind(condition.Value), true, nil
	case "ne":
		return column + " <> " + bind(condition.Value), true, nil
	case "contains":
		text, ok := condition.Value.(string)
		if !ok {
			text = renderScalar(condition.Value)
		}
		return fmt.Sprintf("CAST(%s AS TEXT) ILIKE %s", column, bind("%"+text+"%")), true, nil
	case "gt":
		return column + " > " + bind(condition.Value), true, nil
	case "lt":
		return column + " < " + bind(condition.Value), true, nil
	case "gte":
		return column + " >= " + bind(condition.Value), true, nil
	case "lte":
		return column + " <= " + bind(condition.Value), true, nil
	case "in":
		if list, ok := condition.Value.([]any); ok {
			placeholders := make([]string, 0, len(list))
			for _, value := range list {
				placeholders = append(placeholders, bind(value))
			}
			if len(placeholders) == 0 {
				return "", false, nil
			}
			return column + " IN (" + strings.Join(placeholders, ", ") + ")", true, nil
		}
		return column + " = " + bind(condition.Value), true, nil
	case "is_empty":
		return fmt.Sprintf("(%s IS NULL OR CAST(%s AS TEXT) = '')", column, column), true, nil
	case "is_not_empty":
		return fmt.Sprintf("(%s IS NOT NULL AND CAST(%s AS TEXT) <> '')", column, column), true, nil
	default:
		return "", false, nil
	}
}

func looksLikeUUID(value string) bool {
	if len(value) != 36 {
		return false
	}
	for index, ch := range value {
		switch index {
		case 8, 13, 18, 23:
			if ch != '-' {
				return false
			}
		default:
			if !((ch >= '0' && ch <= '9') || (ch >= 'a' && ch <= 'f') || (ch >= 'A' && ch <= 'F')) {
				return false
			}
		}
	}
	return true
}

func renderScalar(value any) string {
	switch typed := value.(type) {
	case nil:
		return ""
	case string:
		return typed
	case bool:
		if typed {
			return "True"
		}
		return "False"
	case float64:
		return strconv.FormatFloat(typed, 'f', -1, 64)
	default:
		return fmt.Sprintf("%v", typed)
	}
}

// --- legacy conditions → RQL ------------------------------------------------

var filterFieldMap = map[string]string{
	"title": "text", "description": "text", "type": "type", "status": "status",
	"priority": "priority", "owner_id": "assignee", "project_id": "project",
	"parent_id": "parent", "due_date": "due", "created_at": "created",
	"updated_at": "updated",
}

var unexpressibleFields = map[string]bool{
	"team_id": true, "portfolio_id": true, "tags": true, "completion_percentage": true,
	"original_estimate": true, "remaining_estimate": true, "start_date": true,
	"acceptance_criteria": true,
}

var conditionOperatorMap = map[string]string{
	"eq": "=", "ne": "!=", "gt": ">", "gte": ">=", "lt": "<", "lte": "<=",
}

var conditionTextOperatorMap = map[string]string{"contains": "~", "not_contains": "!~"}

// CollectProjectKeys resolves project UUIDs referenced by conditions to keys.
func (s *Store) CollectProjectKeys(ctx context.Context, conditions []FilterCondition) (map[string]string, error) {
	wanted := []string{}
	seen := map[string]bool{}
	for _, condition := range conditions {
		if condition.Field != "project_id" {
			continue
		}
		values := []any{condition.Value}
		if list, ok := condition.Value.([]any); ok {
			values = list
		}
		for _, value := range values {
			text := renderScalar(value)
			if looksLikeUUID(text) && !seen[text] {
				seen[text] = true
				wanted = append(wanted, text)
			}
		}
	}
	keys := map[string]string{}
	if len(wanted) == 0 {
		return keys, nil
	}
	rows, err := s.pool.Query(ctx, `SELECT id::text, key FROM projects WHERE id = ANY($1::uuid[])`, wanted)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var id, key string
		if err := rows.Scan(&id, &key); err != nil {
			return nil, err
		}
		keys[id] = key
	}
	return keys, rows.Err()
}

// ConditionsToRQL ports filters.rql_convert.conditions_to_rql.
func ConditionsToRQL(
	conditions []FilterCondition, sort map[string]any, projectKeys map[string]string,
) (*string, []map[string]any) {
	report := []map[string]any{}
	parts := []string{}
	for _, condition := range conditions {
		fragment, ok := conditionFragment(condition, projectKeys, &report)
		if ok {
			parts = append(parts, fragment)
		}
	}
	if len(parts) == 0 {
		return nil, report
	}
	rqlText := strings.Join(parts, " AND ")
	if len(sort) > 0 {
		field, _ := sort["field"].(string)
		direction, _ := sort["direction"].(string)
		if direction == "" {
			direction = "desc"
		}
		mapped, ok := filterFieldMap[field]
		direction = strings.ToUpper(direction)
		if ok && rqlIsField(mapped) && (direction == "ASC" || direction == "DESC") {
			rqlText += " ORDER BY " + mapped + " " + direction
		}
	}
	if _, err := rql.Parse(rqlText); err != nil {
		if len(report) == 0 {
			report = append(report, map[string]any{
				"field": "-", "operator": "-", "value": nil,
				"reason": "生成的 RQL 无法通过解析校验",
			})
		}
		return nil, report
	}
	return &rqlText, report
}

func rqlIsField(name string) bool {
	for _, field := range rql.Fields {
		if field == name {
			return true
		}
	}
	return false
}

// conditionFragment converts a filter condition to a SQL fragment and bound arguments using supported fields and operators.
func conditionFragment(
	condition FilterCondition, projectKeys map[string]string, report *[]map[string]any,
) (string, bool) {
	entry := map[string]any{"field": condition.Field, "operator": condition.Operator, "value": condition.Value}
	rqlField, known := filterFieldMap[condition.Field]
	if !known {
		if unexpressibleFields[condition.Field] {
			entry["reason"] = "字段 " + condition.Field + " 无法映射到 RQL 字段"
		} else {
			entry["reason"] = "未知字段 " + condition.Field
		}
		*report = append(*report, entry)
		return "", false
	}
	op := condition.Operator
	if rqlField != "text" && (op == "is_empty" || op == "is_not_empty") {
		if op == "is_empty" {
			return rqlField + " IS EMPTY", true
		}
		return rqlField + " IS NOT EMPTY", true
	}
	fragmentOp := ""
	if rqlField == "text" {
		fragmentOp = conditionTextOperatorMap[op]
	} else if mapped, ok := conditionOperatorMap[op]; ok {
		fragmentOp = mapped
	} else if op == "in" {
		fragmentOp = "IN"
	}
	if fragmentOp == "" {
		if rqlField == "text" {
			entry["reason"] = "text 字段不支持运算符 " + op + "（仅支持 contains/not_contains）"
		} else {
			entry["reason"] = "运算符 " + op + " 无 RQL 等价"
		}
		*report = append(*report, entry)
		return "", false
	}
	values := []any{condition.Value}
	if list, ok := condition.Value.([]any); ok {
		values = list
	}
	if len(values) == 0 {
		entry["reason"] = "条件值缺失，无法转换"
		*report = append(*report, entry)
		return "", false
	}
	rendered := make([]string, 0, len(values))
	for _, value := range values {
		if value == nil {
			entry["reason"] = "条件值缺失，无法转换"
			*report = append(*report, entry)
			return "", false
		}
		text := renderScalar(value)
		if rqlField == "project" {
			key, ok := projectKeys[text]
			if !ok {
				entry["reason"] = "project 值无法解析为项目 key"
				*report = append(*report, entry)
				return "", false
			}
			text = key
		}
		quoted, ok := quoteValue(text)
		if !ok {
			entry["reason"] = "条件值同时包含单双引号，无法安全引用"
			*report = append(*report, entry)
			return "", false
		}
		rendered = append(rendered, quoted)
	}
	if fragmentOp == "IN" {
		return rqlField + " IN (" + strings.Join(rendered, ", ") + ")", true
	}
	return rqlField + " " + fragmentOp + " " + rendered[0], true
}

func quoteValue(value string) (string, bool) {
	hasSingle := strings.Contains(value, "'")
	hasDouble := strings.Contains(value, `"`)
	if hasSingle && hasDouble {
		return "", false
	}
	if hasSingle {
		return `"` + value + `"`, true
	}
	return "'" + value + "'", true
}
