package mcp

import (
	"context"
	"errors"
	"fmt"
	"slices"
	"strings"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// Resolve business permissions before the collection query counts or paginates.
func (s *Server) readableProjects(ctx context.Context, i Identity, resource string) ([]string, error) {
	if err := requireIdentity(i); err != nil {
		return nil, err
	}
	if i.Principal.IsAdmin {
		return i.Projects, nil
	}
	rows, err := s.db.Query(ctx, "SELECT id::text FROM projects")
	if err != nil {
		return nil, err
	}
	var candidates []string
	for rows.Next() {
		var id string
		if err := rows.Scan(&id); err != nil {
			rows.Close()
			return nil, err
		}
		if len(i.Projects) == 0 || slices.Contains(i.Projects, id) {
			candidates = append(candidates, id)
		}
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return nil, err
	}
	allowed := []string{}
	for _, id := range candidates {
		err := authz.EnsureProjectPermission(ctx, s.db, i.Principal, &id, resource, "view")
		switch {
		case err == nil:
			allowed = append(allowed, id)
		case errors.Is(err, authz.ErrNotProjectMember), errors.Is(err, authz.ErrPermissionDenied), errors.Is(err, authz.ErrProjectNotFound):
		default:
			return nil, err
		}
	}
	return allowed, nil
}

func (s *Server) projectCollection(r relation, resource, fields string) runner {
	return validate(func(ctx context.Context, i Identity, a Arguments) (string, error) {
		projects, err := s.readableProjects(ctx, i, resource)
		if err != nil {
			return "", err
		}
		p := predicates{}
		p.filters(a, fields)
		if projects != nil {
			p.add("w.project_id::text=ANY($%d::text[])", projects)
		}
		return s.listRows(ctx, r, p, "w.created_at DESC, w.id", a)
	}, "project_id", "")
}

func (s *Server) registerExtendedTools() {
	s.registerTesting()
	s.registerReleases()
	s.registerSettingsTools()
	s.registerPersonalTools()
	s.registerReportTools()
	s.registerDeliveryTools()
	s.registerAITools()
	s.register("list_risks", "列出风险预警。", "project_id severity status "+pagination, collection(ToolPolicy{Resource: "issues", Action: "view"}), validate(func(ctx context.Context, i Identity, a Arguments) (string, error) {
		projects, err := s.readableProjects(ctx, i, "issues")
		if err != nil {
			return "", err
		}
		page, err := s.db.RiskAlertsForMCP(ctx, optionalString(a, "project_id"), optionalString(a, "severity"), optionalString(a, "status"), projects, int(a["page"].(float64)), int(a["page_size"].(float64)))
		if err != nil {
			return "", err
		}
		return jsonText(page)
	}, "project_id", ""))
}

func (s *Server) registerTesting() {
	const resource = "testing"
	for _, spec := range []struct {
		r                                                 relation
		key, label, filters, create, createFields, update string
		defaults                                          Arguments
		remove                                            func(context.Context, string) error
	}{
		{relation{"test_cases", "TestCase", "to_jsonb(w)"}, "test_case_id", "测试用例", "project_id status priority", "!title !project_id description priority:=medium type:=functional preconditions steps expected_result", "title project_id description priority type preconditions steps expected_result", "title description status priority type", Arguments{"status": "draft", "ai_generated": false}, s.db.DeleteTestCase},
		{relation{"test_runs", "TestRun", "to_jsonb(w)"}, "test_run_id", "测试执行", "project_id status", "!name !project_id description status:=planned", "name project_id description status", "name description status summary", nil, s.db.DeleteTestRun},
	} {
		singular := strings.TrimSuffix(spec.r.table, "s")
		access := func(action string) ToolPolicy { return object(resource, action, spec.r.table, spec.key) }
		s.register("list_"+spec.r.table, "列出"+spec.label+"。", spec.filters+" "+pagination, collection(ToolPolicy{Resource: resource, Action: "view"}), s.projectCollection(spec.r, resource, spec.filters))
		s.register("get_"+singular, "获取"+spec.label+"详情。", "!"+spec.key, access("view"), getRelation(s, spec.r, spec.key))
		s.register("create_"+singular, "创建"+spec.label+"。", spec.create, argument(resource, "create"), func(ctx context.Context, _ Identity, a Arguments) (string, error) {
			data := pick(a, spec.createFields)
			for k, v := range spec.defaults {
				data[k] = v
			}
			return s.insertRow(ctx, spec.r, data, "id")
		})
		s.register("update_"+singular, "更新"+spec.label+"。", "!"+spec.key+" "+spec.update, access("edit"), updateRelation(s, spec.r, spec.key, spec.update))
		s.register("delete_"+singular, "删除"+spec.label+"。", "!"+spec.key, access("delete"), func(ctx context.Context, _ Identity, a Arguments) (string, error) {
			id := argString(a, spec.key)
			if err := spec.remove(ctx, id); err != nil {
				return "", err
			}
			return confirmation(spec.r.model, id, "删除"), nil
		})
	}
}

func (s *Server) registerReleases() {
	const resource = "releases"
	r := relation{"releases", "Release", "to_jsonb(w)"}
	access := func(action string) ToolPolicy { return object(resource, action, r.table, "release_id") }
	s.register("list_releases", "列出发布。", "project_id status "+pagination, collection(ToolPolicy{Resource: resource, Action: "view"}), s.projectCollection(r, resource, "project_id status"))
	s.register("get_release", "获取发布。", "!release_id", access("view"), getRelation(s, r, "release_id"))
	s.register("create_release", "创建发布。", "!name !version !project_id description target_date", argument(resource, "create"), validate(func(ctx context.Context, _ Identity, a Arguments) (string, error) {
		data := pick(a, "name version project_id description target_date")
		data["status"] = "planning"
		return s.insertRow(ctx, r, data, "name")
	}, "project_id", "target_date"))
	s.register("update_release", "更新发布。", "!release_id name version description status", access("edit"), updateRelation(s, r, "release_id", "name version description status"))
	s.register("delete_release", "删除发布。", "!release_id", access("delete"), func(ctx context.Context, _ Identity, a Arguments) (string, error) {
		id := argString(a, "release_id")
		if err := s.db.DeleteRelease(ctx, id); err != nil {
			return "", err
		}
		return confirmation(r.model, id, "删除"), nil
	})
	s.register("start_release", "启动发布。", "!release_id", access("edit"), func(ctx context.Context, _ Identity, a Arguments) (string, error) {
		return s.updateRow(ctx, r, argString(a, "release_id"), Arguments{"status": "in_progress"}, "planning", "启动")
	})
	s.register("generate_release_notes", "生成发布说明。", "!release_id", access("edit"), func(ctx context.Context, _ Identity, a Arguments) (string, error) {
		id := argString(a, "release_id")
		release, err := s.db.ReleaseByID(ctx, id)
		if err != nil {
			return "", err
		}
		items, err := s.db.ListReleaseItems(ctx, id)
		if err != nil {
			return "", err
		}
		summaries := make([]Arguments, 0, len(items))
		for _, item := range items {
			summaries = append(summaries, pick(Arguments(item), "title status"))
		}
		input, err := jsonText(map[string]any{"release": pick(Arguments(release), "name version description status"), "items": summaries})
		if err != nil {
			return "", err
		}
		notes, err := s.aiText(ctx, "根据发布及发布项生成 Markdown 发布说明。", input)
		if err != nil {
			return "", err
		}
		saved, err := s.db.SaveRelease(ctx, id, map[string]any{"release_notes": notes})
		if err != nil {
			return "", err
		}
		text, err := jsonText(saved)
		if err != nil {
			return "", err
		}
		return confirmed("ReleaseNotes", id, "生成", text), nil
	})
}

func reportDate(value any) any {
	if date, ok := value.(time.Time); ok {
		return date.Format(time.DateOnly)
	}
	return nil
}

func dateRange(p *predicates, a Arguments) {
	if a["date_from"] != nil {
		p.add("w.created_at >= $%d::date", a["date_from"])
	}
	if a["date_to"] != nil {
		p.add("w.created_at < $%d::date + 1", a["date_to"])
	}
}

func (s *Server) registerReportTools() {
	const resource = "analytics"
	s.register("export_sprint_report", "导出迭代快照。", "!sprint_id report_type:=burndown", object(resource, "view", "sprints", "sprint_id"), func(ctx context.Context, _ Identity, a Arguments) (string, error) {
		var data []map[string]any
		err := s.db.QueryRow(ctx, `SELECT COALESCE(json_agg(json_build_object('date',snapshot_date,'total_items',total_items,'completed_items',completed_items,'total_points',total_points,'completed_points',completed_points,'remaining_hours',remaining_hours) ORDER BY snapshot_date),'[]') FROM sprint_snapshots WHERE sprint_id=$1`, a["sprint_id"]).Scan(&data)
		if err != nil {
			return "", err
		}
		if len(data) == 0 {
			return "", errors.New("未找到 Sprint 快照数据")
		}
		return jsonText(map[string]any{"sprint_id": a["sprint_id"], "report_type": a["report_type"], "data_points": data, "total_snapshots": len(data)})
	})
	s.register("export_defect_report", "导出项目缺陷统计。", "!project_id date_from date_to", collection(ToolPolicy{Resource: resource, Action: "view"}), validate(func(ctx context.Context, i Identity, a Arguments) (string, error) {
		if err := s.authorize(ctx, i, argument(resource, "view"), a); err != nil {
			return "", err
		}
		p := predicates{}
		p.filters(a, "project_id")
		p.clauses = append(p.clauses, "w.type='bug'")
		dateRange(&p, a)
		rows, err := s.db.Query(ctx, "SELECT COALESCE(severity,'unknown'), COALESCE(status,'unknown'), count(*) FROM work_items w"+p.where()+" GROUP BY 1,2", p.values...)
		if err != nil {
			return "", err
		}
		defer rows.Close()
		severity, status := map[string]int{}, map[string]int{}
		total := 0
		for rows.Next() {
			var sev, st string
			var n int
			if err := rows.Scan(&sev, &st, &n); err != nil {
				return "", err
			}
			severity[sev] += n
			status[st] += n
			total += n
		}
		if err := rows.Err(); err != nil {
			return "", err
		}
		return jsonText(map[string]any{"project_id": a["project_id"], "total_defects": total, "severity_distribution": severity, "status_distribution": status, "date_from": reportDate(a["date_from"]), "date_to": reportDate(a["date_to"])})
	}, "project_id", "date_from date_to"))
}

func (s *Server) registerAuditTool() {
	r := relation{"audit_logs", "AuditLog", "to_jsonb(w)"}
	s.register("list_audit_logs", "查询审计日志。", "action entity_type user_id date_from date_to "+pagination, collection(ToolPolicy{Resource: "settings", Action: "view"}), validate(func(ctx context.Context, i Identity, a Arguments) (string, error) {
		if !i.Principal.IsAdmin || len(i.Projects) > 0 || len(i.Entities) > 0 {
			return "", fmt.Errorf("审计日志仅允许无 scope 限制的系统管理员查询")
		}
		p := predicates{}
		p.filters(a, "action entity_type user_id")
		dateRange(&p, a)
		return s.listRows(ctx, r, p, "w.created_at DESC, w.id", a)
	}, "user_id", "date_from date_to"))
}
