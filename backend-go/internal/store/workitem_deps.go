package store

import (
	"context"
	"errors"
	"fmt"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

func extraLinkEndpoint(ctx context.Context, q Querier, p authz.Principal, id, action string) (WorkItem, error) {
	item, err := scanWorkItemRow(q.QueryRow(ctx, workItemSelect+` WHERE w.id=$1::uuid`, id))
	if errors.Is(err, pgx.ErrNoRows) {
		return item, ErrNotFound
	}
	if err != nil {
		return item, err
	}
	return item, EnsureWorkItemAccess(ctx, q, p.UserID, p.IsAdmin, item, action)
}

func extraLinkBrief(item WorkItem) WikiObject {
	var key any
	if item.ProjectKey != nil && item.Number != nil {
		key = fmt.Sprintf("%s-%d", *item.ProjectKey, *item.Number)
	}
	return WikiObject{"id": item.ID, "key": key, "title": item.Title, "status": item.Status, "type": item.Type}
}

func (s *Store) extraLinkResponse(ctx context.Context, q Querier, p authz.Principal, link WikiObject, id, action string) (WikiObject, error) {
	if link["link_type"] == "blocked_by" {
		link["source_id"], link["target_id"] = link["target_id"], link["source_id"]
		link["link_type"] = "blocks"
	}
	source, err := extraLinkEndpoint(ctx, q, p, link["source_id"].(string), action)
	if err != nil {
		return nil, err
	}
	target, err := extraLinkEndpoint(ctx, q, p, link["target_id"].(string), action)
	if err != nil {
		return nil, err
	}
	delete(link, "updated_at")
	link["source"], link["target"] = extraLinkBrief(source), extraLinkBrief(target)
	link["direction"] = "incoming"
	if source.ID == id {
		link["direction"] = "outgoing"
	}
	link["blocker_done"] = nil
	if link["link_type"] == "blocks" {
		category, err := s.statusCategoryFor(ctx, q, source.ProjectID, source.Status)
		if err != nil {
			return nil, err
		}
		link["blocker_done"] = category == "done"
	}
	return link, nil
}

// ListExtraWorkItemLinks returns every link that touches the item, rewritten to
// the perspective of that item, inside one read transaction. Links whose other
// endpoint the principal cannot view, or that no longer exist, are skipped.
func (s *Store) ListExtraWorkItemLinks(ctx context.Context, p authz.Principal, id string) ([]WikiObject, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	links, err := wikiMany(ctx, tx, `SELECT to_jsonb(l) FROM work_item_links l WHERE source_id=$1::uuid OR target_id=$1::uuid ORDER BY created_at,id`, id)
	if err != nil {
		return nil, err
	}
	visible := make([]WikiObject, 0, len(links))
	for _, link := range links {
		response, err := s.extraLinkResponse(ctx, tx, p, link, id, authz.ActionView)
		if errors.Is(err, ErrNotFound) || errors.Is(err, ErrNoItemAccess) || errors.Is(err, authz.ErrNotProjectMember) || errors.Is(err, authz.ErrPermissionDenied) {
			continue
		}
		if err != nil {
			return nil, err
		}
		visible = append(visible, response)
	}
	return visible, tx.Commit(ctx)
}

// CreateExtraWorkItemLink creates one link in a transaction. "blocks" and
// "blocked_by" use the canonical blocker path; "duplicates" and "relates_to"
// lock the project row and reject self links, cross-project endpoints and
// duplicate links (409). An unknown kind returns 422.
func (s *Store) CreateExtraWorkItemLink(ctx context.Context, p authz.Principal, source, target, kind string) (WikiObject, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	var link WikiObject
	switch kind {
	case "blocks", "blocked_by":
		link, _, err = s.CanonicalWorkItemBlockTx(ctx, tx, p, source, target, kind, false, "http")
	case "duplicates", "relates_to":
		link, err = createExtraRelation(ctx, tx, p, source, target, kind)
	default:
		return nil, RuleError{Status: 422, Detail: "关联类型无效"}
	}
	if err != nil {
		return nil, err
	}
	response, err := s.extraLinkResponse(ctx, tx, p, link, source, authz.ActionEdit)
	if err != nil {
		return nil, err
	}
	return response, tx.Commit(ctx)
}

func createExtraRelation(ctx context.Context, tx pgx.Tx, p authz.Principal, source, target, kind string) (WikiObject, error) {
	a, err := extraLinkEndpoint(ctx, tx, p, source, authz.ActionEdit)
	if err != nil {
		return nil, err
	}
	b, err := extraLinkEndpoint(ctx, tx, p, target, authz.ActionEdit)
	if err != nil {
		return nil, err
	}
	if a.ID == b.ID {
		return nil, RuleError{Status: 422, Detail: "事项不能与自身建立关联"}
	}
	if a.ProjectID == nil || b.ProjectID == nil || *a.ProjectID != *b.ProjectID {
		return nil, RuleError{Status: 422, Detail: "事项依赖仅支持同一项目内的事项"}
	}
	var locked string
	if err = tx.QueryRow(ctx, `SELECT id::text FROM projects WHERE id=$1::uuid FOR UPDATE`, *a.ProjectID).Scan(&locked); err != nil {
		return nil, err
	}
	var exists bool
	err = tx.QueryRow(ctx, `SELECT EXISTS(SELECT FROM work_item_links WHERE link_type=$3 AND ((source_id=$1::uuid AND target_id=$2::uuid) OR (source_id=$2::uuid AND target_id=$1::uuid)))`, source, target, kind).Scan(&exists)
	if err != nil {
		return nil, err
	}
	if exists {
		return nil, RuleError{Status: 409, Detail: "该关联已存在"}
	}
	link, err := wikiOne(ctx, tx, `INSERT INTO work_item_links AS l(id,source_id,target_id,link_type,created_at) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3,now()) RETURNING to_jsonb(l)`, source, target, kind)
	if err != nil {
		return nil, err
	}
	return link, canonicalBlockAuditTx(ctx, tx, p, link, false, "http")
}

// DeleteExtraWorkItemLink removes one link of the item in a transaction.
// Blocker links use the canonical delete path; other kinds check edit access on
// both endpoints first. A missing link returns a 404 RuleError.
func (s *Store) DeleteExtraWorkItemLink(ctx context.Context, p authz.Principal, id, linkID string) error {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	link, err := wikiOne(ctx, tx, `SELECT to_jsonb(l) FROM work_item_links l WHERE id=$1::uuid AND (source_id=$2::uuid OR target_id=$2::uuid)`, linkID, id)
	if err != nil {
		var rule RuleError
		if errors.As(err, &rule) && rule.Status == 404 {
			return RuleError{Status: 404, Detail: "关联不存在"}
		}
		return err
	}
	if link["link_type"] == "blocks" || link["link_type"] == "blocked_by" {
		if _, err = s.DeleteCanonicalWorkItemBlockTx(ctx, tx, p, linkID, "http"); err != nil {
			return err
		}
		return tx.Commit(ctx)
	}
	for _, key := range []string{"source_id", "target_id"} {
		if _, err = extraLinkEndpoint(ctx, tx, p, link[key].(string), authz.ActionEdit); err != nil {
			return err
		}
	}
	tag, err := tx.Exec(ctx, `DELETE FROM work_item_links WHERE id=$1::uuid`, linkID)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return RuleError{Status: 404, Detail: "关联不存在"}
	}
	if link["source_id"] != id {
		link["source_id"], link["target_id"] = link["target_id"], link["source_id"]
	}
	if err = canonicalBlockAuditTx(ctx, tx, p, link, true, "http"); err != nil {
		return err
	}
	return tx.Commit(ctx)
}
