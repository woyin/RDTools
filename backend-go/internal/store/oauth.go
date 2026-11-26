package store

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
)

// OAuthUser returns the local user for an OAuth login, creating one when the
// email is unknown.
//
// It runs in one transaction. An existing agent-kind user is refused with a 403,
// because agents cannot sign in through OAuth. A new user receives the first free
// username derived from username (suffix _1, _2, ...) and an external_id of
// provider plus random hex. Concurrent first logins may race on the unique
// constraints; the loser gets the database error.
func (s *Store) OAuthUser(ctx context.Context, email, username, provider string) (User, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return User{}, err
	}
	defer tx.Rollback(ctx)
	user, err := scanUser(tx.QueryRow(ctx, `SELECT `+userColumns+` FROM users WHERE email=$1`, email))
	if err == nil {
		if user.UserKind == "agent" {
			return User{}, RuleError{Status: 403, Detail: "Agent 身份不能通过 OAuth 登录"}
		}
		return user, tx.Commit(ctx)
	}
	if !errors.Is(err, ErrNotFound) {
		return User{}, err
	}
	rows, err := tx.Query(ctx, `SELECT username FROM users WHERE starts_with(username,$1)`, username)
	if err != nil {
		return User{}, err
	}
	taken := map[string]bool{}
	for rows.Next() {
		var value string
		if err := rows.Scan(&value); err != nil {
			rows.Close()
			return User{}, err
		}
		taken[value] = true
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return User{}, err
	}
	base := username
	for counter := 1; taken[username]; counter++ {
		username = fmt.Sprintf("%s_%d", base, counter)
	}
	suffix := make([]byte, 6)
	if _, err := rand.Read(suffix); err != nil {
		return User{}, err
	}
	user, err = scanUser(tx.QueryRow(ctx, `INSERT INTO users(id,username,email,full_name,external_id,role,is_active,must_change_password,user_kind,auth_epoch,mfa_enabled) VALUES(gen_random_uuid(),$1,$2,$1,$3,'developer',true,false,'human',0,false) RETURNING `+userColumns, username, email, provider+":"+hex.EncodeToString(suffix)))
	if err != nil {
		return User{}, err
	}
	return user, tx.Commit(ctx)
}
