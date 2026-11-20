package mcp

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"mime"
	"path/filepath"
	"strings"
)

const timestamps = "'created_at', w.created_at, 'updated_at', w.updated_at"

var (
	projects    = relation{"projects", "Project", `json_build_object('id',w.id,'name',w.name,'key',w.key,'description',w.description,'status',w.status,'owner_id',w.owner_id,'portfolio_id',w.portfolio_id,'working_days',w.working_days,'block_on_dependencies',w.block_on_dependencies,` + timestamps + `)`}
	portfolios  = relation{"portfolios", "Portfolio", `to_jsonb(w)`}
	teams       = relation{"teams", "Team", `json_build_object('id',w.id,'name',w.name,'key',w.key,'description',w.description,'status',w.status,'portfolio_id',w.portfolio_id,` + timestamps + `)`}
	sprints     = relation{"sprints", "Sprint", `json_build_object('id',w.id,'project_id',w.project_id,'name',w.name,'goal',w.goal,'status',w.status,'start_date',w.start_date,'end_date',w.end_date,` + timestamps + `)`}
	members     = relation{"team_members", "TeamMember", `json_build_object('id',w.id,'team_id',w.team_id,'user_id',w.user_id,'role',w.role,'created_at',w.created_at,'username',NULL,'full_name',NULL)`}
	comments    = relation{"comments", "Comment", `json_build_object('id',w.id,'entity_type',w.entity_type,'entity_id',w.entity_id,'author_id',w.author_id,'content',w.content,'parent_id',w.parent_id,'created_at',w.created_at,'author_name',NULL)`}
	attachments = relation{"attachments", "Attachment", `json_build_object('id',w.id,'entity_type',w.entity_type,'entity_id',w.entity_id,'uploaded_by',w.uploaded_by,'filename',w.filename,'content_type',w.content_type,'file_size',w.file_size,` + timestamps + `)`}
	pages       = relation{"wiki_pages", "WikiPage", `json_build_object('id',w.id,'space_id',w.space_id,'parent_id',w.parent_id,'title',w.title,'content',w.content,'author_id',w.author_id,'sort_order',w.sort_order,'is_archived',w.is_archived,'author_name',NULL,` + timestamps + `)`}
	filters     = relation{"saved_filters", "SavedFilter", `json_build_object('id',w.id,'name',w.name,'owner_id',w.owner_id,'project_id',w.project_id,'is_shared',w.is_shared,'favorite',w.favorite,'rql',w.rql,'conditions',w.conditions::json,'sort',w.sort::json,` + timestamps + `)`}
	timeLogs    = relation{"time_logs", "TimeLog", `to_jsonb(w)`}
)

const defaultOrder = "w.created_at, w.id"

func (s *Server) registerFoundationTools() {
	s.registerProjects()
	s.registerSprints()
	s.registerTeamsAndPortfolios()
	s.registerCommentsAndAttachments()
	s.registerWikiAndTimeLogs()
	s.registerFilters()
	s.registerRetiredTools()
	s.registerWorkItems()
}

func (s *Server) registerProjects() {
	const resource = "projects"
	s.register("list_projects", "列出项目。可按投资组合和状态筛选。", "portfolio_id status "+pagination, collection(ToolPolicy{Resource: resource}), validate(func(ctx context.Context, i Identity, a Arguments) (string, error) {
		p := predicates{}
		p.filters(a, "portfolio_id status")
		ids, err := s.readableProjects(ctx, i, resource)
		if err != nil {
			return "", err
		}
		if ids != nil {
			p.add("w.id::text=ANY($%d::text[])", ids)
		}
		return s.listRows(ctx, projects, p, defaultOrder, a)
	}, "portfolio_id", ""))
	s.register("get_project", "获取项目详情。", "!project_id", argument(resource, "view"), validate(getRelation(s, projects, "project_id"), "project_id", ""))
	s.register("create_project", "创建项目。", "!name !key description portfolio_id", ToolPolicy{Resource: resource, Action: "create"}, validate(func(ctx context.Context, i Identity, a Arguments) (string, error) {
		if err := requireIdentity(i); err != nil {
			return "", err
		}
		data := pick(a, "name key description portfolio_id")
		data["owner_id"] = i.Principal.UserID
		data["status"] = "active"
		return s.insertRow(ctx, projects, data, "key")
	}, "portfolio_id", ""))
	s.register("update_project", "更新项目。", "!project_id name description status", argument(resource, "edit"), validate(updateRelation(s, projects, "project_id", "name description status"), "project_id", ""))
	s.register("delete_project", "删除项目。", "!project_id", argument(resource, "delete"), validate(removeRelation(s, projects, "project_id"), "project_id", ""))
}

func (s *Server) registerSprints() {
	const resource = "sprints"
	access := func(action string) ToolPolicy { return object(resource, action, "sprints", "sprint_id") }
	s.register("list_sprints", "按项目或状态列出迭代。", "project_id status "+pagination, collection(ToolPolicy{Resource: resource}), s.projectCollection(sprints, resource, "project_id status"))
	s.register("get_sprint", "获取迭代详情。", "!sprint_id", access("view"), validate(getRelation(s, sprints, "sprint_id"), "sprint_id", ""))
	s.register("create_sprint", "创建迭代。", "!name !project_id goal start_date end_date", argument(resource, "create"), validate(func(ctx context.Context, _ Identity, a Arguments) (string, error) {
		data := pick(a, "name project_id goal start_date end_date")
		data["status"] = "planning"
		return s.insertRow(ctx, sprints, data, "name")
	}, "project_id", "start_date end_date"))
	s.register("update_sprint", "更新迭代。", "!sprint_id name goal status start_date end_date", access("edit"), validate(updateRelation(s, sprints, "sprint_id", "name goal status start_date end_date"), "sprint_id", "start_date end_date"))
	s.register("delete_sprint", "删除迭代。", "!sprint_id", access("delete"), validate(removeRelation(s, sprints, "sprint_id"), "sprint_id", ""))
	for _, step := range []struct{ name, from, to, label string }{
		{"start_sprint", "planning", "active", "启动"}, {"close_sprint", "active", "completed", "关闭"},
	} {
		s.register(step.name, step.label+"迭代。", "!sprint_id", access("edit"), validate(func(ctx context.Context, _ Identity, a Arguments) (string, error) {
			return s.updateRow(ctx, sprints, argString(a, "sprint_id"), Arguments{"status": step.to}, step.from, step.label)
		}, "sprint_id", ""))
	}
}

func (s *Server) registerTeamsAndPortfolios() {
	for _, entity := range []struct {
		r                           relation
		singular, label, listFields string
	}{
		{teams, "team", "团队", "portfolio_id status"}, {portfolios, "portfolio", "投资组合", "status"},
	} {
		r := entity.r
		id := entity.singular + "_id"
		access := func(action string) ToolPolicy { return object("projects", action, r.table, id) }
		s.register("list_"+r.table, "列出"+entity.label+"。", entity.listFields+" "+pagination, collection(ToolPolicy{Resource: "projects"}), validate(listRelation(s, r, entity.listFields, "", defaultOrder), "portfolio_id", ""))
		s.register("get_"+entity.singular, "获取"+entity.label+"详情。", "!"+id, access("view"), validate(getRelation(s, r, id), id, ""))
		s.register("create_"+entity.singular, "创建"+entity.label+"。", "!name !key description status:=active", ToolPolicy{Resource: "projects", Action: "create"}, func(ctx context.Context, _ Identity, a Arguments) (string, error) {
			return s.insertRow(ctx, r, pick(a, "name key description status"), "key")
		})
		s.register("update_"+entity.singular, "更新"+entity.label+"。", "!"+id+" name description status", access("edit"), validate(updateRelation(s, r, id, "name description status"), id, ""))
		s.register("delete_"+entity.singular, "删除"+entity.label+"。", "!"+id, access("delete"), validate(removeRelation(s, r, id), id, ""))
	}
	membership := object("projects", "edit", "teams", "team_id")
	s.register("add_team_member", "向团队添加成员。", "!team_id !user_id role:=member", membership, validate(func(ctx context.Context, _ Identity, a Arguments) (string, error) {
		return s.insertRow(ctx, members, pick(a, "team_id user_id role"), "id")
	}, "team_id user_id", ""))
	s.register("remove_team_member", "从团队移除成员。", "!team_id !user_id", membership, validate(func(ctx context.Context, _ Identity, a Arguments) (string, error) {
		tag, err := s.db.Exec(ctx, `DELETE FROM team_members WHERE team_id=$1 AND user_id=$2`, a["team_id"], a["user_id"])
		if err != nil {
			return "", err
		}
		if tag.RowsAffected() == 0 {
			return "", errors.New("未找到该团队成员记录")
		}
		return confirmation("TeamMember", fmt.Sprintf("team=%s user=%s", a["team_id"], a["user_id"]), "删除"), nil
	}, "team_id user_id", ""))
}

func (s *Server) registerCommentsAndAttachments() {
	parent := func(resource, action string) ToolPolicy {
		return ToolPolicy{Resource: resource, Action: action, ProjectSource: "parent"}
	}
	s.register("list_comments", "列出实体评论。", "!entity_type !entity_id "+pagination, collection(parent("comments", "view")), validate(listRelation(s, comments, "entity_type entity_id", "", defaultOrder), "entity_id", ""))
	s.register("create_comment", "为实体创建评论。", "!entity_type !entity_id !content parent_id", parent("comments", "create"), validate(func(ctx context.Context, i Identity, a Arguments) (string, error) {
		if err := requireIdentity(i); err != nil {
			return "", err
		}
		data := pick(a, "entity_type entity_id content parent_id")
		data["author_id"] = i.Principal.UserID
		if a["parent_id"] != nil {
			var sameParent bool
			err := s.db.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM comments WHERE id=$1 AND entity_type=$2 AND entity_id=$3)`, a["parent_id"], a["entity_type"], a["entity_id"]).Scan(&sameParent)
			if err != nil {
				return "", err
			}
			if !sameParent {
				return "", errors.New("父评论不属于该实体")
			}
		}
		return s.insertRow(ctx, comments, data, "content")
	}, "entity_id parent_id", ""))
	s.register("update_comment", "更新评论内容。", "!comment_id !content", object("comments", "edit", "comments", "comment_id"), validate(updateRelation(s, comments, "comment_id", "content"), "comment_id", ""))
	s.register("delete_comment", "删除评论。", "!comment_id", object("comments", "delete", "comments", "comment_id"), validate(removeRelation(s, comments, "comment_id"), "comment_id", ""))
	s.register("list_attachments", "列出实体附件。", "!entity_type !entity_id "+pagination, collection(parent("attachments", "view")), validate(listRelation(s, attachments, "entity_type entity_id", "", "w.created_at DESC, w.id"), "entity_id", ""))
	s.register("upload_attachment", "上传 Base64 编码的附件。", "!entity_type !entity_id !filename !content_base64", parent("attachments", "create"), validate(func(ctx context.Context, i Identity, a Arguments) (string, error) {
		if err := requireIdentity(i); err != nil {
			return "", err
		}
		decoded, err := base64.StdEncoding.DecodeString(argString(a, "content_base64"))
		if err != nil {
			return "", errors.New("无效的 Base64 编码内容")
		}
		filename := argString(a, "filename")
		contentType, _, _ := mime.ParseMediaType(mime.TypeByExtension(filepath.Ext(filename)))
		if contentType == "" {
			contentType = "application/octet-stream"
		}
		data := pick(a, "entity_type entity_id filename")
		data["uploaded_by"] = i.Principal.UserID
		data["content_type"] = contentType
		data["file_size"] = len(decoded)
		// The Python MCP operation persists attachment metadata only.
		data["storage_path"] = "uploads/" + randomID() + "/" + filepath.Base(filename)
		return s.insertRow(ctx, attachments, data, "filename")
	}, "entity_id", ""))
}

func (s *Server) registerWikiAndTimeLogs() {
	space := object("work_items", "view", "wiki_spaces", "space_id")
	s.register("list_wiki_pages", "列出 Wiki 空间中的页面。", "!space_id "+pagination, collection(space), validate(listRelation(s, pages, "space_id", "", "w.sort_order, w.created_at, w.id"), "space_id", ""))
	page := object("work_items", "view", "wiki_pages", "page_id")
	page.ProjectVia = []string{"space"}
	s.register("get_wiki_page", "获取 Wiki 页面详情。", "!page_id", page, validate(getRelation(s, pages, "page_id"), "page_id", ""))
	view := object("work_items", "view", "work_items", "work_item_id")
	s.register("list_time_logs", "列出工作项的工时记录。", "!work_item_id "+pagination, collection(view), validate(listRelation(s, timeLogs, "work_item_id", "", "w.logged_date DESC, w.id"), "work_item_id", ""))
	edit := object("work_items", "edit", "work_items", "work_item_id")
	s.register("create_time_log", "为工作项登记工时。", "!work_item_id !hours:number !logged_date description activity_type:=development", edit, validate(func(ctx context.Context, i Identity, a Arguments) (string, error) {
		if err := requireIdentity(i); err != nil {
			return "", err
		}
		data := pick(a, "work_item_id hours logged_date description activity_type")
		data["user_id"] = i.Principal.UserID
		return s.insertRow(ctx, timeLogs, data, "description")
	}, "work_item_id", "logged_date"))
}

func (s *Server) registerFilters() {
	const resource = "interactions"
	own := func(ctx context.Context, i Identity, a Arguments) (predicates, error) {
		p := predicates{}
		if err := requireIdentity(i); err != nil {
			return p, err
		}
		p.add("w.owner_id=$%d", i.Principal.UserID)
		p.scope(i, "w.project_id", false)
		p.filters(a, "project_id")
		return p, nil
	}
	s.register("list_saved_filters", "列出自己的保存筛选器。", "project_id "+pagination, collection(ToolPolicy{Resource: resource}), validate(func(ctx context.Context, i Identity, a Arguments) (string, error) {
		p, err := own(ctx, i, a)
		if err != nil {
			return "", err
		}
		return s.listRows(ctx, filters, p, defaultOrder, a)
	}, "project_id", ""))
	s.register("get_saved_filter", "获取自己的保存筛选器。", "!filter_id", ToolPolicy{Resource: resource}, validate(func(ctx context.Context, i Identity, a Arguments) (string, error) {
		p, err := own(ctx, i, a)
		if err != nil {
			return "", err
		}
		p.add("w.id=$%d", a["filter_id"])
		return s.getRow(ctx, filters, p)
	}, "filter_id", ""))
	s.register("create_saved_filter", "保存筛选器。", "!name project_id is_shared:boolean=false conditions:objects sort:object", argument(resource, "create"), validate(func(ctx context.Context, i Identity, a Arguments) (string, error) {
		if err := requireIdentity(i); err != nil {
			return "", err
		}
		data := pick(a, "name project_id is_shared")
		data["owner_id"] = i.Principal.UserID
		data["conditions"] = "[]"
		for _, key := range []string{"conditions", "sort"} {
			if a[key] != nil {
				value, err := json.Marshal(a[key])
				if err != nil {
					return "", err
				}
				data[key] = string(value)
			}
		}
		return s.insertRow(ctx, filters, data, "id")
	}, "project_id", ""))
	s.register("delete_saved_filter", "删除保存筛选器。", "!filter_id", ToolPolicy{Resource: resource, Action: "delete"}, validate(func(ctx context.Context, i Identity, a Arguments) (string, error) {
		p, err := own(ctx, i, a)
		if err != nil {
			return "", err
		}
		return s.deleteRow(ctx, filters, argString(a, "filter_id"), p)
	}, "filter_id", ""))
}

func (s *Server) registerRetiredTools() {
	const issueMessage = "问题已并入事项（JR-M06）：缺陷现在就是 type=bug 的工作事项，请改用 work_items 工具查询与创建；原 issue ID 可通过 legacy_id_map 映射到对应事项，历史 issue_key 仍可通过工作事项 key 解析。"
	const requirementMessage = "需求已并入事项（JR-M08）：请改用 work_items 工具查询 requirement_kind 非空的事项；原需求 ID 可通过 legacy_id_map 映射到对应事项。"
	for _, entry := range []struct {
		name, signature, resource, action, source string
		collection                                bool
	}{
		{"list_issues", "project_id status priority severity " + pagination, "issues", "view", "", true},
		{"get_issue", "!issue_id", "issues", "view", "", false},
		{"create_issue", "!summary !project_id issue_type:=task priority:=medium severity description assignee_id", "issues", "create", "argument", false},
		{"update_issue", "!issue_id summary description status priority severity", "issues", "edit", "", false},
		{"delete_issue", "!issue_id", "issues", "delete", "", false},
		{"list_requirements", "project_id status priority requirement_type " + pagination, "requirements", "view", "", true},
		{"get_requirement", "!requirement_id", "requirements", "view", "", false},
		{"create_requirement", "!title !project_id requirement_type:=functional priority:=medium description acceptance_criteria", "requirements", "create", "", false},
		{"update_requirement", "!requirement_id title description status priority", "requirements", "edit", "", false},
		{"delete_requirement", "!requirement_id", "requirements", "delete", "", false},
	} {
		message := requirementMessage
		if strings.HasSuffix(entry.resource, "issues") {
			message = issueMessage
		}
		s.register(entry.name, message, entry.signature, ToolPolicy{Resource: entry.resource, Action: entry.action, ProjectSource: entry.source, Collection: entry.collection}, func(context.Context, Identity, Arguments) (string, error) { return message, nil })
	}
}
