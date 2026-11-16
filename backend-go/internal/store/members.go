package store

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
)

// Project membership and candidate users. The reference is
// app/teams/router.py.
var (
	// ErrMemberExists reports a user who already joined the project.
	ErrMemberExists = errors.New("user is already a project member")
	// ErrMemberNotFound reports a membership row that does not exist.
	ErrMemberNotFound = errors.New("project member not found")
)

// ProjectMember mirrors one project_members row plus the joined user fields.
type ProjectMember struct {
	ID        string
	ProjectID string
	UserID    string
	Role      string
	CreatedAt time.Time
	Username  *string
	FullName  *string
	Email     *string
	UserKind  string
}

const projectMemberColumns = `pm.id::text, pm.project_id::text, pm.user_id::text, pm.role, pm.created_at,
	u.username, u.full_name, u.email, COALESCE(u.user_kind, 'human')`

func scanProjectMember(row pgx.Row) (ProjectMember, error) {
	var member ProjectMember
	err := row.Scan(&member.ID, &member.ProjectID, &member.UserID, &member.Role, &member.CreatedAt,
		&member.Username, &member.FullName, &member.Email, &member.UserKind)
	if errors.Is(err, pgx.ErrNoRows) {
		return ProjectMember{}, ErrMemberNotFound
	}
	return member, err
}

// ProjectMembers lists a project's membership rows. The reference has no
// ORDER BY, so neither does this query.
func (s *Store) ProjectMembers(ctx context.Context, q Querier, projectID string) ([]ProjectMember, error) {
	rows, err := q.Query(ctx,
		`SELECT `+projectMemberColumns+` FROM project_members pm
		 LEFT JOIN users u ON u.id = pm.user_id
		 WHERE pm.project_id = $1::uuid`, projectID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	members := []ProjectMember{}
	for rows.Next() {
		member, err := scanProjectMember(rows)
		if err != nil {
			return nil, err
		}
		members = append(members, member)
	}
	return members, rows.Err()
}

// AddProjectMember inserts one membership row; a duplicate is a 409.
func (s *Store) AddProjectMember(ctx context.Context, projectID, userID, role string) (ProjectMember, error) {
	var existing int
	if err := s.pool.QueryRow(ctx,
		`SELECT count(*) FROM project_members WHERE project_id = $1::uuid AND user_id = $2::uuid`,
		projectID, userID).Scan(&existing); err != nil {
		return ProjectMember{}, err
	}
	if existing > 0 {
		return ProjectMember{}, ErrMemberExists
	}
	member, err := scanProjectMember(s.pool.QueryRow(ctx,
		`WITH inserted AS (
			 INSERT INTO project_members (id, project_id, user_id, role)
			 VALUES (gen_random_uuid(), $1::uuid, $2::uuid, $3)
			 RETURNING id, project_id, user_id, role, created_at)
		 SELECT `+projectMemberColumns+` FROM inserted pm
		 LEFT JOIN users u ON u.id = pm.user_id`, projectID, userID, role))
	return member, err
}

// UpdateProjectMemberRole changes one membership role.
func (s *Store) UpdateProjectMemberRole(ctx context.Context, projectID, userID, role string) (ProjectMember, error) {
	member, err := scanProjectMember(s.pool.QueryRow(ctx,
		`WITH updated AS (
			 UPDATE project_members SET role = $3
			 WHERE project_id = $1::uuid AND user_id = $2::uuid
			 RETURNING id, project_id, user_id, role, created_at)
		 SELECT `+projectMemberColumns+` FROM updated pm
		 LEFT JOIN users u ON u.id = pm.user_id`, projectID, userID, role))
	return member, err
}

// RemoveProjectMember deletes one membership row.
func (s *Store) RemoveProjectMember(ctx context.Context, projectID, userID string) error {
	tag, err := s.pool.Exec(ctx,
		`DELETE FROM project_members WHERE project_id = $1::uuid AND user_id = $2::uuid`, projectID, userID)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return ErrMemberNotFound
	}
	return nil
}

// ProjectUser is one row of GET /teams/users.
type ProjectUser struct {
	ID       string
	Username string
	Email    string
	FullName *string
	Role     string
	UserKind string
}

const projectUserColumns = `users.id::text, users.username, users.email, users.full_name,
	users.role, users.user_kind`

func scanProjectUser(row pgx.Row) (ProjectUser, error) {
	var user ProjectUser
	err := row.Scan(&user.ID, &user.Username, &user.Email, &user.FullName, &user.Role, &user.UserKind)
	return user, err
}

// ProjectUsers ports teams.router.list_users: active members plus the project
// owner even when the owner has no membership row.
func (s *Store) ProjectUsers(ctx context.Context, q Querier, projectID string) ([]ProjectUser, error) {
	rows, err := q.Query(ctx,
		`SELECT `+projectUserColumns+` FROM users
		 JOIN project_members pm ON pm.user_id = users.id
		 WHERE pm.project_id = $1::uuid AND users.is_active = true`, projectID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	users := []ProjectUser{}
	seen := map[string]struct{}{}
	for rows.Next() {
		user, err := scanProjectUser(rows)
		if err != nil {
			return nil, err
		}
		users = append(users, user)
		seen[user.ID] = struct{}{}
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}

	var ownerID string
	err = q.QueryRow(ctx, `SELECT owner_id::text FROM projects WHERE id = $1::uuid`, projectID).Scan(&ownerID)
	if errors.Is(err, pgx.ErrNoRows) {
		return users, nil
	}
	if err != nil {
		return nil, err
	}
	if _, ok := seen[ownerID]; ok {
		return users, nil
	}
	owner, err := scanProjectUser(q.QueryRow(ctx,
		`SELECT `+projectUserColumns+` FROM users WHERE id = $1::uuid AND is_active = true`, ownerID))
	if errors.Is(err, pgx.ErrNoRows) {
		return users, nil
	}
	if err != nil {
		return nil, err
	}
	return append(users, owner), nil
}

// AvailableUserQuery carries GET /teams/users/available filters.
type AvailableUserQuery struct {
	ProjectID string
	Search    string
	Limit     int
	Offset    int
}

// AvailableUsers ports teams.router.list_available_users: active users who are
// neither members nor the owner, ordered by username so paging is stable.
func (s *Store) AvailableUsers(ctx context.Context, q Querier, query AvailableUserQuery) ([]ProjectUser, error) {
	var ownerID *string
	err := q.QueryRow(ctx, `SELECT owner_id::text FROM projects WHERE id = $1::uuid`, query.ProjectID).Scan(&ownerID)
	if err != nil && !errors.Is(err, pgx.ErrNoRows) {
		return nil, err
	}

	sql := `SELECT ` + projectUserColumns + ` FROM users
		WHERE users.is_active = true
		  AND users.id NOT IN (SELECT user_id FROM project_members WHERE project_id = $1::uuid)`
	args := []any{query.ProjectID}
	if ownerID != nil {
		args = append(args, *ownerID)
		sql += fmt.Sprintf(" AND users.id <> $%d::uuid", len(args))
	}
	if search := strings.TrimSpace(query.Search); search != "" {
		args = append(args, "%"+search+"%")
		sql += fmt.Sprintf(" AND (users.username ILIKE $%d OR users.email ILIKE $%d OR users.full_name ILIKE $%d)",
			len(args), len(args), len(args))
	}
	args = append(args, query.Limit, query.Offset)
	sql += fmt.Sprintf(" ORDER BY users.username ASC LIMIT $%d OFFSET $%d", len(args)-1, len(args))

	rows, err := q.Query(ctx, sql, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	users := []ProjectUser{}
	for rows.Next() {
		user, err := scanProjectUser(rows)
		if err != nil {
			return nil, err
		}
		users = append(users, user)
	}
	return users, rows.Err()
}
