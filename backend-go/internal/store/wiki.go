package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"sort"
	"strings"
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
// The whole use case runs in one transaction. The project is resolved first
// from the request or from the space, page or comment row. Permission is
// checked on that project (view, edit or delete by op) before any data
// operation. Exception: comments-delete skips the project check and instead
// allows only the comment author. pages-update locks the page row FOR UPDATE
// and writes a new version row only when the content changed.
func (s *Store) Wiki(ctx context.Context, p authz.Principal, op, id, child string, b WikiObject) (any, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	if op == "comments-delete" {
		return nil, wikiDeleteComment(ctx, tx, p, id)
	}
	pid, err := wikiProjectID(ctx, tx, op, id, b)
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
	switch {
	case strings.HasPrefix(op, "spaces-"):
		out, err = wikiSpaceOp(ctx, tx, op, id, pid, b)
	case strings.HasPrefix(op, "pages-"):
		out, err = wikiPageOp(ctx, tx, p, op, id, b)
	default:
		out, err = wikiVersionCommentOp(ctx, tx, p, op, id, child, pid, b)
	}
	if err != nil {
		return nil, err
	}
	return out, tx.Commit(ctx)
}

// wikiDeleteComment deletes a comment and commits tx. Only the author may
// delete it (403 otherwise); a missing comment returns 404.
func wikiDeleteComment(ctx context.Context, tx pgx.Tx, p authz.Principal, id string) error {
	var author string
	err := tx.QueryRow(ctx, `SELECT author_id::text FROM wiki_comments WHERE id=$1::uuid`, id).Scan(&author)
	if errors.Is(err, pgx.ErrNoRows) {
		return RuleError{Status: 404, Detail: "评论不存在"}
	}
	if err != nil {
		return err
	}
	if author != p.UserID {
		return RuleError{Status: 403, Detail: "只能删除自己的评论"}
	}
	if _, err = tx.Exec(ctx, `DELETE FROM wiki_comments WHERE id=$1::uuid`, id); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

// wikiProjectID resolves the project that guards op. Space-level ops read the
// request or the space row; every other op resolves through the page row.
func wikiProjectID(ctx context.Context, tx pgx.Tx, op, id string, b WikiObject) (string, error) {
	var pid string
	switch op {
	case "spaces-list", "spaces-create", "search":
		pid, _ = b["project_id"].(string)
		return pid, nil
	case "spaces-get", "spaces-update", "spaces-delete", "pages-list", "pages-tree", "pages-create":
		sid := id
		if op == "pages-create" {
			sid, _ = b["space_id"].(string)
		}
		err := tx.QueryRow(ctx, `SELECT project_id::text FROM wiki_spaces WHERE id=$1::uuid`, sid).Scan(&pid)
		if errors.Is(err, pgx.ErrNoRows) {
			return "", RuleError{Status: 404, Detail: "Wiki空间不存在"}
		}
		return pid, err
	default:
		err := tx.QueryRow(ctx, `SELECT s.project_id::text FROM wiki_pages t JOIN wiki_spaces s ON s.id=t.space_id WHERE t.id=$1::uuid`, id).Scan(&pid)
		if errors.Is(err, pgx.ErrNoRows) {
			return "", RuleError{Status: 404, Detail: "Wiki页面不存在"}
		}
		return pid, err
	}
}

// wikiSpaceOp runs the spaces-* operations. Deleting a space removes comments,
// versions and pages first, matching the SQLAlchemy cascade order.
func wikiSpaceOp(ctx context.Context, tx pgx.Tx, op, id, pid string, b WikiObject) (any, error) {
	switch op {
	case "spaces-list":
		return wikiMany(ctx, tx, `SELECT to_jsonb(t) FROM wiki_spaces t WHERE project_id=$1::uuid`, pid)
	case "spaces-create":
		return wikiOne(ctx, tx, `INSERT INTO wiki_spaces AS t(id,project_id,name,description,icon,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2,$3,$4,now(),now()) RETURNING to_jsonb(t)`, pid, b["name"], b["description"], b["icon"])
	case "spaces-update":
		if err := wikiUpdate(ctx, tx, "wiki_spaces", id, b, []string{"name", "description", "icon"}); err != nil {
			return nil, err
		}
		return wikiOne(ctx, tx, `SELECT to_jsonb(t) FROM wiki_spaces t WHERE id=$1::uuid`, id)
	case "spaces-get":
		return wikiOne(ctx, tx, `SELECT to_jsonb(t) FROM wiki_spaces t WHERE id=$1::uuid`, id)
	case "spaces-delete":
		for _, stmt := range []string{
			`DELETE FROM wiki_comments WHERE page_id IN(SELECT id FROM wiki_pages WHERE space_id=$1::uuid)`,
			`DELETE FROM wiki_page_versions WHERE page_id IN(SELECT id FROM wiki_pages WHERE space_id=$1::uuid)`,
			`DELETE FROM wiki_pages WHERE space_id=$1::uuid`,
			`DELETE FROM wiki_spaces WHERE id=$1::uuid`,
		} {
			if _, err := tx.Exec(ctx, stmt, id); err != nil {
				return nil, err
			}
		}
	}
	return nil, nil
}

// wikiPageOp runs the pages-* operations. pages-create also writes version 1;
// pages-update locks the page row and appends a version only on a content change.
func wikiPageOp(ctx context.Context, tx pgx.Tx, p authz.Principal, op, id string, b WikiObject) (any, error) {
	const pageSelect = `SELECT ` + wikiPageJSON + ` FROM wiki_pages t LEFT JOIN users u ON u.id=t.author_id WHERE t.id=$1::uuid`
	switch op {
	case "pages-list", "pages-tree":
		pages, err := wikiMany(ctx, tx, `SELECT `+wikiPageJSON+` FROM wiki_pages t LEFT JOIN users u ON u.id=t.author_id WHERE space_id=$1::uuid AND NOT is_archived`, id)
		if err != nil {
			return nil, err
		}
		if op == "pages-tree" {
			return wikiTree(pages), nil
		}
		return pages, nil
	case "pages-create":
		page, err := wikiOne(ctx, tx, `INSERT INTO wiki_pages AS t(id,space_id,parent_id,title,content,author_id,sort_order,is_archived,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3,$4,$5::uuid,0,false,now(),now()) RETURNING to_jsonb(t)`, b["space_id"], b["parent_id"], b["title"], b["content"], p.UserID)
		if err != nil {
			return nil, err
		}
		pageID := page["id"].(string)
		if _, err = tx.Exec(ctx, `INSERT INTO wiki_page_versions(id,page_id,content,version_number,edited_by,edit_summary,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,coalesce($2,''),1,$3::uuid,'初始版本',now(),now())`, pageID, b["content"], p.UserID); err != nil {
			return nil, err
		}
		return wikiOne(ctx, tx, pageSelect, pageID)
	case "pages-get":
		return wikiOne(ctx, tx, pageSelect, id)
	case "pages-update":
		var old *string
		if err := tx.QueryRow(ctx, `SELECT content FROM wiki_pages WHERE id=$1::uuid FOR UPDATE`, id).Scan(&old); err != nil {
			return nil, err
		}
		if err := wikiUpdate(ctx, tx, "wiki_pages", id, b, []string{"title", "content", "parent_id", "sort_order"}); err != nil {
			return nil, err
		}
		content, present := b["content"]
		changed := present && ((old == nil && content != nil) || (old != nil && content != *old))
		if changed {
			if _, err := tx.Exec(ctx, `INSERT INTO wiki_page_versions(id,page_id,content,version_number,edited_by,edit_summary,created_at,updated_at) SELECT gen_random_uuid(),$1::uuid,coalesce($2,''),coalesce(max(version_number),0)+1,$3::uuid,$4,now(),now() FROM wiki_page_versions WHERE page_id=$1::uuid`, id, content, p.UserID, b["edit_summary"]); err != nil {
				return nil, err
			}
		}
		return wikiOne(ctx, tx, pageSelect, id)
	case "pages-delete":
		_, err := tx.Exec(ctx, `UPDATE wiki_pages SET is_archived=true,updated_at=now() WHERE id=$1::uuid`, id)
		return nil, err
	}
	return nil, nil
}

// wikiVersionCommentOp runs the versions-*, comments-* and search operations.
// A missing version maps the generic 404 to "版本不存在".
func wikiVersionCommentOp(ctx context.Context, tx pgx.Tx, p authz.Principal, op, id, child, pid string, b WikiObject) (any, error) {
	switch op {
	case "versions-list":
		return wikiMany(ctx, tx, `SELECT `+wikiVersionJSON+` FROM wiki_page_versions t LEFT JOIN users u ON u.id=t.edited_by WHERE page_id=$1::uuid ORDER BY version_number DESC`, id)
	case "versions-get":
		out, err := wikiOne(ctx, tx, `SELECT `+wikiVersionJSON+` FROM wiki_page_versions t LEFT JOIN users u ON u.id=t.edited_by WHERE page_id=$1::uuid AND t.id=$2::uuid`, id, child)
		var rule RuleError
		if errors.As(err, &rule) && rule.Status == 404 {
			err = RuleError{Status: 404, Detail: "版本不存在"}
		}
		return out, err
	case "comments-list":
		return wikiMany(ctx, tx, `SELECT `+wikiCommentJSON+` FROM wiki_comments t LEFT JOIN users u ON u.id=t.author_id WHERE page_id=$1::uuid ORDER BY t.created_at`, id)
	case "comments-create":
		c, err := wikiOne(ctx, tx, `INSERT INTO wiki_comments AS t(id,page_id,author_id,content,parent_id,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3,$4::uuid,now(),now()) RETURNING to_jsonb(t)`, id, p.UserID, b["content"], b["parent_id"])
		if err != nil {
			return nil, err
		}
		return wikiOne(ctx, tx, `SELECT `+wikiCommentJSON+` FROM wiki_comments t LEFT JOIN users u ON u.id=t.author_id WHERE t.id=$1::uuid`, c["id"])
	case "search":
		return wikiMany(ctx, tx, `SELECT jsonb_build_object('page_id',t.id,'title',t.title,'space_name',s.name,'snippet',substr(t.content,1,200),'updated_at',t.updated_at) FROM wiki_pages t JOIN wiki_spaces s ON s.id=t.space_id WHERE s.project_id=$1::uuid AND NOT t.is_archived AND (t.title ILIKE $2 OR t.content ILIKE $2) ORDER BY t.updated_at DESC`, pid, "%"+b["q"].(string)+"%")
	}
	return nil, nil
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
