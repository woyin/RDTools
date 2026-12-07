package store

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// Comment represents a persisted comment and its author information.
type Comment struct {
	ID         string
	EntityType string
	EntityID   string
	AuthorID   string
	Content    string
	ParentID   *string
	CreatedAt  time.Time
	AuthorName *string
}

const commentColumns = `c.id::text,c.entity_type,c.entity_id::text,c.author_id::text,c.content,c.parent_id::text,c.created_at,(SELECT COALESCE(NULLIF(u.full_name,''),u.username) FROM users u WHERE u.id=c.author_id)`

func scanComment(row pgx.Row) (Comment, error) {
	var c Comment
	err := row.Scan(&c.ID, &c.EntityType, &c.EntityID, &c.AuthorID, &c.Content, &c.ParentID, &c.CreatedAt, &c.AuthorName)
	if errors.Is(err, pgx.ErrNoRows) {
		err = RuleError{Status: 404, Detail: "评论不存在"}
	}
	return c, err
}

func commentPermission(ctx context.Context, q Querier, user User, kind, id, action string) (string, error) {
	project, err := resolveEntityProject(ctx, q, kind, id)
	if err != nil {
		return "", err
	}
	return project, authz.EnsureProjectPermission(ctx, q, Principal(user.ID, user.Role == "admin"), &project, authz.ResourceComments, action)
}

// ListComments returns comments for an entity the caller can view.
func (s *Store) ListComments(ctx context.Context, user User, kind, id string) ([]Comment, error) {
	if _, err := commentPermission(ctx, s, user, kind, id, authz.ActionView); err != nil {
		return nil, err
	}
	rows, err := s.pool.Query(ctx, `SELECT `+commentColumns+` FROM comments c WHERE entity_type=$1 AND entity_id=$2::uuid ORDER BY created_at`, kind, id)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []Comment{}
	for rows.Next() {
		c, err := scanComment(rows)
		if err != nil {
			return nil, err
		}
		result = append(result, c)
	}
	return result, rows.Err()
}

// CreateComment authorizes the target and stores the comment together with its effects in a transaction.
func (s *Store) CreateComment(ctx context.Context, user User, kind, id, content string, parent *string, email CommentEmailConfig) (Comment, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return Comment{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	project, err := commentPermission(ctx, tx, user, kind, id, authz.ActionCreate)
	if err != nil {
		return Comment{}, err
	}
	if parent != nil {
		var valid bool
		err = tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM comments WHERE id=$1::uuid AND entity_type=$2 AND entity_id=$3::uuid)`, *parent, kind, id).Scan(&valid)
		if err != nil {
			return Comment{}, err
		}
		if !valid {
			return Comment{}, RuleError{Status: 400, Detail: "父评论不属于当前实体"}
		}
	}
	c, err := scanComment(tx.QueryRow(ctx, `INSERT INTO comments AS c(id,entity_type,entity_id,author_id,content,parent_id,created_at,updated_at) VALUES(gen_random_uuid(),$1,$2::uuid,$3::uuid,$4,$5::uuid,now(),now()) RETURNING `+commentColumns, kind, id, user.ID, content, parent))
	if err != nil {
		return c, err
	}
	if err = commentCreateEffects(ctx, tx, user, project, c, email); err != nil {
		return c, err
	}
	var sequence int64
	if err = tx.QueryRow(ctx, `UPDATE projects SET event_sequence=event_sequence+1 WHERE id=$1::uuid RETURNING event_sequence`, project).Scan(&sequence); err != nil {
		return c, err
	}
	_, err = tx.Exec(ctx, `INSERT INTO activity_logs(id,project_id,project_sequence,user_id,action,entity_type,entity_id,entity_title,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2,$3::uuid,'comment.added',$4,$5::uuid,$6,now(),now())`, project, sequence, user.ID, kind, id, kind+" 评论")
	if err != nil {
		return c, err
	}
	if err = notifyProjectEvent(ctx, tx, &project); err != nil {
		return c, err
	}
	return c, tx.Commit(ctx)
}

// MutateComment applies an authorized edit or removal to a stored comment.
func (s *Store) MutateComment(ctx context.Context, user User, id, content string, remove bool, email CommentEmailConfig) (Comment, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return Comment{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	c, err := scanComment(tx.QueryRow(ctx, `SELECT `+commentColumns+` FROM comments c WHERE c.id=$1::uuid FOR UPDATE`, id))
	if err != nil {
		return c, err
	}
	if !remove && c.AuthorID != user.ID {
		return c, RuleError{Status: 403, Detail: "只能编辑自己的评论"}
	}
	project, err := commentPermission(ctx, tx, user, c.EntityType, c.EntityID, authz.ActionEdit)
	if err != nil {
		return c, err
	}
	if remove {
		if c.AuthorID != user.ID && user.Role != "admin" {
			return c, RuleError{Status: 403, Detail: "只能删除自己的评论"}
		}
		_, err = tx.Exec(ctx, `DELETE FROM comments WHERE id=$1::uuid`, id)
	} else {
		old := c.Content
		c, err = scanComment(tx.QueryRow(ctx, `UPDATE comments c SET content=$2,updated_at=now() WHERE id=$1::uuid RETURNING `+commentColumns, id, content))
		if err == nil {
			err = commentMentionEffects(ctx, tx, user, project, c, old, email)
		}
	}
	if err != nil {
		return c, err
	}
	return c, tx.Commit(ctx)
}
