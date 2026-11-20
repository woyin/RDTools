package migrate

import (
	"context"
	"crypto/rand"
	"fmt"
	"github.com/jackc/pgx/v5"
	"golang.org/x/text/cases"
	"golang.org/x/text/language"
	"os"
	"strings"
	"unicode"
)

func init() {
	for _, id := range []string{"20260928_0009", "20260928_0011", "20260928_0012", "20260928_0013"} {
		steps[id] = workItemStep(id)
	}
	steps["20260928_0010"] = hierarchy
}
func uuid4() string {
	b := make([]byte, 16)
	if _, e := rand.Read(b); e != nil {
		panic(e)
	}
	b[6] = (b[6] & 15) | 64
	b[8] = (b[8] & 63) | 128
	return fmt.Sprintf("%x-%x-%x-%x-%x", b[:4], b[4:6], b[6:8], b[8:10], b[10:])
}
func workItemStep(id string) step {
	return func(ctx context.Context, tx pgx.Tx, up bool) error {
		dir := "down"
		if up {
			dir = "up"
		}
		b, e := historicalSQL.ReadFile("sql/" + id + "." + dir + ".sql")
		if e != nil {
			return e
		}
		if e = execSQL(ctx, tx, string(b)); e != nil || !up {
			return e
		}
		switch id {
		case "20260928_0009":
			return numberItems(ctx, tx)
		case "20260928_0011":
			return labelItems(ctx, tx)
		case "20260928_0012":
			return rankItems(ctx, tx)
		case "20260928_0013":
			return defaultBoards(ctx, tx)
		}
		return nil
	}
}

type legacyItem struct{ id, project, tags string }

func legacyItems(ctx context.Context, tx pgx.Tx) ([]legacyItem, error) {
	rows, e := tx.Query(ctx, "SELECT id::text,project_id::text,coalesce(tags,'') FROM work_items WHERE project_id IS NOT NULL ORDER BY project_id,created_at,id")
	if e != nil {
		return nil, e
	}
	defer rows.Close()
	out := []legacyItem{}
	for rows.Next() {
		var r legacyItem
		if e = rows.Scan(&r.id, &r.project, &r.tags); e != nil {
			return nil, e
		}
		out = append(out, r)
	}
	return out, rows.Err()
}
func numberItems(ctx context.Context, tx pgx.Tx) error {
	rows, e := legacyItems(ctx, tx)
	if e != nil {
		return e
	}
	counters := map[string]int{}
	for _, r := range rows {
		counters[r.project]++
		if _, e = tx.Exec(ctx, "UPDATE work_items SET number=$1 WHERE id=$2", counters[r.project], r.id); e != nil {
			return e
		}
	}
	for p, n := range counters {
		if _, e = tx.Exec(ctx, "UPDATE projects SET next_work_item_number=$1 WHERE id=$2", n+1, p); e != nil {
			return e
		}
	}
	return nil
}
func backfillRank(n uint64) (string, error) {
	const alphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
	b := make([]byte, 6)
	for i := 5; i >= 0; i-- {
		b[i] = alphabet[n%62]
		n /= 62
	}
	if n != 0 {
		return "", fmt.Errorf("backfill index exceeds the rank width")
	}
	return string(b), nil
}
func rankItems(ctx context.Context, tx pgx.Tx) error {
	rows, e := legacyItems(ctx, tx)
	if e != nil {
		return e
	}
	counters := map[string]uint64{}
	for _, r := range rows {
		rank, e := backfillRank(counters[r.project])
		if e != nil {
			return e
		}
		counters[r.project]++
		if _, e = tx.Exec(ctx, "UPDATE work_items SET rank=$1 WHERE id=$2", rank, r.id); e != nil {
			return e
		}
	}
	return nil
}
func truncateRunes(s string, n int) string {
	rs := []rune(s)
	if len(rs) > n {
		return string(rs[:n])
	}
	return s
}
func legacyLabels(tags string) [][2]string {
	out := [][2]string{}
	seen := map[string]bool{}
	lower := cases.Lower(language.Und)
	for _, chunk := range strings.FieldsFunc(tags, func(r rune) bool { return strings.ContainsRune(",;，；\n", r) }) {
		token := strings.TrimFunc(chunk, func(r rune) bool { return unicode.IsSpace(r) || (r >= 0x1c && r <= 0x1f) })
		if token == "" || strings.Contains(token, ":") {
			continue
		}
		key := truncateRunes(lower.String(token), 100)
		if seen[key] {
			continue
		}
		seen[key] = true
		out = append(out, [2]string{truncateRunes(token, 100), key})
	}
	return out
}
func labelItems(ctx context.Context, tx pgx.Tx) error {
	rows, e := legacyItems(ctx, tx)
	if e != nil {
		return e
	}
	for _, r := range rows {
		for _, label := range legacyLabels(r.tags) {
			var id string
			if e = tx.QueryRow(ctx, "INSERT INTO labels(id,project_id,name,name_lower) VALUES($1,$2,$3,$4) ON CONFLICT(project_id,name_lower) DO UPDATE SET name=labels.name RETURNING id::text", uuid4(), r.project, label[0], label[1]).Scan(&id); e != nil {
				return e
			}
			if _, e = tx.Exec(ctx, "INSERT INTO work_item_labels(work_item_id,label_id) VALUES($1,$2) ON CONFLICT DO NOTHING", r.id, id); e != nil {
				return e
			}
		}
	}
	return nil
}
func hierarchy(ctx context.Context, tx pgx.Tx, up bool) error {
	if !up {
		return execSQL(ctx, tx, "UPDATE work_items SET type='task' WHERE type IN ('epic','story','subtask')")
	}
	type item struct {
		id, title, kind string
		parent          *string
	}
	rows, e := tx.Query(ctx, "SELECT id::text,title,type,parent_id::text FROM work_items")
	if e != nil {
		return e
	}
	items := []item{}
	byID := map[string]item{}
	for rows.Next() {
		var r item
		if e = rows.Scan(&r.id, &r.title, &r.kind, &r.parent); e != nil {
			rows.Close()
			return e
		}
		items = append(items, r)
		byID[r.id] = r
	}
	e = rows.Err()
	rows.Close()
	if e != nil {
		return e
	}
	n := 0
	report := func(r item, s string) {
		n++
		fmt.Fprintf(os.Stderr, "[work-item-hierarchy] 存量不合规事项 id=%s title=%q: %s\n", r.id, r.title, s)
	}
	for _, r := range items {
		parentType := ""
		if r.parent != nil {
			parentType = byID[*r.parent].kind
		}
		switch {
		case r.kind == "epic" && r.parent != nil:
			report(r, "epic 不能有父事项")
		case r.kind == "subtask":
			if r.parent == nil {
				report(r, "subtask 必须有父事项")
			} else if parentType == "subtask" || parentType == "epic" {
				report(r, "subtask 的父事项不能是 "+parentType)
			}
		case r.parent != nil && parentType != "epic":
			report(r, r.kind+" 的父事项只能是 epic（当前父类型 "+parentType+"）")
		}
		if r.parent != nil {
			seen := map[string]int{}
			chain := []string{}
			cursor := r.id
			for {
				node, ok := byID[cursor]
				if !ok {
					break
				}
				if pos, ok := seen[cursor]; ok {
					cycle := append(append([]string{}, chain[pos:]...), cursor)
					report(r, "父子层级成环: "+strings.Join(cycle, " -> "))
					break
				}
				seen[cursor] = len(chain)
				chain = append(chain, cursor)
				if node.parent == nil {
					break
				}
				cursor = *node.parent
			}
		}
	}
	fmt.Fprintf(os.Stderr, "[work-item-hierarchy] 检查完成：共 %d 条事项，%d 条不合规。存量数据未修改。\n", len(items), n)
	return nil
}
func defaultBoards(ctx context.Context, tx pgx.Tx) error {
	rows, e := tx.Query(ctx, "SELECT p.id::text FROM projects p WHERE NOT EXISTS(SELECT 1 FROM kanban_boards b WHERE b.project_id=p.id)")
	if e != nil {
		return e
	}
	projects := []string{}
	for rows.Next() {
		var id string
		if e = rows.Scan(&id); e != nil {
			rows.Close()
			return e
		}
		projects = append(projects, id)
	}
	e = rows.Err()
	rows.Close()
	if e != nil {
		return e
	}
	for _, project := range projects {
		board := uuid4()
		if _, e = tx.Exec(ctx, `INSERT INTO kanban_boards(id,project_id,name,description,board_type,is_active,show_cycle_time,show_lead_time,show_throughput,show_cfd) VALUES($1,$2,'默认看板','项目创建时自动生成的默认看板','project',true,true,true,true,true)`, board, project); e != nil {
			return e
		}
		for i, col := range [][3]string{{"待处理", "needs_triage", `["needs_review","needs_triage","ready_for_planning"]`}, {"进行中", "in_progress", `["in_progress"]`}, {"待验证", "needs_validation", `["needs_validation"]`}, {"完成", "done", `["closed","done"]`}} {
			var wip *int
			if i == 1 {
				n := 5
				wip = &n
			}
			if i == 2 {
				n := 3
				wip = &n
			}
			if _, e = tx.Exec(ctx, `INSERT INTO kanban_columns(id,board_id,name,status_key,statuses,wip_limit,sort_order,is_done_column,is_blocked_column) VALUES($1,$2,$3,$4,$5,$6,$7,$8,false)`, uuid4(), board, col[0], col[1], col[2], wip, i, i == 3); e != nil {
				return e
			}
		}
	}
	return nil
}
