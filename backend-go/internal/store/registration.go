package store

import (
	"context"
	"encoding/json"
)

func (s *Store) RegisterUser(ctx context.Context, username, email, hash string, fullName *string) (User, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return User{}, err
	}
	defer tx.Rollback(ctx)
	var exists bool
	if err := tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM users WHERE username=$1 OR email=$2)`, username, email).Scan(&exists); err != nil {
		return User{}, err
	}
	if exists {
		return User{}, ErrUserDuplicate
	}
	history, err := json.Marshal([]string{hash})
	if err != nil {
		return User{}, err
	}
	user, err := scanUser(tx.QueryRow(ctx, `INSERT INTO users(id,username,email,hashed_password,password_history,full_name,role,is_active,must_change_password,user_kind,auth_epoch,mfa_enabled) VALUES(gen_random_uuid(),$1,$2,$3,$4,$5,'developer',true,false,'human',0,false) RETURNING `+userColumns, username, email, hash, string(history), fullName))
	if err != nil {
		return User{}, err
	}
	return user, tx.Commit(ctx)
}

func (s *Store) UserIdentityExists(ctx context.Context, username, email string) (bool, error) {
	var exists bool
	err := s.pool.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM users WHERE username=$1 OR email=$2)`, username, email).Scan(&exists)
	return exists, err
}
