package store

import (
	"context"
	"errors"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// AttachmentAccess resolves the canonical entity scope before applying the shared guard.
func (s *Store) AttachmentAccess(ctx context.Context, p authz.Principal, kind, id, action string) error {
	pid, err := resolveEntityProject(ctx, s.pool, kind, id)
	if err != nil {
		return err
	}
	return authz.EnsureProjectPermission(ctx, s, p, &pid, authz.ResourceAttachments, action)
}

// Attachment describes stored file metadata and its owning entity.
func (s *Store) Attachment(ctx context.Context, id string) (WikiObject, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	out, err := wikiOne(ctx, tx, `SELECT to_jsonb(t) FROM attachments t WHERE id=$1::uuid`, id)
	var rule RuleError
	if errors.As(err, &rule) && rule.Status == 404 {
		err = RuleError{Status: 404, Detail: "附件不存在"}
	}
	return out, err
}

// CreateAttachment records a file attachment after checking access to the target entity.
func (s *Store) CreateAttachment(ctx context.Context, p authz.Principal, b WikiObject) (WikiObject, error) {
	if err := s.AttachmentAccess(ctx, p, b["entity_type"].(string), b["entity_id"].(string), authz.ActionCreate); err != nil {
		return nil, err
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	out, err := wikiOne(ctx, tx, `INSERT INTO attachments AS t(id,entity_type,entity_id,uploaded_by,filename,content_type,file_size,storage_path,created_at,updated_at) VALUES(gen_random_uuid(),$1,$2::uuid,$3::uuid,$4,$5,$6,$7,now(),now()) RETURNING to_jsonb(t)-'storage_path'`, b["entity_type"], b["entity_id"], p.UserID, b["filename"], b["content_type"], b["file_size"], b["storage_path"])
	if err != nil {
		return nil, err
	}
	return out, tx.Commit(ctx)
}

// ListAttachments returns attachments associated with the requested entity.
func (s *Store) ListAttachments(ctx context.Context, p authz.Principal, kind, id string) ([]WikiObject, error) {
	if err := s.AttachmentAccess(ctx, p, kind, id, authz.ActionView); err != nil {
		return nil, err
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	return wikiMany(ctx, tx, `SELECT to_jsonb(t)-'storage_path' FROM attachments t WHERE entity_type=$1 AND entity_id=$2::uuid ORDER BY created_at DESC`, kind, id)
}

// DeleteAttachment removes attachment metadata after checking the caller's access.
func (s *Store) DeleteAttachment(ctx context.Context, p authz.Principal, id string, removeFile func(string) error) error {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	b, err := wikiOne(ctx, tx, `SELECT to_jsonb(t) FROM attachments t WHERE id=$1::uuid FOR UPDATE`, id)
	var missing RuleError
	if errors.As(err, &missing) && missing.Status == 404 {
		return RuleError{Status: 404, Detail: "附件不存在"}
	}
	if err != nil {
		return err
	}
	pid, err := resolveEntityProject(ctx, tx, b["entity_type"].(string), b["entity_id"].(string))
	if err != nil {
		return err
	}
	if err = authz.EnsureProjectPermission(ctx, tx, p, &pid, authz.ResourceAttachments, authz.ActionDelete); err != nil {
		return err
	}
	if b["uploaded_by"] != p.UserID && !p.IsAdmin {
		return RuleError{Status: 403, Detail: "只能删除自己上传的附件"}
	}
	if err = removeFile(b["storage_path"].(string)); err != nil {
		return err
	}
	if _, err = tx.Exec(ctx, `DELETE FROM attachments WHERE id=$1::uuid`, id); err != nil {
		return err
	}
	return tx.Commit(ctx)
}
