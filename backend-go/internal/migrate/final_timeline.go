package migrate

import (
	"context"
	"fmt"
	"github.com/jackc/pgx/v5"
	"math"
	"strconv"
	"strings"
	"time"
)

func isoDate(v any) any {
	s := str(v)
	if len(s) < 10 {
		return nil
	}
	s = s[:10]
	if _, e := time.Parse("2006-01-02", s); e != nil {
		return nil
	}
	return s
}
func mapTimeline(ctx context.Context, tx pgx.Tx) error {
	rows, e := records(ctx, tx, "SELECT * FROM gantt_tasks ORDER BY project_id,created_at,id")
	if e != nil {
		return e
	}
	projects, e := records(ctx, tx, "SELECT * FROM projects")
	if e != nil {
		return e
	}
	ps := map[string]record{}
	for _, r := range projects {
		ps[str(r["id"])] = r
	}
	items, e := records(ctx, tx, "SELECT id,project_id FROM work_items")
	if e != nil {
		return e
	}
	is := map[string]string{}
	for _, r := range items {
		is[str(r["id"])] = str(r["project_id"])
	}
	msRows, e := records(ctx, tx, "SELECT id,project_id FROM milestones")
	if e != nil {
		return e
	}
	ms := map[string]string{}
	for _, r := range msRows {
		ms[str(r["id"])] = str(r["project_id"])
	}
	a, e := allocations(ctx, tx)
	if e != nil {
		return e
	}
	maxRows, e := records(ctx, tx, "SELECT project_id,max(number) AS n FROM work_items WHERE project_id IS NOT NULL GROUP BY project_id")
	if e != nil {
		return e
	}
	for _, r := range maxRows {
		n, _ := strconv.Atoi(str(r["n"]))
		if n >= a[str(r["project_id"])].number {
			a[str(r["project_id"])].number = n + 1
		}
	}
	taskMap := map[string]record{}
	for _, r := range rows {
		id, p, taskType := str(r["id"]), str(r["project_id"]), str(r["task_type"])
		notes := []string{}
		targetType, targetID, status := "", "", "mapped"
		linked, linkedID := str(r["linked_entity_type"]), str(r["linked_entity_id"])
		if taskType != "task" && taskType != "summary" && taskType != "milestone" {
			notes = append(notes, "未知甘特任务类型 "+taskType+" 按普通事项映射")
		}
		switch {
		case linked == "work_item" && linkedID != "":
			if project, ok := is[linkedID]; ok && project == p {
				targetType, targetID = "work_item", linkedID
				notes = append(notes, "保留已有事项关联")
			} else {
				status = "unmapped"
				notes = append(notes, "关联事项不存在或不属于此项目；旧甘特行保留兼容读取")
			}
		case linked == "milestone" && linkedID != "":
			if project, ok := ms[linkedID]; ok && project == p {
				targetType, targetID = "milestone", linkedID
				notes = append(notes, "保留已有里程碑关联")
			} else {
				status = "unmapped"
				notes = append(notes, "关联里程碑不存在或不属于此项目；旧甘特行保留兼容读取")
			}
		case r["linked_entity_type"] != nil && linked != "work_item" && linked != "milestone":
			notes = append(notes, "保留未识别的旧关联类型 "+linked)
		}
		if targetType == "" && status != "unmapped" {
			if taskType == "milestone" {
				project, exists := ms[id]
				if exists && project != p {
					status = "unmapped"
					notes = append(notes, "旧 id 与其他项目里程碑冲突；旧甘特行保留兼容读取")
				} else {
					due := isoDate(r["end_date"])
					if truth(r["end_date"]) && due == nil {
						notes = append(notes, "里程碑日期格式无法识别，日期留空")
					}
					if !exists {
						st := "open"
						if r["status"] == "completed" {
							st = "completed"
						} else if r["status"] == "in_progress" {
							st = "in_progress"
						}
						if e = insertRecord(ctx, tx, "milestones", record{"id": id, "project_id": p, "name": r["title"], "description": r["description"], "status": st, "due_date": due, "completed_at": nil, "created_at": r["created_at"], "updated_at": r["updated_at"]}); e != nil {
							return e
						}
					} else {
						notes = append(notes, "旧 id 已对应同项目里程碑")
					}
					targetType, targetID = "milestone", id
				}
			} else {
				project, exists := is[id]
				if exists {
					if project == p {
						targetType, targetID = "work_item", id
						notes = append(notes, "旧 id 已对应同项目事项")
					} else {
						status = "unmapped"
						notes = append(notes, "旧 id 与其他项目事项冲突；旧甘特行保留兼容读取")
					}
				} else {
					start, due := isoDate(r["start_date"]), isoDate(r["end_date"])
					if truth(r["start_date"]) && start == nil {
						notes = append(notes, "开始日期格式无法识别，开始日期留空")
					}
					if truth(r["end_date"]) && due == nil {
						notes = append(notes, "截止日期格式无法识别，截止日期留空")
					}
					if start != nil && due != nil && str(start) > str(due) {
						start, due = nil, nil
						notes = append(notes, "开始日期晚于截止日期；两端日期留空，旧值保留在甘特行")
					}
					if ps[p] == nil {
						status = "unmapped"
						notes = append(notes, "所属项目不存在；旧甘特行保留兼容读取")
					} else {
						n := a[p].number
						alias := ""
						for {
							alias = fmt.Sprintf("%s-%d", a[p].key, n)
							var exists bool
							if e = tx.QueryRow(ctx, "SELECT EXISTS(SELECT 1 FROM work_item_key_aliases WHERE key=$1)", alias).Scan(&exists); e != nil {
								return e
							}
							if !exists {
								break
							}
							n++
						}
						a[p].number = n + 1
						owner := r["assignee_id"]
						if owner != nil {
							var valid bool
							if e = tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM users u WHERE u.id=$1 AND u.is_active AND u.user_kind<>'agent' AND (u.id=$2 OR EXISTS(SELECT 1 FROM project_members m WHERE m.user_id=u.id AND m.project_id=$3)))`, owner, ps[p]["owner_id"], p).Scan(&valid); e != nil {
								return e
							}
							if !valid {
								owner = nil
								notes = append(notes, "旧执行者不是有效项目人类成员，负责人留空")
							}
						}
						st := map[string]string{"not_started": "needs_triage", "in_progress": "in_progress", "completed": "done", "on_hold": "needs_review", "cancelled": "closed"}[str(r["status"])]
						if st == "" {
							st = "needs_triage"
							notes = append(notes, "未知旧状态 "+str(r["status"])+" 映射为待整理")
						}
						progress := 0.0
						if truth(r["progress"]) {
							var err error
							progress, err = strconv.ParseFloat(str(r["progress"]), 64)
							if err != nil {
								notes = append(notes, "旧进度格式无法识别，进度归零")
								progress = 0
							}
						}
						if math.IsNaN(progress) || math.IsInf(progress, 0) {
							progress = 0
							notes = append(notes, "旧进度不是有限数值，进度归零")
						}
						progress = math.Min(1, math.Max(0, progress))
						completion, _ := strconv.ParseFloat(strconv.FormatFloat(progress*100, 'f', 2, 64), 64)
						if e = insertRecord(ctx, tx, "work_items", record{"id": id, "project_id": p, "number": n, "title": r["title"], "description": r["description"], "type": "task", "status": st, "priority": "medium", "revision": 1, "owner_id": owner, "reporter_id": nil, "start_date": start, "due_date": due, "completion_percentage": completion, "source_summary": "gantt_migration", "created_at": r["created_at"], "updated_at": r["updated_at"], "clarification_questions": []any{}}); e != nil {
							return e
						}
						if e = insertRecord(ctx, tx, "work_item_key_aliases", record{"id": uuid4(), "key": alias, "work_item_id": id, "created_at": r["created_at"], "updated_at": r["updated_at"]}); e != nil {
							return e
						}
						is[id] = p
						targetType, targetID = "work_item", id
						if taskType == "summary" || r["parent_id"] != nil {
							notes = append(notes, "旧 summary/parent 层级仅保留在甘特兼容记录，未改写事项层级")
						}
					}
				}
			}
		}
		if status == "mapped" && len(notes) > 0 {
			status = "mapped_with_notes"
		}
		mapping := record{"id": uuid4(), "project_id": p, "legacy_task_id": id, "target_entity_type": nullable(targetType), "target_entity_id": nullable(targetID), "mapping_status": status, "notes": nullable(strings.Join(notes, "；")), "created_at": r["created_at"], "updated_at": r["updated_at"]}
		if e = insertRecord(ctx, tx, "gantt_task_mappings", mapping); e != nil {
			return e
		}
		taskMap[id] = mapping
	}
	if e = persistAllocations(ctx, tx, a); e != nil {
		return e
	}
	return mapDependencies(ctx, tx, taskMap)
}
func hasPath(edges map[string]map[string]bool, start, target string) bool {
	pending := []string{start}
	seen := map[string]bool{}
	for len(pending) > 0 {
		n := pending[0]
		pending = pending[1:]
		if n == target {
			return true
		}
		if seen[n] {
			continue
		}
		seen[n] = true
		for child := range edges[n] {
			pending = append(pending, child)
		}
	}
	return false
}
func mapDependencies(ctx context.Context, tx pgx.Tx, tasks map[string]record) error {
	rows, e := records(ctx, tx, "SELECT d.*,p.project_id AS predecessor_project_id,s.project_id AS successor_project_id FROM gantt_dependencies d JOIN gantt_tasks p ON p.id=d.predecessor_id JOIN gantt_tasks s ON s.id=d.successor_id ORDER BY d.created_at,d.id")
	if e != nil {
		return e
	}
	edges := map[string]map[string]map[string]bool{}
	add := func(p, source, target string) {
		if edges[p] == nil {
			edges[p] = map[string]map[string]bool{}
		}
		if edges[p][source] == nil {
			edges[p][source] = map[string]bool{}
		}
		edges[p][source][target] = true
	}
	links, e := records(ctx, tx, "SELECT l.*,s.project_id AS source_project,t.project_id AS target_project FROM work_item_links l JOIN work_items s ON s.id=l.source_id JOIN work_items t ON t.id=l.target_id WHERE link_type IN('blocks','blocked_by')")
	if e != nil {
		return e
	}
	for _, r := range links {
		source, target, p := str(r["source_id"]), str(r["target_id"]), str(r["source_project"])
		if r["link_type"] == "blocked_by" {
			source, target, p = target, source, str(r["target_project"])
		}
		add(p, source, target)
	}
	for _, r := range rows {
		pred, succ := tasks[str(r["predecessor_id"])], tasks[str(r["successor_id"])]
		p := str(r["predecessor_project_id"])
		source, target := str(pred["target_entity_id"]), str(succ["target_entity_id"])
		status, link := "compatibility_only", ""
		notes := []string{}
		switch {
		case pred == nil || succ == nil || pred["target_entity_type"] != "work_item" || succ["target_entity_type"] != "work_item" || pred["mapping_status"] == "unmapped" || succ["mapping_status"] == "unmapped" || r["predecessor_project_id"] != r["successor_project_id"]:
			notes = append(notes, "两端未映射为同项目事项；旧甘特依赖保留兼容读取")
		case r["dep_type"] != "finish_to_start" || str(r["lag_days"]) != "0":
			notes = append(notes, fmt.Sprintf("旧约束 %s / lag %s 暂不支持阻塞投影；原关系保留", r["dep_type"], r["lag_days"]))
		default:
			old, e := records(ctx, tx, "SELECT id FROM work_item_links WHERE source_id=$1 AND target_id=$2 AND link_type='blocks'", source, target)
			if e != nil {
				return e
			}
			if len(old) > 0 {
				link = str(old[0]["id"])
				status = "projected"
				notes = append(notes, "复用已有事项阻塞关系")
			} else if source == target || hasPath(edges[p], target, source) {
				notes = append(notes, "旧关系会产生自依赖或阻塞环；保留为兼容甘特依赖")
			} else {
				link = str(r["id"])
				var collision bool
				if e = tx.QueryRow(ctx, "SELECT EXISTS(SELECT 1 FROM work_item_links WHERE id=$1)", link).Scan(&collision); e != nil {
					return e
				}
				if collision {
					link = uuid4()
				}
				if e = insertRecord(ctx, tx, "work_item_links", record{"id": link, "source_id": source, "target_id": target, "link_type": "blocks", "created_at": r["created_at"], "updated_at": r["updated_at"]}); e != nil {
					return e
				}
				add(p, source, target)
				status = "projected"
			}
		}
		if e = insertRecord(ctx, tx, "gantt_dependency_mappings", record{"id": uuid4(), "project_id": p, "legacy_dependency_id": r["id"], "work_item_link_id": nullable(link), "mapping_status": status, "notes": nullable(strings.Join(notes, "；")), "created_at": r["created_at"], "updated_at": r["updated_at"]}); e != nil {
			return e
		}
	}
	return nil
}
