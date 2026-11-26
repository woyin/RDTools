package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"
	"unicode"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"golang.org/x/text/cases"
	"golang.org/x/text/language"
)

const projectCRUDColumns = `id,name,key,description,status,owner_id,portfolio_id,working_days,block_on_dependencies,created_at,updated_at`

func projectCRUDDateTime(t time.Time) string {
	if t.Nanosecond() == 0 {
		return t.Format("2006-01-02T15:04:05")
	}
	return t.Format("2006-01-02T15:04:05") + fmt.Sprintf(".%06d", t.Nanosecond()/1000)
}

// Project CRUD queries use closed SQL templates. This row conversion preserves
// UUIDs, naive Python timestamps and date-only values in their public shapes.
func projectCRUDRows(ctx context.Context, q Querier, sql string, args ...any) ([]map[string]any, error) {
	rows, err := q.Query(ctx, sql, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []map[string]any{}
	for rows.Next() {
		values, err := rows.Values()
		if err != nil {
			return nil, err
		}
		row := map[string]any{}
		for i, field := range rows.FieldDescriptions() {
			value := values[i]
			switch v := value.(type) {
			case [16]byte:
				value = fmt.Sprintf("%x-%x-%x-%x-%x", v[:4], v[4:6], v[6:8], v[8:10], v[10:])
			case time.Time:
				if field.DataTypeOID == 1082 {
					value = v.Format(time.DateOnly)
				} else {
					value = projectCRUDDateTime(v)
				}
			}
			row[field.Name] = value
		}
		out = append(out, row)
	}
	return out, rows.Err()
}
func projectCRUDOne(ctx context.Context, q Querier, sql, missing string, args ...any) (map[string]any, error) {
	rows, err := projectCRUDRows(ctx, q, sql, args...)
	if err != nil {
		return nil, err
	}
	if len(rows) == 0 {
		return nil, RuleError{Status: 404, Detail: missing}
	}
	return rows[0], nil
}
func projectCRUDAuthorize(ctx context.Context, q Querier, p authz.Principal, id, action string, lock bool) (map[string]any, error) {
	sql := `SELECT ` + projectCRUDColumns + ` FROM projects WHERE id=$1::uuid`
	if lock {
		sql += ` FOR UPDATE`
	}
	project, err := projectCRUDOne(ctx, q, sql, "项目不存在", id)
	if err != nil {
		return nil, err
	}
	return project, authz.EnsureProjectPermission(ctx, q, p, &id, authz.ResourceProjects, action)
}

// ProjectCRUDGet loads a project after checking that p holds action on it. It is
// read-only and takes no row lock.
func (s *Store) ProjectCRUDGet(ctx context.Context, p authz.Principal, id, action string) (map[string]any, error) {
	return projectCRUDAuthorize(ctx, s, p, id, action, false)
}

// ProjectCRUDList lists projects with optional portfolio and status filters. A
// non-admin sees only owned projects and projects where they are a member. It is
// read-only.
func (s *Store) ProjectCRUDList(ctx context.Context, p authz.Principal, portfolio, status *string, skip, limit int) ([]map[string]any, error) {
	sql := `SELECT ` + projectCRUDColumns + ` FROM projects WHERE true`
	args := []any{}
	if !p.IsAdmin {
		args = append(args, p.UserID)
		sql += ` AND (owner_id=$1::uuid OR id IN(SELECT project_id FROM project_members WHERE user_id=$1::uuid))`
	}
	if portfolio != nil {
		args = append(args, *portfolio)
		sql += fmt.Sprintf(` AND portfolio_id=$%d::uuid`, len(args))
	}
	if status != nil {
		args = append(args, *status)
		sql += fmt.Sprintf(` AND status=$%d`, len(args))
	}
	args = append(args, limit, skip)
	sql += fmt.Sprintf(` LIMIT $%d OFFSET $%d`, len(args)-1, len(args))
	return projectCRUDRows(ctx, s, sql, args...)
}

// ProjectCRUDKeyBase derives the base project key from a name: the upper-cased
// first letter of each word, limited to four letters. It is a pure function.
func ProjectCRUDKeyBase(name string) string {
	tokens := strings.FieldsFunc(strings.TrimSpace(name), func(r rune) bool { return unicode.IsSpace(r) || strings.ContainsRune("-_/", r) })
	var letters []rune
	for _, token := range tokens {
		letters = append(letters, []rune(token)[0])
	}
	letters = []rune(cases.Upper(language.Und).String(string(letters)))
	if len(letters) > 4 {
		letters = letters[:4]
	}
	if len(letters) == 0 {
		return "PRJ"
	}
	return string(letters)
}

// ProjectCRUDCreate creates a project owned by p, with its default workflow
// statuses and kanban board and columns, in one transaction. A caller-supplied
// key that exists returns a 409; otherwise a free key is derived from the name.
// A concurrent duplicate is caught by the unique constraint (SQLSTATE 23505)
// and also returns a 409.
func (s *Store) ProjectCRUDCreate(ctx context.Context, p authz.Principal, data map[string]any) (map[string]any, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	key, _ := data["key"].(string)
	if key != "" {
		var exists bool
		if err = tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM projects WHERE key=$1)`, key).Scan(&exists); err != nil {
			return nil, err
		}
		if exists {
			return nil, RuleError{Status: 409, Detail: "项目Key已存在"}
		}
	} else {
		base := ProjectCRUDKeyBase(data["name"].(string))
		rows, err := tx.Query(ctx, `SELECT key FROM projects WHERE key LIKE $1`, base+"%")
		if err != nil {
			return nil, err
		}
		used := map[string]bool{}
		for rows.Next() {
			var existing string
			if err = rows.Scan(&existing); err != nil {
				rows.Close()
				return nil, err
			}
			used[existing] = true
		}
		err = rows.Err()
		rows.Close()
		if err != nil {
			return nil, err
		}
		key = base
		for n := 2; used[key]; n++ {
			key = fmt.Sprintf("%s%d", base, n)
		}
	}
	// service.create_project intentionally does not copy working_days or
	// block_on_dependencies from ProjectCreate: database/model defaults win.
	project, err := projectCRUDOne(ctx, tx, `INSERT INTO projects(id,name,key,description,status,portfolio_id,owner_id,next_work_item_number,event_sequence,working_days,block_on_dependencies,ai_settings,created_at,updated_at) VALUES(gen_random_uuid(),$1,$2,$3,$4,$5::uuid,$6::uuid,1,0,'[0,1,2,3,4]',false,'{}',now(),now()) RETURNING `+projectCRUDColumns, "项目不存在", data["name"], key, data["description"], data["status"], data["portfolio_id"], p.UserID)
	if err != nil {
		var pgErr *pgconn.PgError
		if errors.As(err, &pgErr) && pgErr.Code == "23505" {
			return nil, RuleError{Status: 409, Detail: "项目Key已存在"}
		}
		return nil, err
	}
	id := project["id"].(string)
	for i, def := range []struct{ key, name, category string }{{"needs_triage", "待整理", "todo"}, {"needs_review", "待评审", "todo"}, {"ready_for_planning", "待排期", "todo"}, {"in_progress", "进行中", "in_progress"}, {"needs_validation", "待验证", "in_progress"}, {"done", "已完成", "done"}, {"closed", "已关闭", "done"}} {
		if _, err = tx.Exec(ctx, `INSERT INTO workflow_statuses(id,project_id,key,name,category,position,is_system,is_active,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2,$3,$4,$5,true,true,now(),now())`, id, def.key, def.name, def.category, (i+1)*10); err != nil {
			return nil, err
		}
	}
	var board string
	err = tx.QueryRow(ctx, `INSERT INTO kanban_boards(id,project_id,name,description,board_type,is_active,show_cycle_time,show_lead_time,show_throughput,show_cfd,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,'默认看板','项目创建时自动生成的默认看板','project',true,true,true,true,true,now(),now()) RETURNING id::text`, id).Scan(&board)
	if err != nil {
		return nil, err
	}
	for i, c := range DefaultColumns() {
		if _, err = tx.Exec(ctx, `INSERT INTO kanban_columns(id,board_id,name,status_key,statuses,wip_limit,sort_order,is_done_column,is_blocked_column,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2,$3,$4::json,$5,$6,$7,false,now(),now())`, board, c.Name, c.StatusKey, EncodingStatusList(c.Statuses), c.WIPLimit, i, c.IsDoneColumn); err != nil {
			return nil, err
		}
	}
	return project, tx.Commit(ctx)
}

// ProjectCRUDTransitionAllowed reports whether a project may move from one
// status to another. It is a pure function.
func ProjectCRUDTransitionAllowed(from, to string) bool {
	allowed := map[string][]string{"planning": {"planning", "active", "archived"}, "active": {"archived", "completed", "active", "planning"}, "archived": {"active", "archived", "planning"}, "completed": {"active", "completed", "planning"}}
	for _, v := range allowed[from] {
		if v == to {
			return true
		}
	}
	return false
}
func projectCRUDUpdateSQL(table string, fields []string, changes map[string]any, id string) (string, []any) {
	sets := []string{}
	args := []any{id}
	for _, name := range fields {
		if value, ok := changes[name]; ok {
			args = append(args, value)
			placeholder := fmt.Sprintf("$%d", len(args))
			if name == "working_days" {
				encoded, _ := json.Marshal(value)
				args[len(args)-1] = string(encoded)
				placeholder += "::json"
			}
			sets = append(sets, name+"="+placeholder)
		}
	}
	if len(sets) == 0 {
		return "", nil
	}
	return `UPDATE ` + table + ` SET ` + strings.Join(sets, ",") + `,updated_at=now() WHERE id=$1::uuid`, args
}

// ProjectCRUDMutate updates or, when remove is true, deletes a project in one
// transaction. It locks the project row (FOR UPDATE) through
// projectCRUDAuthorize and requires edit, or delete for removal. Status
// transitions are validated, and the key cannot change once the project has
// work items or when it is taken (409). Delete detaches work items and sprints
// and removes teams and milestones.
func (s *Store) ProjectCRUDMutate(ctx context.Context, p authz.Principal, id string, changes map[string]any, remove bool) (map[string]any, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	action := authz.ActionEdit
	if remove {
		action = authz.ActionDelete
	}
	project, err := projectCRUDAuthorize(ctx, tx, p, id, action, true)
	if err != nil {
		return nil, err
	}
	if remove {
		// Match the ORM's declared relationships, not an invented global cascade.
		// Other project foreign keys can still reject deletion, as in Python.
		for _, sql := range []string{`DELETE FROM project_teams WHERE project_id=$1::uuid`, `UPDATE work_items SET project_id=NULL,updated_at=now() WHERE project_id=$1::uuid`, `UPDATE sprints SET project_id=NULL,updated_at=now() WHERE project_id=$1::uuid`, `DELETE FROM milestones WHERE project_id=$1::uuid`, `DELETE FROM projects WHERE id=$1::uuid`} {
			if _, err = tx.Exec(ctx, sql, id); err != nil {
				return nil, err
			}
		}
		return nil, tx.Commit(ctx)
	}
	if days, present := changes["working_days"]; present && days == nil {
		return nil, RuleError{Status: 500, Detail: "数据库错误"}
	}
	if status, ok := changes["status"]; ok && status != project["status"] {
		text, _ := status.(string)
		if !ProjectCRUDTransitionAllowed(project["status"].(string), text) {
			label := fmt.Sprint(status)
			if status == nil {
				label = "None"
			}
			return nil, RuleError{Status: 400, Detail: fmt.Sprintf("不允许的状态流转: %s -> %s", project["status"], label)}
		}
	}
	if key, ok := changes["key"]; ok && key != project["key"] {
		var count int
		if err = tx.QueryRow(ctx, `SELECT count(*) FROM work_items WHERE project_id=$1::uuid`, id).Scan(&count); err != nil {
			return nil, err
		}
		if count > 0 {
			return nil, RuleError{Status: 409, Detail: "项目已有事项，禁止修改 key：事项编号以项目 key 为前缀，变更会破坏既有事项编号（如 PROJ-1）"}
		}
		var clash bool
		if err = tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM projects WHERE key=$1)`, key).Scan(&clash); err != nil {
			return nil, err
		}
		if clash {
			return nil, RuleError{Status: 409, Detail: fmt.Sprintf("项目 key 已存在: %v", key)}
		}
	}
	sql, args := projectCRUDUpdateSQL("projects", []string{"name", "key", "description", "status", "portfolio_id", "working_days", "block_on_dependencies"}, changes, id)
	if sql != "" {
		project, err = projectCRUDOne(ctx, tx, sql+` RETURNING `+projectCRUDColumns, "项目不存在", args...)
		if err != nil {
			return nil, err
		}
	}
	return project, tx.Commit(ctx)
}

const projectCRUDMilestoneColumns = `id,project_id,name,description,status,due_date,completed_at,created_at,updated_at`

// ProjectCRUDMilestones lists a project's milestones by due date. It is
// read-only and requires project view access.
func (s *Store) ProjectCRUDMilestones(ctx context.Context, p authz.Principal, id string) ([]map[string]any, error) {
	if _, err := projectCRUDAuthorize(ctx, s, p, id, authz.ActionView, false); err != nil {
		return nil, err
	}
	return projectCRUDRows(ctx, s, `SELECT `+projectCRUDMilestoneColumns+` FROM milestones WHERE project_id=$1::uuid ORDER BY due_date`, id)
}

// ProjectCRUDMilestoneWrite creates (id empty), updates or deletes a milestone
// in one transaction. It requires create, edit or delete on the project and
// locks the milestone row (FOR UPDATE) before changing it. Completing a
// milestone stamps completed_at when none is given.
func (s *Store) ProjectCRUDMilestoneWrite(ctx context.Context, p authz.Principal, project, id string, data map[string]any, remove bool) (map[string]any, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	action := authz.ActionEdit
	if id == "" {
		action = authz.ActionCreate
	}
	if remove {
		action = authz.ActionDelete
	}
	if _, err = projectCRUDAuthorize(ctx, tx, p, project, action, false); err != nil {
		return nil, err
	}
	var result map[string]any
	if id == "" {
		result, err = projectCRUDOne(ctx, tx, `INSERT INTO milestones(id,project_id,name,description,status,due_date,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2,$3,$4,$5,now(),now()) RETURNING `+projectCRUDMilestoneColumns, "里程碑不存在", project, data["name"], data["description"], data["status"], data["due_date"])
	} else {
		result, err = projectCRUDOne(ctx, tx, `SELECT `+projectCRUDMilestoneColumns+` FROM milestones WHERE id=$1::uuid AND project_id=$2::uuid FOR UPDATE`, "里程碑不存在", id, project)
		if err != nil {
			return nil, err
		}
		if remove {
			_, err = tx.Exec(ctx, `DELETE FROM milestones WHERE id=$1::uuid`, id)
		} else {
			if data["status"] == "completed" && data["completed_at"] == nil {
				data["completed_at"] = time.Now().UTC()
			}
			sql, args := projectCRUDUpdateSQL("milestones", []string{"name", "description", "status", "due_date", "completed_at"}, data, id)
			if sql != "" {
				result, err = projectCRUDOne(ctx, tx, sql+` RETURNING `+projectCRUDMilestoneColumns, "里程碑不存在", args...)
			}
		}
	}
	if err != nil {
		return nil, err
	}
	return result, tx.Commit(ctx)
}

// ProjectCRUDTeams lists the teams linked to a project. It is read-only and
// requires project view access.
func (s *Store) ProjectCRUDTeams(ctx context.Context, p authz.Principal, id string) ([]map[string]any, error) {
	if _, err := projectCRUDAuthorize(ctx, s, p, id, authz.ActionView, false); err != nil {
		return nil, err
	}
	return projectCRUDRows(ctx, s, `SELECT pt.id,pt.project_id,pt.team_id,pt.role,t.name AS team_name,pt.created_at,pt.updated_at FROM project_teams pt JOIN teams t ON t.id=pt.team_id WHERE pt.project_id=$1::uuid`, id)
}

// ProjectCRUDTeamWrite links a team to a project, or unlinks it when remove is
// true, in one transaction. It requires administer on the project and locks the
// project row (FOR UPDATE). A duplicate link returns 409; a missing team or
// link returns 404.
func (s *Store) ProjectCRUDTeamWrite(ctx context.Context, p authz.Principal, project, team, role string, remove bool) (map[string]any, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	if _, err = projectCRUDAuthorize(ctx, tx, p, project, authz.ActionAdminister, true); err != nil {
		return nil, err
	}
	if remove {
		tag, err := tx.Exec(ctx, `DELETE FROM project_teams WHERE project_id=$1::uuid AND team_id=$2::uuid`, project, team)
		if err != nil {
			return nil, err
		}
		if tag.RowsAffected() == 0 {
			return nil, RuleError{Status: 404, Detail: "团队未关联到该项目"}
		}
		return nil, tx.Commit(ctx)
	}
	var name string
	if err = tx.QueryRow(ctx, `SELECT name FROM teams WHERE id=$1::uuid`, team).Scan(&name); errors.Is(err, pgx.ErrNoRows) {
		return nil, RuleError{Status: 404, Detail: "团队不存在"}
	} else if err != nil {
		return nil, err
	}
	var exists bool
	if err = tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM project_teams WHERE project_id=$1::uuid AND team_id=$2::uuid)`, project, team).Scan(&exists); err != nil {
		return nil, err
	}
	if exists {
		return nil, RuleError{Status: 409, Detail: "团队已关联到该项目"}
	}
	result, err := projectCRUDOne(ctx, tx, `INSERT INTO project_teams(id,project_id,team_id,role,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3,now(),now()) RETURNING id,project_id,team_id,role,created_at,updated_at`, "团队不存在", project, team, role)
	if err != nil {
		return nil, err
	}
	result["team_name"] = name
	return result, tx.Commit(ctx)
}
