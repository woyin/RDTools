package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strings"

	"github.com/jackc/pgx/v5"
)

// Administrator-managed user lifecycle. The reference is
// app/admin_users/router.py.
var (
	// ErrUserDuplicate reports a username or email that is already taken.
	ErrUserDuplicate = errors.New("username or email already exists")
	// ErrAdminSelfLockout reports a self-deactivation or self-demotion.
	ErrAdminSelfLockout = errors.New("admin cannot disable or demote itself")
	// ErrLastActiveAdmin reports an attempt to leave the system without admins.
	ErrLastActiveAdmin = errors.New("cannot remove the last active admin")
)

// userAuditInsert writes the user-lifecycle audit row the reference logs.
const userAuditInsert = `INSERT INTO audit_logs (id, user_id, action, entity_type, entity_id, changes, actor_type)
VALUES (gen_random_uuid(), $1::uuid, $2, 'user', $3, $4, 'human')`

// ListUsersQuery carries GET /admin/users/ filters.
type ListUsersQuery struct {
	IncludeInactive bool
	Search          string
	Limit           int
	Offset          int
}

// ListUsers ports admin_users.router.list_users: newest first with the id as a
// stable tiebreak.
func (s *Store) ListUsers(ctx context.Context, q Querier, query ListUsersQuery) ([]User, error) {
	sql := `SELECT ` + userColumns + ` FROM users`
	clauses := []string{}
	args := []any{}
	if !query.IncludeInactive {
		clauses = append(clauses, "is_active = true")
	}
	if search := strings.TrimSpace(query.Search); search != "" {
		args = append(args, "%"+search+"%")
		clauses = append(clauses, fmt.Sprintf("(username ILIKE $%d OR email ILIKE $%d)", len(args), len(args)))
	}
	if len(clauses) > 0 {
		sql += " WHERE " + strings.Join(clauses, " AND ")
	}
	args = append(args, query.Limit, query.Offset)
	sql += fmt.Sprintf(" ORDER BY created_at DESC, id DESC LIMIT $%d OFFSET $%d", len(args)-1, len(args))
	rows, err := q.Query(ctx, sql, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	users := []User{}
	for rows.Next() {
		user, err := scanUser(rows)
		if err != nil {
			return nil, err
		}
		users = append(users, user)
	}
	return users, rows.Err()
}

// NewUser is the payload admin_users.router.create_user accepts.
type NewUser struct {
	Username           string
	Email              string
	FullName           *string
	Role               string
	HashedPassword     string
	MustChangePassword bool
	ActorID            string
}

// CreateUser inserts one account and its audit row in a single transaction.
func (s *Store) CreateUser(ctx context.Context, in NewUser) (User, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return User{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()

	var existing int
	if err := tx.QueryRow(ctx,
		`SELECT count(*) FROM users WHERE username = $1 OR email = $2`,
		in.Username, in.Email).Scan(&existing); err != nil {
		return User{}, err
	}
	if existing > 0 {
		return User{}, ErrUserDuplicate
	}
	history := fmt.Sprintf("[%q]", in.HashedPassword)
	user, err := scanUser(tx.QueryRow(ctx,
		`INSERT INTO users (id, username, email, full_name, hashed_password, password_history,
			role, is_active, must_change_password, user_kind, auth_epoch, mfa_enabled)
		 VALUES (gen_random_uuid(), $1, $2, $3, $4, $5, $6, true, $7, 'human', 0, false)
		 RETURNING `+userColumns,
		in.Username, in.Email, in.FullName, in.HashedPassword, history, in.Role, in.MustChangePassword))
	if err != nil {
		return User{}, err
	}
	changes := fmt.Sprintf(`{"role": %q, "must_change_password": %t}`, user.Role, user.MustChangePassword)
	if _, err := tx.Exec(ctx, userAuditInsert, in.ActorID, "create_user", user.ID, changes); err != nil {
		return User{}, err
	}
	return user, tx.Commit(ctx)
}

// UserUpdate carries the fields PATCH /admin/users/{id} may change. A nil
// pointer means "not sent", matching model_dump(exclude_unset=True).
type UserUpdate struct {
	SetFullName bool
	FullName    *string
	Role        *string
	IsActive    *bool
	ActorID     string
	ActorIsUser bool
}

// UserChange is one before/after pair for the update audit payload.
type UserChange struct {
	Field         string
	Before, After any
}

// UpdateUser ports admin_users.router.update_user, including the two lockout
// guards and the before/after audit payload.
func (s *Store) UpdateUser(ctx context.Context, id string, update UserUpdate) (User, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return User{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()

	before, err := scanUser(tx.QueryRow(ctx, `SELECT `+userColumns+` FROM users WHERE id = $1::uuid`, id))
	if errors.Is(err, pgx.ErrNoRows) {
		return User{}, ErrNotFound
	}
	if err != nil {
		return User{}, err
	}
	deactivating := update.IsActive != nil && !*update.IsActive
	demoting := update.Role != nil && *update.Role != "admin"
	if update.ActorIsUser && (deactivating || demoting) {
		return User{}, ErrAdminSelfLockout
	}
	// _ensure_not_last_admin only runs for an active admin target.
	if (deactivating || demoting) && before.Role == "admin" && before.IsActive {
		var others int
		if err := tx.QueryRow(ctx,
			`SELECT count(*) FROM users WHERE role = 'admin' AND is_active = true AND id <> $1::uuid`,
			id).Scan(&others); err != nil {
			return User{}, err
		}
		if others == 0 {
			return User{}, ErrLastActiveAdmin
		}
	}

	sets := []string{}
	args := []any{id}
	if update.SetFullName {
		args = append(args, update.FullName)
		sets = append(sets, fmt.Sprintf("full_name = $%d", len(args)))
	}
	if update.Role != nil {
		args = append(args, *update.Role)
		sets = append(sets, fmt.Sprintf("role = $%d", len(args)))
	}
	if update.IsActive != nil {
		args = append(args, *update.IsActive)
		sets = append(sets, fmt.Sprintf("is_active = $%d", len(args)))
	}
	if len(sets) == 0 {
		return before, tx.Commit(ctx)
	}
	sets = append(sets, "updated_at = now()")
	after, err := scanUser(tx.QueryRow(ctx,
		`UPDATE users SET `+strings.Join(sets, ", ")+` WHERE id = $1::uuid RETURNING `+userColumns, args...))
	if err != nil {
		return User{}, err
	}

	changes := []UserChange{}
	if update.SetFullName {
		changes = append(changes, UserChange{"full_name", before.FullName, after.FullName})
	}
	if update.Role != nil {
		changes = append(changes, UserChange{"role", before.Role, after.Role})
	}
	if update.IsActive != nil {
		changes = append(changes, UserChange{"is_active", before.IsActive, after.IsActive})
	}
	encoded, err := encodeUserChanges(changes)
	if err != nil {
		return User{}, err
	}
	if _, err := tx.Exec(ctx, userAuditInsert, update.ActorID, "update_user", after.ID, encoded); err != nil {
		return User{}, err
	}
	return after, tx.Commit(ctx)
}

// encodeUserChanges renders the audit payload with json.dumps' key order and
// separators ({"field": {"old": ..., "new": ...}}).
func encodeUserChanges(changes []UserChange) (string, error) {
	parts := make([]string, 0, len(changes))
	for _, item := range changes {
		oldValue, err := json.Marshal(item.Before)
		if err != nil {
			return "", err
		}
		newValue, err := json.Marshal(item.After)
		if err != nil {
			return "", err
		}
		parts = append(parts, fmt.Sprintf(`%q: {"old": %s, "new": %s}`, item.Field, oldValue, newValue))
	}
	return "{" + strings.Join(parts, ", ") + "}", nil
}

// ResetUserPassword ports admin_users.router.reset_password: new hash, empty
// history, forced change, revoked sessions and disabled MFA.
func (s *Store) ResetUserPassword(ctx context.Context, id, hashed, actorID string) error {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback(ctx) }()

	history := fmt.Sprintf("[%q]", hashed)
	tag, err := tx.Exec(ctx,
		`UPDATE users SET hashed_password = $2, password_history = $3, must_change_password = true,
			auth_epoch = auth_epoch + 1, mfa_enabled = false, mfa_secret = NULL, updated_at = now()
		 WHERE id = $1::uuid`, id, hashed, history)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return ErrNotFound
	}
	if _, err := tx.Exec(ctx, userAuditInsert, actorID, "reset_user_password", id,
		`{"sessions_revoked": true, "mfa_disabled": true}`); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

// ChangePassword ports auth.router.change_password's write: new hash and
// history, forced flag cleared, and the epoch that invalidates old tokens.
func (s *Store) ChangePassword(ctx context.Context, userID, hashed, history string) (int, error) {
	var epoch int
	err := s.pool.QueryRow(ctx,
		`UPDATE users SET hashed_password = $2, password_history = $3, must_change_password = false,
			auth_epoch = auth_epoch + 1, updated_at = now()
		 WHERE id = $1::uuid RETURNING auth_epoch`, userID, hashed, history).Scan(&epoch)
	return epoch, err
}
