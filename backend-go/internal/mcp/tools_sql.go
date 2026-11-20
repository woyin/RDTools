package mcp

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"slices"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
)

type runner func(context.Context, Identity, Arguments) (string, error)

// The signature grammar describes the public tool schema. A leading ! marks a
// required argument. Types, defaults and descriptions come from the tool contract.
func (s *Server) register(name, description, signature string, policy ToolPolicy, run runner) {
	schema := Schema{Type: "object", Properties: map[string]Property{}}
	for _, parameter := range strings.Fields(signature) {
		key, kind, _ := strings.Cut(parameter, ":")
		if strings.HasPrefix(key, "!") {
			key = key[1:]
			schema.Required = append(schema.Required, key)
		}
		kind, defaultValue, hasDefault := strings.Cut(kind, "=")
		prop := Property{Type: "string"}
		switch kind {
		case "int":
			prop.Type = "integer"
		case "number", "boolean", "object":
			prop.Type = kind
		case "strings", "objects":
			itemType := "string"
			if kind == "objects" {
				itemType = "object"
			}
			prop = Property{Type: "array", Items: &Property{Type: itemType}}
		}
		if hasDefault {
			if prop.Type == "string" {
				prop.Default = defaultValue
			} else if err := json.Unmarshal([]byte(defaultValue), &prop.Default); err != nil {
				panic(err)
			}
		}
		schema.Properties[key] = prop
	}
	s.RegisterTool(Tool{Name: name, Description: description, InputSchema: schema, Run: run})
	s.RegisterPolicy(name, policy)
}

const pagination = "page:int=1 page_size:int=20"

func argument(resource, action string) ToolPolicy {
	return ToolPolicy{Resource: resource, Action: action, ProjectSource: "argument"}
}
func object(resource, action, table, key string) ToolPolicy {
	return ToolPolicy{Resource: resource, Action: action, ProjectSource: "object", Object: table, ObjectIDArgument: key}
}
func collection(policy ToolPolicy) ToolPolicy { policy.Collection = true; return policy }

func jsonText(value any) (string, error)            { b, err := json.Marshal(value); return string(b), err }
func confirmation(entity, id, action string) string { return "已" + action + " " + entity + ": " + id }
func confirmed(entity, id, action, text string) string {
	return confirmation(entity, id, action) + "\n" + text
}

func argString(args Arguments, key string) string { value, _ := args[key].(string); return value }
func optionalString(args Arguments, key string) *string {
	value, ok := args[key].(string)
	if !ok {
		return nil
	}
	return &value
}
func requireIdentity(identity Identity) error {
	if identity.Principal.UserID == "" {
		return errors.New("未认证：缺少调用身份")
	}
	return nil
}

type relation struct{ table, model, projection string }

type predicates struct {
	clauses []string
	values  []any
}

func (p *predicates) add(condition string, value any) {
	p.values = append(p.values, value)
	p.clauses = append(p.clauses, fmt.Sprintf(condition, len(p.values)))
}
func (p *predicates) filters(args Arguments, fields string) {
	for _, field := range strings.Fields(fields) {
		if args[field] != nil {
			p.add("w."+field+" = $%d", args[field])
		}
	}
}
func (p *predicates) scope(identity Identity, column string, includeGlobal bool) {
	if len(identity.Projects) == 0 {
		return
	}
	// Match the canonical UUID scope check used by the authorization guard.
	clause := column + "::text = ANY($%d::text[])"
	if includeGlobal {
		clause = "(" + clause + " OR " + column + " IS NULL)"
	}
	p.add(clause, identity.Projects)
}
func (p *predicates) visibility(identity Identity, projectColumn string) {
	if identity.Principal.UserID == "" || identity.Principal.IsAdmin {
		return
	}
	p.values = append(p.values, identity.Principal.UserID)
	user := fmt.Sprintf("$%d::uuid", len(p.values))
	p.clauses = append(p.clauses, "EXISTS (SELECT 1 FROM projects p WHERE p.id="+projectColumn+" AND (p.owner_id="+user+" OR EXISTS (SELECT 1 FROM project_members pm WHERE pm.project_id=p.id AND pm.user_id="+user+")))")
}
func (p predicates) where() string {
	if len(p.clauses) == 0 {
		return ""
	}
	return " WHERE " + strings.Join(p.clauses, " AND ")
}

func (s *Server) listRows(ctx context.Context, r relation, p predicates, order string, args Arguments) (string, error) {
	page := int(args["page"].(float64))
	size := int(args["page_size"].(float64))
	if r.table == "work_items" {
		size = max(1, min(size, 200))
	}
	if page < 1 || size < 0 || (size > 0 && page-1 > int(^uint(0)>>1)/size) {
		return "", errors.New("无效的分页参数")
	}
	// Count and data use the same predicates and snapshot.
	offsetAt := len(p.values) + 1
	limitAt := offsetAt + 1
	source := " FROM " + r.table + " w" + p.where()
	query := fmt.Sprintf(`SELECT (SELECT count(*)%s), COALESCE((SELECT json_agg(t.item) FROM
 (SELECT %s AS item%s ORDER BY %s OFFSET $%d LIMIT $%d) t),'[]'::json)`, source, r.projection, source, order, offsetAt, limitAt)
	params := append(p.values, (page-1)*size, size)
	var total int
	var rows []json.RawMessage
	if err := s.db.QueryRow(ctx, query, params...).Scan(&total, &rows); err != nil {
		return "", err
	}
	return jsonText(map[string]any{"items": rows, "page": page, "page_size": len(rows), "total": total})
}

func (s *Server) getRow(ctx context.Context, r relation, p predicates) (string, error) {
	var text string
	err := s.db.QueryRow(ctx, "SELECT ("+r.projection+")::text FROM "+r.table+" w"+p.where(), p.values...).Scan(&text)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", fmt.Errorf("未找到 %s", r.model)
	}
	return text, err
}

func (s *Server) insertRow(ctx context.Context, r relation, data Arguments, identifier string) (string, error) {
	if err := validateRelationStatus(r, data); err != nil {
		return "", err
	}
	fields, values := columns(data)
	placeholders := make([]string, len(fields))
	for i := range fields {
		placeholders[i] = fmt.Sprintf("$%d", i+1)
	}
	query := fmt.Sprintf(`WITH w AS (INSERT INTO %s (id,%s) VALUES (gen_random_uuid(),%s) RETURNING *) SELECT (%s)::text, COALESCE(w.%s::text,'None') FROM w`, r.table, strings.Join(fields, ","), strings.Join(placeholders, ","), r.projection, identifier)
	var text, id string
	err := s.db.QueryRow(ctx, query, values...).Scan(&text, &id)
	if err != nil {
		return "", err
	}
	return confirmed(r.model, id, "创建", text), nil
}

func (s *Server) updateRow(ctx context.Context, r relation, id string, data Arguments, expectedStatus, action string) (string, error) {
	if err := validateRelationStatus(r, data); err != nil {
		return "", err
	}
	fields, values := columns(data)
	p := predicates{}
	p.add("w.id=$%d", id)
	if len(fields) == 0 {
		text, err := s.getRow(ctx, r, p)
		if err != nil {
			return "", err
		}
		return confirmed(r.model, id, action, text), nil
	}
	sets := []string{"updated_at=now() AT TIME ZONE 'UTC'"}
	p.values = append(p.values, values...)
	for i, key := range fields {
		sets = append(sets, fmt.Sprintf("%s=$%d", key, i+2))
	}
	if expectedStatus != "" {
		p.add("w.status=$%d", expectedStatus)
	}
	query := fmt.Sprintf(`WITH w AS (UPDATE %s w SET %s%s RETURNING w.*) SELECT (%s)::text FROM w`, r.table, strings.Join(sets, ","), p.where(), r.projection)
	var text string
	err := s.db.QueryRow(ctx, query, p.values...).Scan(&text)
	if errors.Is(err, pgx.ErrNoRows) && expectedStatus != "" {
		return "", fmt.Errorf("只有处于 %s 状态的 %s 才能%s", expectedStatus, r.model, action)
	}
	if err != nil {
		return "", err
	}
	return confirmed(r.model, id, action, text), nil
}

func (s *Server) deleteRow(ctx context.Context, r relation, id string, p predicates) (string, error) {
	p.add("w.id=$%d", id)
	tag, err := s.db.Exec(ctx, "DELETE FROM "+r.table+" w"+p.where(), p.values...)
	if err != nil {
		return "", err
	}
	if tag.RowsAffected() == 0 {
		return "", fmt.Errorf("未找到 %s", r.model)
	}
	return confirmation(r.model, id, "删除"), nil
}

func pick(args Arguments, fields string) Arguments {
	data := Arguments{}
	for _, key := range strings.Fields(fields) {
		if args[key] != nil {
			data[key] = args[key]
		}
	}
	return data
}

func validateRelationStatus(r relation, data Arguments) error {
	status, ok := data["status"].(string)
	if !ok {
		return nil
	}
	var allowed []string
	switch r.table {
	case "projects":
		allowed = []string{"planning", "active", "archived", "completed"}
	case "teams", "portfolios":
		allowed = []string{"active", "archived"}
	case "sprints":
		allowed = []string{"planning", "active", "completed", "cancelled"}
	case "releases":
		allowed = []string{"planning", "in_progress", "ready", "released", "cancelled"}
	case "test_cases":
		allowed = []string{"draft", "ready", "passed", "failed", "blocked", "skipped"}
	case "test_runs":
		allowed = []string{"planned", "in_progress", "completed", "blocked", "cancelled"}
	}
	if len(allowed) > 0 && !slices.Contains(allowed, status) {
		return fmt.Errorf("无效的 %s 状态 %s", r.model, status)
	}
	return nil
}

func columns(data Arguments) ([]string, []any) {
	fields := make([]string, 0, len(data))
	values := make([]any, 0, len(data))
	for key := range data {
		fields = append(fields, key)
	}
	slices.Sort(fields)
	for _, key := range fields {
		values = append(values, data[key])
	}
	return fields, values
}

func parseArguments(args Arguments, uuids, dates string) error {
	for _, field := range strings.Fields(uuids) {
		if args[field] == nil {
			continue
		}
		id := uuidValue(args[field])
		if id == "" {
			return fmt.Errorf("无效的 UUID (字段: %s)", field)
		}
		args[field] = id
	}
	for _, field := range strings.Fields(dates) {
		if args[field] == nil {
			continue
		}
		date, err := time.Parse(time.DateOnly, argString(args, field))
		if err != nil {
			return fmt.Errorf("无效的日期 (字段: %s)", field)
		}
		args[field] = date
	}
	return nil
}

func validate(run runner, uuids, dates string) runner {
	return func(ctx context.Context, i Identity, a Arguments) (string, error) {
		if err := parseArguments(a, uuids, dates); err != nil {
			return "", err
		}
		return run(ctx, i, a)
	}
}

func listRelation(s *Server, r relation, fields, projectColumn, order string) runner {
	return func(ctx context.Context, i Identity, a Arguments) (string, error) {
		p := predicates{}
		p.filters(a, fields)
		if projectColumn != "" {
			p.scope(i, projectColumn, false)
			p.visibility(i, projectColumn)
		}
		return s.listRows(ctx, r, p, order, a)
	}
}

func getRelation(s *Server, r relation, idField string) runner {
	return func(ctx context.Context, _ Identity, a Arguments) (string, error) {
		p := predicates{}
		p.add("w.id=$%d", a[idField])
		return s.getRow(ctx, r, p)
	}
}

func updateRelation(s *Server, r relation, idField, fields string) runner {
	return func(ctx context.Context, _ Identity, a Arguments) (string, error) {
		return s.updateRow(ctx, r, argString(a, idField), pick(a, fields), "", "更新")
	}
}

// Some Python ORM relationships update or remove dependent rows before the
// parent DELETE. PostgreSQL foreign keys alone do not implement those rules.
func (s *Server) deleteWithRelationships(ctx context.Context, r relation, id string) (string, error) {
	var statements []string
	switch r.table {
	case "projects":
		statements = []string{`DELETE FROM project_teams WHERE project_id=$1`, `UPDATE work_items SET project_id=NULL,updated_at=now() WHERE project_id=$1`, `UPDATE sprints SET project_id=NULL,updated_at=now() WHERE project_id=$1`, `DELETE FROM milestones WHERE project_id=$1`}
	case "portfolios":
		statements = []string{`UPDATE projects SET portfolio_id=NULL,updated_at=now() WHERE portfolio_id=$1`, `UPDATE teams SET portfolio_id=NULL,updated_at=now() WHERE portfolio_id=$1`, `UPDATE work_items SET portfolio_id=NULL,updated_at=now() WHERE portfolio_id=$1`}
	case "teams":
		statements = []string{`DELETE FROM team_members WHERE team_id=$1`, `DELETE FROM project_teams WHERE team_id=$1`}
	case "sprints":
		statements = []string{`DELETE FROM sprint_items WHERE sprint_id=$1`}
	case "work_items":
		statements = []string{`DELETE FROM intake_sources WHERE work_item_id=$1`, `UPDATE work_items SET parent_id=NULL,updated_at=now() WHERE parent_id=$1`}
	default:
		return s.deleteRow(ctx, r, id, predicates{})
	}
	tx, err := s.db.Begin(ctx)
	if err != nil {
		return "", err
	}
	defer tx.Rollback(ctx)
	var locked string
	if err := tx.QueryRow(ctx, `SELECT id::text FROM `+r.table+` WHERE id=$1 FOR UPDATE`, id).Scan(&locked); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return "", fmt.Errorf("未找到 %s", r.model)
		}
		return "", err
	}
	for _, statement := range statements {
		if _, err := tx.Exec(ctx, statement, id); err != nil {
			return "", err
		}
	}
	if _, err := tx.Exec(ctx, `DELETE FROM `+r.table+` WHERE id=$1`, id); err != nil {
		return "", err
	}
	if err := tx.Commit(ctx); err != nil {
		return "", err
	}
	return confirmation(r.model, id, "删除"), nil
}

func removeRelation(s *Server, r relation, idField string) runner {
	return func(ctx context.Context, _ Identity, a Arguments) (string, error) {
		return s.deleteWithRelationships(ctx, r, argString(a, idField))
	}
}
