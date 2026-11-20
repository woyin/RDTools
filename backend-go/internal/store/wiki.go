package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"sort"
)

// WikiObject uses the public Wiki field names. SQL constructs only public fields.
type WikiObject = map[string]any

func wikiOne(ctx context.Context, tx pgx.Tx, sql string, args ...any) (WikiObject, error) {
	var raw []byte
	err := tx.QueryRow(ctx, sql, args...).Scan(&raw)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, RuleError{Status: 404, Detail: "Wiki页面不存在"}
	}
	if err != nil {
		return nil, err
	}
	var v WikiObject
	err = json.Unmarshal(raw, &v)
	return v, err
}
func wikiMany(ctx context.Context, tx pgx.Tx, sql string, args ...any) ([]WikiObject, error) {
	rows, err := tx.Query(ctx, sql, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []WikiObject{}
	for rows.Next() {
		var raw []byte
		if err = rows.Scan(&raw); err != nil {
			return nil, err
		}
		var v WikiObject
		if err = json.Unmarshal(raw, &v); err != nil {
			return nil, err
		}
		out = append(out, v)
	}
	return out, rows.Err()
}

const wikiPageJSON = `to_jsonb(t)||jsonb_build_object('author_name',coalesce(nullif(u.full_name,''),u.username))`
const wikiVersionJSON = `(to_jsonb(t)-'updated_at')||jsonb_build_object('editor_name',coalesce(nullif(u.full_name,''),u.username))`
const wikiCommentJSON = `(to_jsonb(t)-'updated_at')||jsonb_build_object('author_name',coalesce(nullif(u.full_name,''),u.username))`

func wikiUpdate(ctx context.Context, tx pgx.Tx, table, id string, body WikiObject, fields []string) error {
	args := []any{id}
	sql := `UPDATE ` + table + ` SET updated_at=now()`
	for _, f := range fields {
		if v, ok := body[f]; ok {
			args = append(args, v)
			sql += fmt.Sprintf(",%s=$%d", f, len(args))
		}
	}
	_, err := tx.Exec(ctx, sql+` WHERE id=$1::uuid`, args...)
	return err
}

// Wiki executes a Wiki use case atomically, using the shared project guard.
func (s *Store) Wiki(ctx context.Context, p authz.Principal, op, id, child string, b WikiObject) (any, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	var pid string
	switch op {
	case "spaces-list", "spaces-create", "search":
		pid, _ = b["project_id"].(string)
	case "spaces-get", "spaces-update", "spaces-delete", "pages-list", "pages-tree", "pages-create":
		sid := id
		if op == "pages-create" {
			sid, _ = b["space_id"].(string)
		}
		err = tx.QueryRow(ctx, `SELECT project_id::text FROM wiki_spaces WHERE id=$1::uuid`, sid).Scan(&pid)
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, RuleError{Status: 404, Detail: "Wiki空间不存在"}
		}
	case "comments-delete":
		var author string
		err = tx.QueryRow(ctx, `SELECT author_id::text FROM wiki_comments WHERE id=$1::uuid`, id).Scan(&author)
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, RuleError{Status: 404, Detail: "评论不存在"}
		}
		if err != nil {
			return nil, err
		}
		if author != p.UserID {
			return nil, RuleError{Status: 403, Detail: "只能删除自己的评论"}
		}
		_, err = tx.Exec(ctx, `DELETE FROM wiki_comments WHERE id=$1::uuid`, id)
		if err != nil {
			return nil, err
		}
		return nil, tx.Commit(ctx)
	default:
		err = tx.QueryRow(ctx, `SELECT s.project_id::text FROM wiki_pages t JOIN wiki_spaces s ON s.id=t.space_id WHERE t.id=$1::uuid`, id).Scan(&pid)
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, RuleError{Status: 404, Detail: "Wiki页面不存在"}
		}
	}
	if err != nil {
		return nil, err
	}
	action := authz.ActionView
	switch op {
	case "spaces-create", "spaces-update", "pages-create", "pages-update":
		action = authz.ActionEdit
	case "spaces-delete", "pages-delete":
		action = authz.ActionDelete
	}
	if err = authz.EnsureProjectPermission(ctx, tx, p, &pid, authz.ResourceProjects, action); err != nil {
		return nil, err
	}
	var out any
	switch op {
	case "spaces-list":
		out, err = wikiMany(ctx, tx, `SELECT to_jsonb(t) FROM wiki_spaces t WHERE project_id=$1::uuid`, pid)
	case "spaces-create":
		out, err = wikiOne(ctx, tx, `INSERT INTO wiki_spaces AS t(id,project_id,name,description,icon,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2,$3,$4,now(),now()) RETURNING to_jsonb(t)`, pid, b["name"], b["description"], b["icon"])
	case "spaces-update":
		err = wikiUpdate(ctx, tx, "wiki_spaces", id, b, []string{"name", "description", "icon"})
		if err == nil {
			out, err = wikiOne(ctx, tx, `SELECT to_jsonb(t) FROM wiki_spaces t WHERE id=$1::uuid`, id)
		}
	case "spaces-get":
		out, err = wikiOne(ctx, tx, `SELECT to_jsonb(t) FROM wiki_spaces t WHERE id=$1::uuid`, id)
	case "spaces-delete":
		// SQLAlchemy deletes the dependent pages, versions and comments before the space.
		_, err = tx.Exec(ctx, `DELETE FROM wiki_comments WHERE page_id IN(SELECT id FROM wiki_pages WHERE space_id=$1::uuid)`, id)
		if err == nil {
			_, err = tx.Exec(ctx, `DELETE FROM wiki_page_versions WHERE page_id IN(SELECT id FROM wiki_pages WHERE space_id=$1::uuid)`, id)
		}
		if err == nil {
			_, err = tx.Exec(ctx, `DELETE FROM wiki_pages WHERE space_id=$1::uuid`, id)
		}
		if err == nil {
			_, err = tx.Exec(ctx, `DELETE FROM wiki_spaces WHERE id=$1::uuid`, id)
		}
	case "pages-list", "pages-tree":
		var pages []WikiObject
		pages, err = wikiMany(ctx, tx, `SELECT `+wikiPageJSON+` FROM wiki_pages t LEFT JOIN users u ON u.id=t.author_id WHERE space_id=$1::uuid AND NOT is_archived`, id)
		out = pages
		if op == "pages-tree" && err == nil {
			out = wikiTree(pages)
		}
	case "pages-create":
		var page WikiObject
		page, err = wikiOne(ctx, tx, `INSERT INTO wiki_pages AS t(id,space_id,parent_id,title,content,author_id,sort_order,is_archived,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3,$4,$5::uuid,0,false,now(),now()) RETURNING to_jsonb(t)`, b["space_id"], b["parent_id"], b["title"], b["content"], p.UserID)
		if err == nil {
			id = page["id"].(string)
			_, err = tx.Exec(ctx, `INSERT INTO wiki_page_versions(id,page_id,content,version_number,edited_by,edit_summary,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,coalesce($2,''),1,$3::uuid,'初始版本',now(),now())`, id, b["content"], p.UserID)
		}
		if err == nil {
			out, err = wikiOne(ctx, tx, `SELECT `+wikiPageJSON+` FROM wiki_pages t LEFT JOIN users u ON u.id=t.author_id WHERE t.id=$1::uuid`, id)
		}
	case "pages-get":
		out, err = wikiOne(ctx, tx, `SELECT `+wikiPageJSON+` FROM wiki_pages t LEFT JOIN users u ON u.id=t.author_id WHERE t.id=$1::uuid`, id)
	case "pages-update":
		var old *string
		err = tx.QueryRow(ctx, `SELECT content FROM wiki_pages WHERE id=$1::uuid FOR UPDATE`, id).Scan(&old)
		if err == nil {
			err = wikiUpdate(ctx, tx, "wiki_pages", id, b, []string{"title", "content", "parent_id", "sort_order"})
		}
		content, present := b["content"]
		changed := present && ((old == nil && content != nil) || (old != nil && content != *old))
		if err == nil && changed {
			_, err = tx.Exec(ctx, `INSERT INTO wiki_page_versions(id,page_id,content,version_number,edited_by,edit_summary,created_at,updated_at) SELECT gen_random_uuid(),$1::uuid,coalesce($2,''),coalesce(max(version_number),0)+1,$3::uuid,$4,now(),now() FROM wiki_page_versions WHERE page_id=$1::uuid`, id, content, p.UserID, b["edit_summary"])
		}
		if err == nil {
			out, err = wikiOne(ctx, tx, `SELECT `+wikiPageJSON+` FROM wiki_pages t LEFT JOIN users u ON u.id=t.author_id WHERE t.id=$1::uuid`, id)
		}
	case "pages-delete":
		_, err = tx.Exec(ctx, `UPDATE wiki_pages SET is_archived=true,updated_at=now() WHERE id=$1::uuid`, id)
	case "versions-list":
		out, err = wikiMany(ctx, tx, `SELECT `+wikiVersionJSON+` FROM wiki_page_versions t LEFT JOIN users u ON u.id=t.edited_by WHERE page_id=$1::uuid ORDER BY version_number DESC`, id)
	case "versions-get":
		out, err = wikiOne(ctx, tx, `SELECT `+wikiVersionJSON+` FROM wiki_page_versions t LEFT JOIN users u ON u.id=t.edited_by WHERE page_id=$1::uuid AND t.id=$2::uuid`, id, child)
		var rule RuleError
		if errors.As(err, &rule) && rule.Status == 404 {
			err = RuleError{Status: 404, Detail: "版本不存在"}
		}
	case "comments-list":
		out, err = wikiMany(ctx, tx, `SELECT `+wikiCommentJSON+` FROM wiki_comments t LEFT JOIN users u ON u.id=t.author_id WHERE page_id=$1::uuid ORDER BY t.created_at`, id)
	case "comments-create":
		var c WikiObject
		c, err = wikiOne(ctx, tx, `INSERT INTO wiki_comments AS t(id,page_id,author_id,content,parent_id,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3,$4::uuid,now(),now()) RETURNING to_jsonb(t)`, id, p.UserID, b["content"], b["parent_id"])
		if err == nil {
			out, err = wikiOne(ctx, tx, `SELECT `+wikiCommentJSON+` FROM wiki_comments t LEFT JOIN users u ON u.id=t.author_id WHERE t.id=$1::uuid`, c["id"])
		}
	case "search":
		out, err = wikiMany(ctx, tx, `SELECT jsonb_build_object('page_id',t.id,'title',t.title,'space_name',s.name,'snippet',substr(t.content,1,200),'updated_at',t.updated_at) FROM wiki_pages t JOIN wiki_spaces s ON s.id=t.space_id WHERE s.project_id=$1::uuid AND NOT t.is_archived AND (t.title ILIKE $2 OR t.content ILIKE $2) ORDER BY t.updated_at DESC`, pid, "%"+b["q"].(string)+"%")
	}
	if err != nil {
		return nil, err
	}
	return out, tx.Commit(ctx)
}
func wikiTree(pages []WikiObject) []WikiObject {
	nodes := map[string]WikiObject{}
	for _, p := range pages {
		p["children"] = []WikiObject{}
		nodes[p["id"].(string)] = p
	}
	roots := []WikiObject{}
	for _, p := range pages {
		parent, _ := p["parent_id"].(string)
		if n := nodes[parent]; n != nil {
			n["children"] = append(n["children"].([]WikiObject), p)
		} else {
			roots = append(roots, p)
		}
	}
	less := func(a, b WikiObject) bool { return a["sort_order"].(float64) < b["sort_order"].(float64) }
	for _, n := range nodes {
		c := n["children"].([]WikiObject)
		sort.SliceStable(c, func(i, j int) bool { return less(c[i], c[j]) })
	}
	sort.SliceStable(roots, func(i, j int) bool { return less(roots[i], roots[j]) })
	return roots
}
