package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"github.com/jackc/pgx/v5"
	"golang.org/x/text/cases"
	"math"
	"sort"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

func (s *Store) ProjectCRUDOverview(ctx context.Context, p authz.Principal, id string) (map[string]any, error) {
	if _, err := projectCRUDAuthorize(ctx, s, p, id, authz.ActionView, false); err != nil {
		return nil, err
	}
	counts, err := projectCRUDRows(ctx, s, `SELECT status,count(*) AS count FROM work_items WHERE project_id=$1::uuid GROUP BY status`, id)
	if err != nil {
		return nil, err
	}
	byStatus := map[string]any{}
	for _, row := range counts {
		byStatus[row["status"].(string)] = row["count"]
	}
	summary, err := projectCRUDOne(ctx, s, `SELECT
 (SELECT count(*) FROM work_items WHERE project_id=$1::uuid AND requirement_kind IS NOT NULL) AS requirement_count,
 (SELECT count(*) FROM sprints WHERE project_id=$1::uuid) AS sprint_count,
 (SELECT count(*) FROM milestones WHERE project_id=$1::uuid AND status<>'completed') AS open_milestone_count,
 (SELECT count(*) FROM project_members pm JOIN users u ON u.id=pm.user_id WHERE pm.project_id=$1::uuid AND u.user_kind='human') AS member_count,
 (SELECT count(*) FROM repositories WHERE project_id=$1::uuid) AS repository_count,
 (SELECT count(*) FROM approval_requests WHERE project_id=$1::uuid AND status='pending') AS pending_approval_count`, "项目不存在", id)
	if err != nil {
		return nil, err
	}
	active, err := projectCRUDRows(ctx, s, `SELECT sp.id,sp.name,sp.status,count(w.id) AS total_items,count(w.id) FILTER(WHERE w.status IN('done','closed')) AS done_items FROM sprints sp LEFT JOIN sprint_items si ON si.sprint_id=sp.id LEFT JOIN work_items w ON w.id=si.work_item_id WHERE sp.project_id=$1::uuid AND sp.status='active' GROUP BY sp.id`, id)
	if err != nil {
		return nil, err
	}
	summary["project_id"] = id
	summary["work_item_counts"] = byStatus
	summary["active_sprints"] = active
	return summary, nil
}
func (s *Store) ProjectCRUDResources(ctx context.Context, p authz.Principal, id, resource string, limit int) ([]map[string]any, error) {
	if _, err := projectCRUDAuthorize(ctx, s, p, id, authz.ActionView, false); err != nil {
		return nil, err
	}
	switch resource {
	case "repositories":
		return projectCRUDRows(ctx, s, `SELECT id,name,url,default_branch FROM repositories WHERE project_id=$1::uuid`, id)
	case "coding-agent-runs":
		return projectCRUDRows(ctx, s, `SELECT id,agent_name,status,summary,created_at,finished_at FROM coding_agent_runs WHERE project_id=$1::uuid ORDER BY created_at DESC LIMIT $2`, id, limit)
	case "approvals":
		return projectCRUDRows(ctx, s, `SELECT id,title,status,entity_type,created_at FROM approval_requests WHERE project_id=$1::uuid ORDER BY created_at DESC`, id)
	}
	return nil, fmt.Errorf("unknown project resource %q", resource)
}

type projectCRUDItem struct {
	ID, Title, Type, Status, Category        string
	Revision                                 int
	Key, Owner, OwnerName, Parent, Milestone *string
	Start, Due                               *time.Time
	Estimate, Points                         *float64
}

func (s *Store) projectCRUDItems(ctx context.Context, p authz.Principal, id string) ([]projectCRUDItem, error) {
	sql := `SELECT w.id::text,w.title,w.type,w.status,COALESCE(ws.category,CASE WHEN w.status IN('done','closed') THEN 'done' WHEN w.status IN('in_progress','needs_validation') THEN 'in_progress' ELSE 'todo' END),w.revision,
 CASE WHEN w.number IS NOT NULL THEN pr.key||'-'||w.number::text END,w.owner_id::text,COALESCE(NULLIF(u.full_name,''),u.username),w.parent_id::text,w.milestone_id::text,w.start_date,w.due_date,w.remaining_estimate,w.story_points
 FROM work_items w JOIN projects pr ON pr.id=w.project_id LEFT JOIN users u ON u.id=w.owner_id LEFT JOIN workflow_statuses ws ON ws.project_id=w.project_id AND ws.key=w.status WHERE w.project_id=$1::uuid`
	args := []any{id}
	if !p.IsAdmin {
		args = append(args, p.UserID)
		sql += ` AND ` + authz.VisibilityClause("$2")
	}
	sql += ` ORDER BY w.created_at DESC`
	rows, err := s.pool.Query(ctx, sql, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	items := []projectCRUDItem{}
	for rows.Next() {
		var i projectCRUDItem
		if err = rows.Scan(&i.ID, &i.Title, &i.Type, &i.Status, &i.Category, &i.Revision, &i.Key, &i.Owner, &i.OwnerName, &i.Parent, &i.Milestone, &i.Start, &i.Due, &i.Estimate, &i.Points); err != nil {
			return nil, err
		}
		items = append(items, i)
	}
	return items, rows.Err()
}
func projectCRUDDatePointer(t *time.Time) any {
	if t == nil {
		return nil
	}
	return t.Format(time.DateOnly)
}
func (s *Store) ProjectCRUDTimeline(ctx context.Context, p authz.Principal, id string) (map[string]any, error) {
	for _, resource := range []string{authz.ResourceProjects, authz.ResourceWorkItems} {
		if err := authz.EnsureProjectPermission(ctx, s, p, &id, resource, authz.ActionView); err != nil {
			return nil, err
		}
	}
	items, err := s.projectCRUDItems(ctx, p, id)
	if err != nil {
		return nil, err
	}
	milestones, err := projectCRUDRows(ctx, s, `SELECT id,name,status,due_date FROM milestones WHERE project_id=$1::uuid ORDER BY due_date,name`, id)
	if err != nil {
		return nil, err
	}
	ms := map[string]map[string]any{}
	for _, m := range milestones {
		ms[m["id"].(string)] = m
	}
	byID := map[string]projectCRUDItem{}
	ids := []string{}
	for _, i := range items {
		byID[i.ID] = i
		ids = append(ids, i.ID)
	}
	out := []map[string]any{}
	undated := 0
	for _, i := range items {
		var parentID, parentKey, parentTitle, milestone any
		if i.Parent != nil {
			if parent, ok := byID[*i.Parent]; ok {
				parentID = parent.ID
				parentKey = parent.Key
				parentTitle = parent.Title
			}
		}
		if i.Milestone != nil {
			if m, ok := ms[*i.Milestone]; ok {
				milestone = m
			}
		}
		out = append(out, map[string]any{"id": i.ID, "key": i.Key, "title": i.Title, "type": i.Type, "status": i.Status, "status_category": i.Category, "revision": i.Revision, "owner_id": i.Owner, "owner_name": i.OwnerName, "parent_id": parentID, "parent_key": parentKey, "parent_title": parentTitle, "start_date": projectCRUDDatePointer(i.Start), "due_date": projectCRUDDatePointer(i.Due), "milestone_id": i.Milestone, "milestone": milestone})
		if i.Start == nil || i.Due == nil {
			undated++
		}
	}
	links, err := projectCRUDRows(ctx, s, `SELECT id,source_id,target_id,link_type FROM work_item_links WHERE link_type IN('blocks','blocked_by') AND source_id=ANY($1::uuid[]) AND target_id=ANY($1::uuid[]) ORDER BY created_at`, ids)
	if err != nil {
		return nil, err
	}
	dependencies := []map[string]any{}
	for _, link := range links {
		source, target := link["source_id"].(string), link["target_id"].(string)
		if link["link_type"] == "blocked_by" {
			source, target = target, source
		}
		a, b := byID[source], byID[target]
		dependencies = append(dependencies, map[string]any{"id": link["id"], "source_id": source, "target_id": target, "source_key": a.Key, "target_key": b.Key, "source_title": a.Title, "target_title": b.Title})
	}
	return map[string]any{"project_id": id, "items": out, "milestones": milestones, "dependencies": dependencies, "undated_item_count": undated}, nil
}

type projectCRUDLoad struct {
	ID, Name                                                 string
	Hours, Share                                             *float64
	Slots                                                    *int
	Unavailable                                              map[string]bool
	Planned, Points                                          float64
	Unknown, Unplanned, Overdue, ReviewUsed, ReviewUnplanned int
	Complete                                                 bool
}

func ProjectCRUDWorkingDates(start, end time.Time, weekdays map[int]bool, unavailable map[string]bool) []time.Time {
	dates := []time.Time{}
	for day := start; !day.After(end); day = day.AddDate(0, 0, 1) {
		weekday := (int(day.Weekday()) + 6) % 7
		if weekdays[weekday] && !unavailable[day.Format(time.DateOnly)] {
			dates = append(dates, day)
		}
	}
	return dates
}
func projectCRUDSchedule(i projectCRUDItem, asOf time.Time, days map[int]bool, unavailable map[string]bool) []time.Time {
	if i.Start == nil || i.Due == nil {
		return nil
	}
	if i.Due.Before(asOf) {
		return []time.Time{}
	}
	start := *i.Start
	if start.Before(asOf) {
		start = asOf
	}
	return ProjectCRUDWorkingDates(start, *i.Due, days, unavailable)
}
func projectCRUDInWindow(dates []time.Time, from, to time.Time) int {
	n := 0
	for _, d := range dates {
		if !d.Before(from) && !d.After(to) {
			n++
		}
	}
	return n
}
func (s *Store) ProjectCRUDWorkload(ctx context.Context, p authz.Principal, id string, from, to, asOf time.Time) (map[string]any, error) {
	for _, r := range []string{authz.ResourceWorkItems, authz.ResourceSprints} {
		if err := authz.EnsureProjectPermission(ctx, s, p, &id, r, authz.ActionView); err != nil {
			return nil, err
		}
	}
	var rawDays []byte
	var owner string
	if err := s.pool.QueryRow(ctx, `SELECT working_days,owner_id::text FROM projects WHERE id=$1::uuid`, id).Scan(&rawDays, &owner); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, RuleError{Status: 404, Detail: "项目不存在"}
		}
		return nil, err
	}
	var weekdays []int
	if err := json.Unmarshal(rawDays, &weekdays); err != nil {
		return nil, err
	}
	if len(weekdays) == 0 {
		weekdays = []int{0, 1, 2, 3, 4}
	}
	sort.Ints(weekdays)
	daySet := map[int]bool{}
	for _, day := range weekdays {
		daySet[day] = true
	}
	items, err := s.projectCRUDItems(ctx, p, id)
	if err != nil {
		return nil, err
	}
	var total int
	if err = s.pool.QueryRow(ctx, `SELECT count(*) FROM work_items WHERE project_id=$1::uuid`, id).Scan(&total); err != nil {
		return nil, err
	}
	complete := total == len(items)
	rows, err := s.pool.Query(ctx, `SELECT u.id::text,COALESCE(NULLIF(u.full_name,''),u.username),c.available_hours_per_day,c.capacity_share,c.max_review_slots,c.unavailable_dates FROM users u LEFT JOIN executor_capacities c ON c.user_id=u.id AND c.project_id=$1::uuid AND c.sprint_id IS NULL WHERE u.is_active=true AND u.user_kind<>'agent' AND (u.id=$2::uuid OR u.id IN(SELECT user_id FROM project_members WHERE project_id=$1::uuid))`, id, owner)
	if err != nil {
		return nil, err
	}
	loads := map[string]*projectCRUDLoad{}
	for rows.Next() {
		l := &projectCRUDLoad{Unavailable: map[string]bool{}, Complete: complete}
		var unavailable []byte
		if err = rows.Scan(&l.ID, &l.Name, &l.Hours, &l.Share, &l.Slots, &unavailable); err != nil {
			rows.Close()
			return nil, err
		}
		var dates []any
		if len(unavailable) > 0 {
			if err = json.Unmarshal(unavailable, &dates); err != nil {
				rows.Close()
				return nil, err
			}
		}
		for _, value := range dates {
			if text, ok := value.(string); ok {
				if _, e := time.Parse(time.DateOnly, text); e == nil {
					l.Unavailable[text] = true
				}
			}
		}
		loads[l.ID] = l
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return nil, err
	}
	type assignment struct {
		assignee, reviewer *string
		active             bool
	}
	assignments := map[string]assignment{}
	rows, err = s.pool.Query(ctx, `SELECT si.work_item_id::text,si.assignee_id::text,si.reviewer_id::text,sp.status FROM sprint_items si JOIN sprints sp ON sp.id=si.sprint_id WHERE sp.project_id=$1::uuid AND sp.status IN('planning','active')`, id)
	if err != nil {
		return nil, err
	}
	for rows.Next() {
		var item, status string
		var a assignment
		if err = rows.Scan(&item, &a.assignee, &a.reviewer, &status); err != nil {
			rows.Close()
			return nil, err
		}
		a.active = status == "active"
		if _, ok := assignments[item]; !ok || a.active {
			assignments[item] = a
		}
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return nil, err
	}
	kinds := map[string]string{}
	rows, err = s.pool.Query(ctx, `SELECT id::text,user_kind FROM users WHERE id IN(SELECT owner_id FROM work_items WHERE project_id=$1::uuid UNION SELECT si.assignee_id FROM sprint_items si JOIN sprints sp ON sp.id=si.sprint_id WHERE sp.project_id=$1::uuid AND sp.status IN('planning','active'))`, id)
	if err != nil {
		return nil, err
	}
	for rows.Next() {
		var user, kind string
		if err = rows.Scan(&user, &kind); err != nil {
			rows.Close()
			return nil, err
		}
		kinds[user] = kind
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return nil, err
	}
	done := map[string]bool{"done": true, "closed": true}
	rows, err = s.pool.Query(ctx, `SELECT key FROM workflow_statuses WHERE project_id=$1::uuid AND category='done' AND is_active=true`, id)
	if err != nil {
		return nil, err
	}
	for rows.Next() {
		var key string
		if err = rows.Scan(&key); err != nil {
			rows.Close()
			return nil, err
		}
		done[key] = true
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return nil, err
	}
	unassigned, agents := 0, 0
	for _, i := range items {
		if done[i.Status] {
			continue
		}
		a := assignments[i.ID]
		if a.reviewer != nil {
			if l := loads[*a.reviewer]; l != nil {
				dates := projectCRUDSchedule(i, asOf, daySet, l.Unavailable)
				if dates == nil {
					l.ReviewUnplanned++
				} else if projectCRUDInWindow(dates, from, to) > 0 {
					l.ReviewUsed++
				}
			}
		}
		assigned := a.assignee
		if assigned == nil {
			assigned = i.Owner
		}
		if assigned == nil {
			unassigned++
			continue
		}
		l := loads[*assigned]
		if l == nil {
			if kinds[*assigned] == "agent" {
				agents++
			} else {
				unassigned++
			}
			continue
		}
		if i.Points != nil {
			l.Points += *i.Points
		}
		if i.Estimate == nil {
			l.Unknown++
			l.Complete = false
			continue
		}
		dates := projectCRUDSchedule(i, asOf, daySet, l.Unavailable)
		if len(dates) == 0 {
			if dates != nil && i.Due != nil && i.Due.Before(asOf) {
				l.Overdue++
			} else {
				l.Unplanned++
			}
			l.Complete = false
			continue
		}
		l.Planned += *i.Estimate / float64(len(dates)) * float64(projectCRUDInWindow(dates, from, to))
	}
	sorted := make([]*projectCRUDLoad, 0, len(loads))
	for _, l := range loads {
		sorted = append(sorted, l)
	}
	sort.Slice(sorted, func(i, j int) bool {
		a, b := cases.Fold().String(sorted[i].Name), cases.Fold().String(sorted[j].Name)
		if a == b {
			return sorted[i].ID < sorted[j].ID
		}
		return a < b
	})
	members := []map[string]any{}
	for _, l := range sorted {
		var capacity *float64
		if l.Hours != nil && l.Share != nil {
			n := math.RoundToEven(*l.Hours**l.Share*float64(len(ProjectCRUDWorkingDates(from, to, daySet, l.Unavailable)))*100) / 100
			capacity = &n
		}
		var overloaded *bool
		if capacity != nil && (l.Planned > *capacity || l.Complete) {
			v := l.Planned > *capacity
			overloaded = &v
		}
		members = append(members, map[string]any{"user_id": l.ID, "user_name": l.Name, "capacity_share": l.Share, "capacity_hours": capacity, "planned_hours": math.RoundToEven(l.Planned*100) / 100, "story_points": math.RoundToEven(l.Points*100) / 100, "overloaded": overloaded, "load_complete": l.Complete && complete, "visibility_complete": complete, "unknown_estimate_count": l.Unknown, "unplanned_work_item_count": l.Unplanned, "overdue_work_item_count": l.Overdue, "review_slots_used": l.ReviewUsed, "review_slots_capacity": l.Slots, "review_slots_unplanned_count": l.ReviewUnplanned})
	}
	return map[string]any{"project_id": id, "date_from": from.Format(time.DateOnly), "date_to": to.Format(time.DateOnly), "as_of": asOf.Format(time.DateOnly), "working_days": weekdays, "visibility_complete": complete, "unassigned_work_item_count": unassigned, "agent_work_item_count": agents, "members": members}, nil
}
