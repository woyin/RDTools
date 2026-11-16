package store

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
)

// ErrRolePermissionNotFound reports a missing role_permissions row.
var ErrRolePermissionNotFound = errors.New("permission row not found")

// RolePermission carries the columns RolePermissionResponse exposes.
type RolePermission struct {
	ID        string
	ProjectID *string
	Role      string
	Resource  string
	Action    string
	Allowed   bool
	CreatedAt time.Time
	UpdatedAt time.Time
}

const rolePermissionColumns = `id::text, project_id::text, role, resource, action, allowed, created_at, updated_at`

func scanRolePermission(row pgx.Row) (RolePermission, error) {
	var item RolePermission
	err := row.Scan(&item.ID, &item.ProjectID, &item.Role, &item.Resource, &item.Action,
		&item.Allowed, &item.CreatedAt, &item.UpdatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return RolePermission{}, ErrRolePermissionNotFound
	}
	return item, err
}

// ListRolePermissions returns one scope's matrix in the reference order.
func (s *Store) ListRolePermissions(ctx context.Context, q Querier, projectID *string) ([]RolePermission, error) {
	rows, err := q.Query(ctx,
		`SELECT `+rolePermissionColumns+` FROM role_permissions
		 WHERE project_id IS NOT DISTINCT FROM $1::uuid ORDER BY role, resource, action`, projectID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	items := []RolePermission{}
	for rows.Next() {
		item, err := scanRolePermission(rows)
		if err != nil {
			return nil, err
		}
		items = append(items, item)
	}
	return items, rows.Err()
}

// RolePermissionByKey finds one matrix cell.
func (s *Store) RolePermissionByKey(
	ctx context.Context, q Querier, projectID *string, role, resource, action string,
) (RolePermission, error) {
	return scanRolePermission(q.QueryRow(ctx,
		`SELECT `+rolePermissionColumns+` FROM role_permissions
		 WHERE project_id IS NOT DISTINCT FROM $1::uuid AND role = $2 AND resource = $3 AND action = $4`,
		projectID, role, resource, action))
}

// RolePermissionByID finds one matrix cell by primary key.
func (s *Store) RolePermissionByID(ctx context.Context, q Querier, id string) (RolePermission, error) {
	return scanRolePermission(q.QueryRow(ctx,
		`SELECT `+rolePermissionColumns+` FROM role_permissions WHERE id = $1::uuid`, id))
}

// UpsertRolePermission ports permissions.router.upsert_permission.
func (s *Store) UpsertRolePermission(
	ctx context.Context, q Querier, projectID *string, role, resource, action string, allowed bool,
) (RolePermission, error) {
	existing, err := s.RolePermissionByKey(ctx, q, projectID, role, resource, action)
	switch {
	case err == nil:
		return s.SetRolePermissionAllowed(ctx, q, existing.ID, allowed)
	case errors.Is(err, ErrRolePermissionNotFound):
	default:
		return RolePermission{}, err
	}
	return scanRolePermission(q.QueryRow(ctx,
		`INSERT INTO role_permissions (id, project_id, role, resource, action, allowed)
		 VALUES (gen_random_uuid(), $1::uuid, $2, $3, $4, $5)
		 RETURNING `+rolePermissionColumns,
		projectID, role, resource, action, allowed))
}

// SetRolePermissionAllowed flips one cell and stamps updated_at, matching the
// reference model's onupdate behaviour.
func (s *Store) SetRolePermissionAllowed(
	ctx context.Context, q Querier, id string, allowed bool,
) (RolePermission, error) {
	return scanRolePermission(q.QueryRow(ctx,
		`UPDATE role_permissions SET allowed = $2, updated_at = now() WHERE id = $1::uuid
		 RETURNING `+rolePermissionColumns, id, allowed))
}
