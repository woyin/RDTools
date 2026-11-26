package store

import (
	"context"
	"errors"
	"fmt"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"time"
)

// Interaction represents a user's relationship with an entity.
type Interaction struct {
	ID, UserID, EntityType, EntityID string
	CreatedAt                        time.Time
	UserName                         *string
}

const interactionColumns = `m.id::text,m.user_id::text,m.entity_type,m.entity_id::text,m.created_at,(SELECT COALESCE(NULLIF(u.full_name,''),u.username) FROM users u WHERE u.id=m.user_id)`

func scanInteraction(row pgx.Row) (Interaction, error) {
	var m Interaction
	err := row.Scan(&m.ID, &m.UserID, &m.EntityType, &m.EntityID, &m.CreatedAt, &m.UserName)
	return m, err
}
func (s *Store) interactionAccess(ctx context.Context, p authz.Principal, kind, id, action string) error {
	project, err := resolveEntityProject(ctx, s, kind, id)
	if err != nil {
		return err
	}
	return authz.EnsureProjectPermission(ctx, s, p, &project, authz.ResourceInteractions, action)
}

// MyWatches lists the entities watched by the caller.
func (s *Store) MyWatches(ctx context.Context, user string, entityType *string) ([]Interaction, error) {
	sql := `SELECT ` + interactionColumns + ` FROM watches m WHERE user_id=$1::uuid`
	args := []any{user}
	if entityType != nil && *entityType != "" {
		args = append(args, *entityType)
		sql += ` AND entity_type=$2`
	}
	sql += ` ORDER BY created_at DESC`
	rows, err := s.pool.Query(ctx, sql, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []Interaction{}
	for rows.Next() {
		m, err := scanInteraction(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, m)
	}
	return out, rows.Err()
}

// EntityInteractions lists interactions associated with an entity.
func (s *Store) EntityInteractions(ctx context.Context, p authz.Principal, votes bool, kind, id string) ([]Interaction, error) {
	if err := s.interactionAccess(ctx, p, kind, id, authz.ActionView); err != nil {
		return nil, err
	}
	table := "watches"
	if votes {
		table = "votes"
	}
	rows, err := s.pool.Query(ctx, `SELECT `+interactionColumns+` FROM `+table+` m WHERE entity_type=$1 AND entity_id=$2::uuid ORDER BY created_at`, kind, id)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []Interaction{}
	for rows.Next() {
		m, err := scanInteraction(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, m)
	}
	return out, rows.Err()
}

// InteractionSummary returns counts and caller-specific reaction state for an entity.
func (s *Store) InteractionSummary(ctx context.Context, p authz.Principal, votes bool, kind, id string) (int, *string, error) {
	if err := s.interactionAccess(ctx, p, kind, id, authz.ActionView); err != nil {
		return 0, nil, err
	}
	table := "watches"
	if votes {
		table = "votes"
	}
	var count int
	if err := s.pool.QueryRow(ctx, `SELECT count(*) FROM `+table+` WHERE entity_type=$1 AND entity_id=$2::uuid`, kind, id).Scan(&count); err != nil {
		return 0, nil, err
	}
	var mine string
	err := s.pool.QueryRow(ctx, `SELECT id::text FROM `+table+` WHERE entity_type=$1 AND entity_id=$2::uuid AND user_id=$3::uuid`, kind, id, p.UserID).Scan(&mine)
	if errors.Is(err, pgx.ErrNoRows) {
		return count, nil, nil
	}
	if err != nil {
		return 0, nil, err
	}
	return count, &mine, nil
}

// AddInteraction records the caller's interaction with the target entity.
func (s *Store) AddInteraction(ctx context.Context, p authz.Principal, votes bool, kind, id string) (Interaction, error) {
	if err := s.interactionAccess(ctx, p, kind, id, authz.ActionEdit); err != nil {
		return Interaction{}, err
	}
	table := "watches"
	duplicate := "已经在关注此实体"
	if votes {
		table = "votes"
		duplicate = "已经投过票"
	}
	var exists bool
	if err := s.pool.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM `+table+` WHERE user_id=$1::uuid AND entity_type=$2 AND entity_id=$3::uuid)`, p.UserID, kind, id).Scan(&exists); err != nil {
		return Interaction{}, err
	}
	if exists {
		return Interaction{}, RuleError{Status: 409, Detail: duplicate}
	}
	return scanInteraction(s.pool.QueryRow(ctx, fmt.Sprintf(`INSERT INTO %s AS m(id,user_id,entity_type,entity_id) VALUES(gen_random_uuid(),$1::uuid,$2,$3::uuid) RETURNING `+interactionColumns, table), p.UserID, kind, id))
}

// RemoveInteraction deletes the caller's matching interaction with the target entity.
func (s *Store) RemoveInteraction(ctx context.Context, p authz.Principal, votes bool, kind, id string) error {
	if err := s.interactionAccess(ctx, p, kind, id, authz.ActionEdit); err != nil {
		return err
	}
	table := "watches"
	missing := "未关注此实体"
	if votes {
		table = "votes"
		missing = "未对此实体投票"
	}
	tag, err := s.pool.Exec(ctx, `DELETE FROM `+table+` WHERE user_id=$1::uuid AND entity_type=$2 AND entity_id=$3::uuid`, p.UserID, kind, id)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return RuleError{Status: 404, Detail: missing}
	}
	return nil
}
