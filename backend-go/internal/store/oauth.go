package store

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
)

// OAuthIdentity is one verified external login identity. Subject is the stable
// provider subject (for OIDC the trusted issuer joined with the sub claim), so
// the same external account always maps to the same local row and a different
// provider/subject can never claim an existing email.
type OAuthIdentity struct {
	Provider       string
	Subject        string
	Email          string
	Username       string
	OrganizationID string
}

// OAuthUser returns the local user bound to an external OAuth identity,
// creating one only when both the binding and the email are new.
//
// It runs in one transaction. An existing account is reused only when its
// external_id equals provider:subject; an email that already belongs to another
// account is refused with 409 instead of being silently linked or migrated, and
// an agent-kind user is refused with 403. A new user receives the first free
// username derived from username (suffix _1, _2, ...), the binding as
// external_id and, when configured, the organization it is provisioned into.
func (s *Store) OAuthUser(ctx context.Context, ident OAuthIdentity) (User, error) {
	provider := strings.TrimSpace(ident.Provider)
	subject := strings.TrimSpace(ident.Subject)
	email := strings.TrimSpace(ident.Email)
	if provider == "" || subject == "" || email == "" {
		return User{}, RuleError{Status: 422, Detail: "外部身份缺少 provider、subject 或邮箱"}
	}
	binding := provider + ":" + subject
	username := strings.TrimSpace(ident.Username)
	if username == "" {
		username = strings.Split(email, "@")[0]
	}
	org := strings.TrimSpace(ident.OrganizationID)
	var orgParam *string
	if org != "" {
		orgParam = &org
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return User{}, err
	}
	defer tx.Rollback(ctx)
	user, err := scanUser(tx.QueryRow(ctx, `SELECT `+userColumns+` FROM users WHERE external_id=$1`, binding))
	if err == nil {
		if user.UserKind == "agent" {
			return User{}, RuleError{Status: 403, Detail: "Agent 身份不能通过 OAuth 登录"}
		}
		return user, tx.Commit(ctx)
	}
	if !errors.Is(err, ErrNotFound) {
		return User{}, err
	}
	if _, err := scanUser(tx.QueryRow(ctx, `SELECT `+userColumns+` FROM users WHERE email=$1`, email)); err == nil {
		return User{}, RuleError{Status: 409, Detail: "该邮箱已属于其他账户，禁止自动绑定或迁移"}
	} else if !errors.Is(err, ErrNotFound) {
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
	user, err = scanUser(tx.QueryRow(ctx, `INSERT INTO users(id,username,email,full_name,external_id,role,is_active,must_change_password,user_kind,auth_epoch,mfa_enabled,organization_id) VALUES(gen_random_uuid(),$1,$2,$1,$3,'developer',true,false,'human',0,false,$4::uuid) RETURNING `+userColumns, username, email, binding, orgParam))
	if err != nil {
		return User{}, err
	}
	// The external identity is bound to a fresh local account; record the binding
	// so an auditor can tell an OAuth-provisioned account from a local one.
	if _, err := tx.Exec(ctx, `INSERT INTO audit_logs (id,user_id,action,entity_type,entity_id,changes,actor_type,created_at) VALUES (gen_random_uuid(),$1::uuid,'oauth.bind','user',$1,$2,'human',now())`, user.ID, fmt.Sprintf(`{"provider":%q,"email":%q,"organization_id":%q}`, provider, email, org)); err != nil {
		return User{}, err
	}
	return user, tx.Commit(ctx)
}

// ErrOIDCStateInvalid reports a login state that is unknown, already consumed
// or expired. Callers answer 401 so a replay cannot be distinguished from an
// unknown state.
var ErrOIDCStateInvalid = errors.New("oidc login state invalid or expired")

// OIDCLoginState is one pending one-time OIDC authorization request: the nonce
// the id_token must echo and the PKCE verifier the token exchange must present.
type OIDCLoginState struct {
	ID           string
	Provider     string
	Nonce        string
	CodeVerifier string
	RedirectURI  string
	ExpiresAt    time.Time
}

// CreateOIDCLoginState stores the SHA-256 hash of a state value together with
// its nonce, PKCE verifier and redirect URI. Only the hash is persisted, so a
// database read cannot replay a login. A non-positive ttl falls back to ten
// minutes.
func (s *Store) CreateOIDCLoginState(ctx context.Context, provider, stateHash, nonce, codeVerifier, redirectURI string, ttl time.Duration) error {
	if ttl <= 0 {
		ttl = 10 * time.Minute
	}
	_, err := s.pool.Exec(ctx, `INSERT INTO oauth_login_states
		(id, provider, state_hash, nonce, code_verifier, redirect_uri, expires_at)
		VALUES (gen_random_uuid(), $1, $2, $3, $4, $5, $6)`,
		provider, stateHash, nonce, codeVerifier, redirectURI, time.Now().Add(ttl))
	return err
}

// OIDCHandoffProvider marks a one-time browser handoff code stored in the same
// oauth_login_states table as login states, so no extra schema is required. The
// user id is kept in the nonce column and only the SHA-256 hash of the code is
// persisted.
const OIDCHandoffProvider = "oidc-handoff"

// CreateOIDCHandoff stores the hash of a one-time browser handoff code bound to
// one user id. A non-positive ttl falls back to one minute.
func (s *Store) CreateOIDCHandoff(ctx context.Context, codeHash, userID string, ttl time.Duration) error {
	if ttl <= 0 {
		ttl = time.Minute
	}
	return s.CreateOIDCLoginState(ctx, OIDCHandoffProvider, codeHash, userID, "", "", ttl)
}

// ConsumeOIDCHandoff atomically consumes a handoff code and returns the user id
// it was issued for. Unknown, expired or already used codes yield
// ErrOIDCStateInvalid so a replay cannot be distinguished from an unknown code.
func (s *Store) ConsumeOIDCHandoff(ctx context.Context, codeHash string) (string, error) {
	state, err := s.ConsumeOIDCLoginState(ctx, OIDCHandoffProvider, codeHash)
	if err != nil {
		return "", err
	}
	return state.Nonce, nil
}

// ConsumeOIDCLoginState atomically marks a pending state consumed and returns
// its nonce and PKCE verifier. A second call with the same state, an unknown
// state or an expired row yields ErrOIDCStateInvalid.
func (s *Store) ConsumeOIDCLoginState(ctx context.Context, provider, stateHash string) (OIDCLoginState, error) {
	var state OIDCLoginState
	err := s.pool.QueryRow(ctx, `UPDATE oauth_login_states SET consumed_at = now()
		WHERE provider=$1 AND state_hash=$2 AND consumed_at IS NULL AND expires_at > now()
		RETURNING id::text, provider, nonce, code_verifier, redirect_uri, expires_at`,
		provider, stateHash).Scan(&state.ID, &state.Provider, &state.Nonce, &state.CodeVerifier, &state.RedirectURI, &state.ExpiresAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return OIDCLoginState{}, ErrOIDCStateInvalid
	}
	return state, err
}
