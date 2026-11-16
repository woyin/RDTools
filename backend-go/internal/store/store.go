// Package store holds the SQL the Go service reads and writes.
package store

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

var ErrNotFound = errors.New("not found")

type Store struct{ pool *pgxpool.Pool }

func Open(ctx context.Context, databaseURL string) (*Store, error) {
	pool, err := pgxpool.New(ctx, databaseURL)
	if err != nil {
		return nil, err
	}
	return &Store{pool: pool}, nil
}

func (s *Store) Close() { s.pool.Close() }

func (s *Store) Ping(ctx context.Context) error { return s.pool.Ping(ctx) }

// User mirrors the columns UserResponse needs. Datetimes stay naive, matching
// the Python model's timestamp columns.
type User struct {
	ID                 string
	Username           string
	Email              string
	FullName           *string
	IsActive           bool
	Role               string
	ExternalID         *string
	MFAEnabled         bool
	MustChangePassword bool
	CreatedAt          time.Time
	UpdatedAt          time.Time
	HashedPassword     *string
	PasswordHistory    *string
	UserKind           string
	AuthEpoch          int
}

const userColumns = `id, username, email, full_name, is_active, role, external_id,
	mfa_enabled, must_change_password, created_at, updated_at,
	hashed_password, password_history, user_kind, auth_epoch`

func scanUser(row pgx.Row) (User, error) {
	var u User
	err := row.Scan(&u.ID, &u.Username, &u.Email, &u.FullName, &u.IsActive, &u.Role,
		&u.ExternalID, &u.MFAEnabled, &u.MustChangePassword, &u.CreatedAt, &u.UpdatedAt,
		&u.HashedPassword, &u.PasswordHistory, &u.UserKind, &u.AuthEpoch)
	if errors.Is(err, pgx.ErrNoRows) {
		return User{}, ErrNotFound
	}
	return u, err
}

func (s *Store) UserByUsername(ctx context.Context, username string) (User, error) {
	row := s.pool.QueryRow(ctx, `SELECT `+userColumns+` FROM users WHERE username = $1`, username)
	return scanUser(row)
}

func (s *Store) UserByID(ctx context.Context, id string) (User, error) {
	row := s.pool.QueryRow(ctx, `SELECT `+userColumns+` FROM users WHERE id = $1`, id)
	return scanUser(row)
}
