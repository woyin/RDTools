package rql

import (
	"fmt"
	"strconv"
	"strings"
	"time"
)

// Scope carries the caller identity: it drives the forced visibility clause
// and the currentUser() function.
type Scope struct {
	UserID  string
	IsAdmin bool
}

// Compiled is the SQL the compiler produced: a WHERE fragment, its bound
// arguments and the ORDER BY fragment (no arguments).
type Compiled struct {
	Where string
	Args  []any
	Order string
}

var (
	equalityFields = map[string]bool{
		"project": true, "key": true, "type": true, "status": true,
		"statusCategory": true, "priority": true, "assignee": true, "reporter": true,
		"labels": true, "component": true, "sprint": true, "parent": true, "epic": true,
		"resolution": true, "requirementKind": true,
	}
	activeSprintStatuses = []string{"planning", "active"}
	closedSprintStatuses = []string{"completed", "cancelled"}
	orderColumns         = map[string]string{
		"type": "w.type", "status": "w.status", "priority": "w.priority",
		"resolution": "w.resolution", "storyPoints": "w.story_points",
		"requirementKind": "w.requirement_kind", "created": "w.created_at",
		"updated": "w.updated_at", "due": "w.due_date",
	}
)

type compiler struct {
	args []any
}

func (c *compiler) bind(value any) string {
	c.args = append(c.args, value)
	return fmt.Sprintf("$%d", len(c.args))
}

// Compile turns a parsed query into SQL for the `work_items w` alias, always
// appending the caller's visibility scope so OR/NOT cannot escape it.
func Compile(query *Query, scope Scope) (*Compiled, error) {
	c := &compiler{}
	clauses := []string{}
	if query.Where != nil {
		condition, err := c.node(query.Where, scope)
		if err != nil {
			return nil, err
		}
		clauses = append(clauses, condition)
	}
	if !scope.IsAdmin {
		id := c.bind(scope.UserID)
		clauses = append(clauses, fmt.Sprintf(
			"(w.reporter_id = %[1]s::uuid OR w.project_id IN (SELECT pr.id FROM projects pr WHERE pr.owner_id = %[1]s::uuid) OR w.project_id IN (SELECT pm.project_id FROM project_members pm WHERE pm.user_id = %[1]s::uuid))",
			id))
	}
	where := "TRUE"
	if len(clauses) > 0 {
		where = strings.Join(clauses, " AND ")
	}
	order := " ORDER BY w.created_at DESC"
	if len(query.Order) > 0 {
		parts := make([]string, 0, len(query.Order))
		for _, item := range query.Order {
			fragment, err := orderFragment(item)
			if err != nil {
				return nil, err
			}
			parts = append(parts, fragment)
		}
		order = " ORDER BY " + strings.Join(parts, ", ")
	}
	return &Compiled{Where: where, Args: c.args, Order: order}, nil
}

func orderFragment(item OrderItem) (string, error) {
	direction := "ASC"
	if item.Desc {
		direction = "DESC"
	}
	if item.Field == "key" {
		return fmt.Sprintf("p.key %[1]s NULLS LAST, w.number %[1]s NULLS LAST", direction), nil
	}
	column, ok := orderColumns[item.Field]
	if !ok {
		return "", newError("字段 "+item.Field+" 不支持排序", item.Position)
	}
	return column + " " + direction, nil
}

func (c *compiler) node(node Node, scope Scope) (string, error) {
	switch value := node.(type) {
	case And:
		parts := make([]string, 0, len(value.Parts))
		for _, part := range value.Parts {
			compiled, err := c.node(part, scope)
			if err != nil {
				return "", err
			}
			parts = append(parts, compiled)
		}
		return "(" + strings.Join(parts, " AND ") + ")", nil
	case Or:
		parts := make([]string, 0, len(value.Parts))
		for _, part := range value.Parts {
			compiled, err := c.node(part, scope)
			if err != nil {
				return "", err
			}
			parts = append(parts, compiled)
		}
		return "(" + strings.Join(parts, " OR ") + ")", nil
	case Not:
		compiled, err := c.node(value.Part, scope)
		if err != nil {
			return "", err
		}
		return "NOT (" + compiled + ")", nil
	case Comparison:
		return c.comparison(value, scope)
	default:
		return "", newError("不支持的查询节点", node.nodePosition())
	}
}

func (c *compiler) comparison(cmp Comparison, scope Scope) (string, error) {
	switch {
	case cmp.Field == "text":
		return c.textCondition(cmp)
	case cmp.Field == "storyPoints":
		return c.numericCondition(cmp)
	case cmp.Field == "created" || cmp.Field == "updated" || cmp.Field == "due":
		return c.datetimeCondition(cmp, scope)
	case equalityFields[cmp.Field]:
		return c.equalityCondition(cmp, scope)
	default:
		return "", newError("未知字段 "+cmp.Field, cmp.Position)
	}
}

func (c *compiler) textCondition(cmp Comparison) (string, error) {
	if cmp.Op != "~" && cmp.Op != "!~" {
		return "", newError("text 字段只支持 ~ 与 !~", cmp.Position)
	}
	if len(cmp.Values) == 0 || cmp.Values[0].Function != nil {
		return "", newError("text 匹配需要字符串", cmp.Position)
	}
	pattern := c.bind("%" + cmp.Values[0].Text + "%")
	condition := fmt.Sprintf("(w.title ILIKE %[1]s OR COALESCE(w.description, '') ILIKE %[1]s)", pattern)
	if cmp.Op == "!~" {
		return "NOT " + condition, nil
	}
	return condition, nil
}

func (c *compiler) numericCondition(cmp Comparison) (string, error) {
	column := "w.story_points"
	switch cmp.Op {
	case "is_empty":
		return column + " IS NULL", nil
	case "is_not_empty":
		return column + " IS NOT NULL", nil
	case "in", "not_in":
		values, err := numberList(cmp)
		if err != nil {
			return "", err
		}
		condition := fmt.Sprintf("%s = ANY(%s)", column, c.bind(values))
		if cmp.Op == "not_in" {
			return "NOT (" + condition + ")", nil
		}
		return condition, nil
	}
	value, err := numberValue(cmp.Values[0], cmp.Position)
	if err != nil {
		return "", err
	}
	return applyOperator(column, cmp.Op, c.bind(value), cmp.Position)
}

func numberList(cmp Comparison) ([]float64, error) {
	values := make([]float64, 0, len(cmp.Values))
	for _, value := range cmp.Values {
		parsed, err := numberValue(value, cmp.Position)
		if err != nil {
			return nil, err
		}
		values = append(values, parsed)
	}
	return values, nil
}

func numberValue(value Value, position int) (float64, error) {
	if value.Function != nil {
		return 0, newError("数值字段不支持函数", position)
	}
	parsed, err := strconv.ParseFloat(strings.TrimSpace(value.Text), 64)
	if err != nil {
		return 0, newError("无效的数值 "+pyRepr(value.Text), position)
	}
	return parsed, nil
}

func applyOperator(column, op, placeholder string, position int) (string, error) {
	switch op {
	case "=":
		return column + " = " + placeholder, nil
	case "!=":
		return column + " <> " + placeholder, nil
	case ">":
		return column + " > " + placeholder, nil
	case ">=":
		return column + " >= " + placeholder, nil
	case "<":
		return column + " < " + placeholder, nil
	case "<=":
		return column + " <= " + placeholder, nil
	default:
		return "", newError("不支持的运算符 "+op, position)
	}
}

func (c *compiler) datetimeCondition(cmp Comparison, scope Scope) (string, error) {
	asDate := cmp.Field == "due"
	column := "w.updated_at"
	switch cmp.Field {
	case "due":
		column = "w.due_date"
	case "created":
		column = "w.created_at"
	}
	switch cmp.Op {
	case "is_empty":
		return column + " IS NULL", nil
	case "is_not_empty":
		return column + " IS NOT NULL", nil
	case "in", "not_in":
		placeholders := make([]string, 0, len(cmp.Values))
		for _, value := range cmp.Values {
			resolved, err := c.resolveDateTime(value, cmp.Position, scope)
			if err != nil {
				return "", err
			}
			placeholders = append(placeholders, c.bind(moment(resolved, asDate)))
		}
		condition := column + " = ANY(ARRAY[" + strings.Join(placeholders, ", ") + "])"
		if cmp.Op == "not_in" {
			return "NOT (" + condition + ")", nil
		}
		return condition, nil
	}
	resolved, err := c.resolveDateTime(cmp.Values[0], cmp.Position, scope)
	if err != nil {
		return "", err
	}
	return applyOperator(column, cmp.Op, c.bind(moment(resolved, asDate)), cmp.Position)
}

func moment(value time.Time, asDate bool) time.Time {
	if !asDate {
		return value
	}
	return time.Date(value.Year(), value.Month(), value.Day(), 0, 0, 0, 0, time.UTC)
}

func (c *compiler) resolveDateTime(value Value, position int, scope Scope) (time.Time, error) {
	if value.Function != nil {
		resolved, err := evalDateFunction(*value.Function, position)
		if err != nil {
			return time.Time{}, err
		}
		return resolved, nil
	}
	parsed, ok := parseDateTime(value.Text)
	if !ok {
		return time.Time{}, newError("无效的日期时间 "+pyRepr(value.Text), position)
	}
	return parsed, nil
}

func parseDateTime(text string) (time.Time, bool) {
	for _, layout := range []string{
		"2006-01-02T15:04:05.999999999",
		"2006-01-02T15:04:05",
		"2006-01-02 15:04:05",
		"2006-01-02",
	} {
		if parsed, err := time.ParseInLocation(layout, text, time.UTC); err == nil {
			return parsed, true
		}
	}
	return time.Time{}, false
}

func evalDateFunction(fn Function, position int) (time.Time, error) {
	now := time.Now().UTC()
	switch fn.Name {
	case "now":
		if len(fn.Args) > 0 {
			return time.Time{}, newError("函数 now 不接受参数", position)
		}
		return now, nil
	case "startofday":
		days := 0
		if len(fn.Args) > 0 {
			arg := fn.Args[0]
			if arg.Function != nil {
				return time.Time{}, newError("startOfDay 的参数需要是天数偏移", position)
			}
			parsed, err := dayOffset(arg.Text, position)
			if err != nil {
				return time.Time{}, err
			}
			days = parsed
		}
		day := now.AddDate(0, 0, days)
		return time.Date(day.Year(), day.Month(), day.Day(), 0, 0, 0, 0, time.UTC), nil
	case "startofweek":
		if len(fn.Args) > 0 {
			return time.Time{}, newError("函数 startOfWeek 不接受参数", position)
		}
		weekday := int(now.Weekday())
		if weekday == 0 {
			weekday = 7
		}
		day := now.AddDate(0, 0, -(weekday - 1))
		return time.Date(day.Year(), day.Month(), day.Day(), 0, 0, 0, 0, time.UTC), nil
	default:
		return time.Time{}, newError("该字段不支持函数 "+fn.Name, position)
	}
}

func dayOffset(text string, position int) (int, error) {
	trimmed := strings.ToLower(strings.TrimSpace(text))
	trimmed = strings.TrimSuffix(trimmed, "d")
	parsed, err := strconv.Atoi(trimmed)
	if err != nil {
		return 0, newError("startOfDay 参数形如 -7d", position)
	}
	return parsed, nil
}

func (c *compiler) equalityCondition(cmp Comparison, scope Scope) (string, error) {
	switch cmp.Field {
	case "assignee", "reporter":
		return c.userField(cmp, scope)
	case "labels":
		return c.labelsField(cmp)
	case "sprint":
		return c.sprintField(cmp)
	case "key":
		return c.keyField(cmp)
	case "parent":
		return c.parentField(cmp)
	case "epic":
		return c.epicField(cmp)
	case "project":
		return c.projectField(cmp)
	case "component":
		return c.componentField(cmp)
	case "statusCategory":
		return c.statusCategoryField(cmp)
	case "status":
		return c.statusField(cmp)
	default:
		return c.enumField(cmp)
	}
}

func stringValues(cmp Comparison) ([]string, error) {
	values := make([]string, 0, len(cmp.Values))
	for _, value := range cmp.Values {
		if value.Function != nil {
			return nil, newError("该字段不支持函数", cmp.Position)
		}
		values = append(values, value.Text)
	}
	return values, nil
}

func (c *compiler) enumField(cmp Comparison) (string, error) {
	columns := map[string]string{
		"type": "w.type", "priority": "w.priority", "resolution": "w.resolution",
		"requirementKind": "w.requirement_kind",
	}
	column := columns[cmp.Field]
	switch cmp.Op {
	case "is_empty":
		return column + " IS NULL", nil
	case "is_not_empty":
		return column + " IS NOT NULL", nil
	}
	values, err := stringValues(cmp)
	if err != nil {
		return "", err
	}
	if cmp.Op == "in" || cmp.Op == "not_in" {
		condition := fmt.Sprintf("%s = ANY(%s)", column, c.bind(values))
		if cmp.Op == "not_in" {
			return "NOT (" + condition + ")", nil
		}
		return condition, nil
	}
	return applyOperator(column, cmp.Op, c.bind(values[0]), cmp.Position)
}

func (c *compiler) statusField(cmp Comparison) (string, error) {
	switch cmp.Op {
	case "is_empty":
		return "w.status IS NULL", nil
	case "is_not_empty":
		return "w.status IS NOT NULL", nil
	}
	values, err := stringValues(cmp)
	if err != nil {
		return "", err
	}
	placeholder := c.bind(values)
	condition := fmt.Sprintf(
		"(w.status = ANY(%[1]s) OR w.id IN (SELECT wi.id FROM work_items wi JOIN workflow_statuses ws ON ws.project_id = wi.project_id AND ws.key = wi.status WHERE ws.name = ANY(%[1]s) AND ws.is_active))",
		placeholder)
	return maybeNegate(condition, cmp), nil
}

func (c *compiler) statusCategoryField(cmp Comparison) (string, error) {
	categories := make([]string, 0, len(cmp.Values))
	for _, value := range cmp.Values {
		if value.Function != nil {
			return "", newError("statusCategory 字段不支持函数", cmp.Position)
		}
		category := strings.ToLower(value.Text)
		if _, ok := StatusCategories[category]; !ok {
			return "", newError("未知状态类别 "+category, cmp.Position)
		}
		categories = append(categories, category)
	}
	statics := []string{}
	seen := map[string]bool{}
	for _, category := range categories {
		for _, status := range StatusCategories[category] {
			if !seen[status] {
				seen[status] = true
				statics = append(statics, status)
			}
		}
	}
	condition := fmt.Sprintf(
		"(w.status = ANY(%s) OR w.status IN (SELECT ws.key FROM workflow_statuses ws WHERE ws.project_id = w.project_id AND ws.category = ANY(%s) AND ws.is_active))",
		c.bind(statics), c.bind(categories))
	return maybeNegate(condition, cmp), nil
}

func (c *compiler) projectField(cmp Comparison) (string, error) {
	values, err := stringValues(cmp)
	if err != nil {
		return "", err
	}
	switch cmp.Op {
	case "is_empty":
		return "w.project_id IS NULL", nil
	case "is_not_empty":
		return "w.project_id IS NOT NULL", nil
	}
	condition := fmt.Sprintf("w.project_id IN (SELECT pj.id FROM projects pj WHERE pj.key = ANY(%s))", c.bind(values))
	return maybeNegate(condition, cmp), nil
}

func (c *compiler) keyField(cmp Comparison) (string, error) {
	values, err := stringValues(cmp)
	if err != nil {
		return "", err
	}
	switch cmp.Op {
	case "is_empty":
		return "", newError("key 字段恒非空，不支持 IS EMPTY", cmp.Position)
	case "is_not_empty":
		return "", newError("key 字段恒非空，不支持 IS NOT EMPTY", cmp.Position)
	case "=", "in", "!=", "not_in":
	default:
		return "", newError("key 字段不支持该运算符", cmp.Position)
	}
	fragments := make([]string, 0, len(values))
	for _, value := range values {
		fragments = append(fragments, c.keyIDSubquery(value))
	}
	condition := "w.id IN (" + strings.Join(fragments, " UNION ") + ")"
	return maybeNegate(condition, cmp), nil
}

// keyIDSubquery matches a canonical key (PROJ-5) or any historical alias.
func (c *compiler) keyIDSubquery(value string) string {
	placeholder := c.bind(value)
	return fmt.Sprintf(
		"SELECT wi.id FROM work_items wi JOIN projects pj ON pj.id = wi.project_id WHERE pj.key || '-' || wi.number::text = %[1]s UNION SELECT a.work_item_id FROM work_item_key_aliases a WHERE a.key = %[1]s",
		placeholder)
}

func (c *compiler) parentField(cmp Comparison) (string, error) {
	switch cmp.Op {
	case "is_empty":
		return "w.parent_id IS NULL", nil
	case "is_not_empty":
		return "w.parent_id IS NOT NULL", nil
	}
	values, err := stringValues(cmp)
	if err != nil {
		return "", err
	}
	fragments := make([]string, 0, len(values))
	for _, value := range values {
		fragments = append(fragments, c.keyIDSubquery(value))
	}
	condition := "w.parent_id IN (SELECT wi.id FROM work_items wi WHERE wi.id IN (" + strings.Join(fragments, " UNION ") + "))"
	return maybeNegate(condition, cmp), nil
}

func (c *compiler) epicField(cmp Comparison) (string, error) {
	epics := "(SELECT wi.id FROM work_items wi WHERE wi.type = 'epic')"
	switch cmp.Op {
	case "is_empty":
		return "(w.parent_id IS NULL OR w.parent_id NOT IN " + epics + ")", nil
	case "is_not_empty":
		return "w.parent_id IN " + epics, nil
	}
	values, err := stringValues(cmp)
	if err != nil {
		return "", err
	}
	fragments := make([]string, 0, len(values))
	for _, value := range values {
		fragments = append(fragments, c.keyIDSubquery(value))
	}
	condition := "w.parent_id IN (SELECT wi.id FROM work_items wi WHERE wi.type = 'epic' AND wi.id IN (" +
		strings.Join(fragments, " UNION ") + "))"
	return maybeNegate(condition, cmp), nil
}

func (c *compiler) labelsField(cmp Comparison) (string, error) {
	switch cmp.Op {
	case "is_empty":
		return "NOT EXISTS (SELECT 1 FROM work_item_labels wil WHERE wil.work_item_id = w.id)", nil
	case "is_not_empty":
		return "EXISTS (SELECT 1 FROM work_item_labels wil WHERE wil.work_item_id = w.id)", nil
	}
	names := make([]string, 0, len(cmp.Values))
	for _, value := range cmp.Values {
		if value.Function != nil {
			return "", newError("labels 字段不支持函数", cmp.Position)
		}
		names = append(names, strings.ToLower(value.Text))
	}
	condition := fmt.Sprintf(
		"EXISTS (SELECT 1 FROM work_item_labels wil JOIN labels l ON l.id = wil.label_id WHERE wil.work_item_id = w.id AND l.name_lower = ANY(%s))",
		c.bind(names))
	switch cmp.Op {
	case "=", "in":
		return condition, nil
	case "!=", "not_in":
		return "NOT (" + condition + ")", nil
	default:
		return "", newError("labels 字段不支持该运算符", cmp.Position)
	}
}

func (c *compiler) componentField(cmp Comparison) (string, error) {
	anyLink := "EXISTS (SELECT 1 FROM work_item_components wic WHERE wic.work_item_id = w.id)"
	switch cmp.Op {
	case "is_empty":
		return "NOT " + anyLink, nil
	case "is_not_empty":
		return anyLink, nil
	}
	values, err := stringValues(cmp)
	if err != nil {
		return "", err
	}
	condition := fmt.Sprintf(
		"w.id IN (SELECT wic.work_item_id FROM work_item_components wic JOIN components c ON c.id = wic.component_id WHERE c.name = ANY(%s))",
		c.bind(values))
	return maybeNegate(condition, cmp), nil
}

func (c *compiler) sprintField(cmp Comparison) (string, error) {
	anySprint := "EXISTS (SELECT 1 FROM sprint_items si WHERE si.work_item_id = w.id)"
	switch cmp.Op {
	case "is_empty":
		return "NOT " + anySprint, nil
	case "is_not_empty":
		return anySprint, nil
	}
	if len(cmp.Values) == 1 && cmp.Values[0].Function != nil {
		fn := *cmp.Values[0].Function
		var statuses []string
		switch fn.Name {
		case "opensprints":
			statuses = activeSprintStatuses
		case "closedsprints":
			statuses = closedSprintStatuses
		default:
			return "", newError("sprint 字段不支持函数 "+fn.Name, fn.Position)
		}
		if len(fn.Args) > 0 {
			return "", newError("函数 "+fn.Name+" 不接受参数", cmp.Position)
		}
		condition := fmt.Sprintf(
			"w.id IN (SELECT si.work_item_id FROM sprint_items si JOIN sprints s ON s.id = si.sprint_id WHERE s.status = ANY(%s))",
			c.bind(statuses))
		if cmp.Op == "=" || cmp.Op == "in" {
			return condition, nil
		}
		return "NOT (" + condition + ")", nil
	}
	values, err := stringValues(cmp)
	if err != nil {
		return "", err
	}
	condition := fmt.Sprintf(
		"w.id IN (SELECT si.work_item_id FROM sprint_items si JOIN sprints s ON s.id = si.sprint_id WHERE s.name = ANY(%s))",
		c.bind(values))
	return maybeNegate(condition, cmp), nil
}

func (c *compiler) userField(cmp Comparison, scope Scope) (string, error) {
	column := "w.reporter_id"
	if cmp.Field == "assignee" {
		column = "w.owner_id"
	}
	switch cmp.Op {
	case "is_empty":
		return column + " IS NULL", nil
	case "is_not_empty":
		return column + " IS NOT NULL", nil
	}
	resolved := make([]string, 0, len(cmp.Values))
	for _, value := range cmp.Values {
		if value.Function != nil {
			if value.Function.Name != "currentuser" {
				return "", newError(cmp.Field+" 字段不支持函数 "+value.Function.Name, value.Function.Position)
			}
			if len(value.Function.Args) > 0 {
				return "", newError("函数 currentuser 不接受参数", cmp.Position)
			}
			resolved = append(resolved, c.bind(scope.UserID)+"::uuid")
			continue
		}
		if isUUID(value.Text) {
			resolved = append(resolved, c.bind(value.Text)+"::uuid")
			continue
		}
		resolved = append(resolved, "(SELECT u.id FROM users u WHERE u.username = "+c.bind(value.Text)+")")
	}
	condition := column + " IN (" + strings.Join(resolved, ", ") + ")"
	if cmp.Op == "!=" || cmp.Op == "not_in" {
		return "NOT (" + condition + ")", nil
	}
	if cmp.Op == "=" || cmp.Op == "in" {
		return condition, nil
	}
	return "", newError(cmp.Field+" 字段不支持该运算符", cmp.Position)
}

func maybeNegate(condition string, cmp Comparison) string {
	if cmp.Op == "!=" || cmp.Op == "not_in" {
		return "NOT (" + condition + ")"
	}
	return condition
}

func isUUID(value string) bool {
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
			if !isHex(ch) {
				return false
			}
		}
	}
	return true
}

func isHex(ch rune) bool {
	return (ch >= '0' && ch <= '9') || (ch >= 'a' && ch <= 'f') || (ch >= 'A' && ch <= 'F')
}
