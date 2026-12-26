package store

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/base64"
	"encoding/hex"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
)

// OAuth rebind (P07) re-binds an existing local account to a new trusted
// provider identity without ever trusting an email claim or an administrator
// override alone. It reuses the oauth_login_states table with a dedicated
// provider prefix so no schema migration is required: the confirmation code is
// stored only as its SHA-256 hash, expires, and is consumed atomically once.
const (
	oauthRebindProviderPrefix = "oauth-rebind:"
	oauthRebindDefaultTTL     = 10 * time.Minute
)

var (
	// ErrOAuthRebindInvalid reports a confirmation code that is unknown,
	// already consumed or expired. Callers answer 401 so a replay cannot be
	// distinguished from an unknown code.
	ErrOAuthRebindInvalid = errors.New("oauth rebind confirmation invalid or expired")
	// ErrOAuthRebindSubjectMismatch reports that the verified identity did not
	// match the exact issuer|sub the existing account pre-approved.
	ErrOAuthRebindSubjectMismatch = errors.New("oauth rebind subject mismatch")
	// ErrOAuthRebindEmailMismatch reports that the verified identity email does
	// not match the existing account email.
	ErrOAuthRebindEmailMismatch = errors.New("oauth rebind email mismatch")
	// ErrOAuthRebindIdentityTaken reports that the new provider:subject binding
	// already belongs to a different account.
	ErrOAuthRebindIdentityTaken = errors.New("oauth rebind identity already bound to another account")
	// ErrOAuthRebindAlreadyBound reports that the existing account is already
	// bound to the requested identity.
	ErrOAuthRebindAlreadyBound = errors.New("oauth rebind identity already bound to this account")
)

// OAuthRebindApply is one verified rebind attempt: the single-use confirmation
// code hash plus the identity the OIDC callback already verified (trusted
// issuer|sub and email_verified email).
type OAuthRebindApply struct {
	CodeHash  string
	Provider  string
	Subject   string
	Email     string
	IPAddress string
	UserAgent string
}

// OAuthRebindPreview is the read-only dry-run result for one candidate rebind.
type OAuthRebindPreview struct {
	UserID            string   `json:"user_id"`
	Email             string   `json:"email"`
	Provider          string   `json:"provider"`
	Subject           string   `json:"subject"`
	CurrentExternalID string   `json:"current_external_id"`
	NewExternalID     string   `json:"new_external_id"`
	AlreadyBound      bool     `json:"already_bound"`
	Eligible          bool     `json:"eligible"`
	Reasons           []string `json:"reasons"`
	ConflictUserID    string   `json:"conflict_user_id,omitempty"`
	ConfirmationTTL   int      `json:"confirmation_ttl_seconds"`
}

// normalizeRebindEmail trims and lower-cases an email for comparison only.
func normalizeRebindEmail(value string) string {
	return strings.ToLower(strings.TrimSpace(value))
}

// validRebindSubject reports whether subject is a well-formed issuer|sub pair
// with non-empty issuer and sub segments. The API additionally requires the
// issuer segment to equal the configured trusted OIDC issuer.
func validRebindSubject(subject string) bool {
	issuer, sub, ok := strings.Cut(strings.TrimSpace(subject), "|")
	return ok && strings.TrimSpace(issuer) != "" && strings.TrimSpace(sub) != ""
}

// oauthRebindStateProvider namespaces a confirmation row by identity provider.
func oauthRebindStateProvider(provider string) string {
	return oauthRebindProviderPrefix + strings.TrimSpace(provider)
}

// OAuthRebindReasons lists the blocking reasons that prevent rebinding user to
// provider:subject. An empty slice means the rebind is eligible. It never
// inspects or trusts the new identity email: the callback verifies that.
func OAuthRebindReasons(user User, provider, subject string) []string {
	reasons := []string{}
	if strings.TrimSpace(provider) != "oidc" {
		reasons = append(reasons, "仅支持 OIDC 身份重绑")
	}
	if !validRebindSubject(subject) {
		reasons = append(reasons, "身份标识必须为 issuer|sub")
	}
	if user.UserKind == "agent" {
		reasons = append(reasons, "Agent 身份不能重绑 OAuth")
	}
	if !user.IsActive {
		reasons = append(reasons, "用户已被禁用")
	}
	return reasons
}

// PreviewOAuthRebind computes the dry-run result for rebinding userID to
// provider:subject without writing anything. It reports whether the new
// binding is already used by another account and whether it is already bound
// to this one.
func (s *Store) PreviewOAuthRebind(ctx context.Context, userID, provider, subject string) (OAuthRebindPreview, error) {
	provider = strings.TrimSpace(provider)
	subject = strings.TrimSpace(subject)
	user, err := s.UserByID(ctx, userID)
	if err != nil {
		return OAuthRebindPreview{}, err
	}
	preview := OAuthRebindPreview{
		UserID:          user.ID,
		Email:           user.Email,
		Provider:        provider,
		Subject:         subject,
		NewExternalID:   provider + ":" + subject,
		ConfirmationTTL: int(oauthRebindDefaultTTL.Seconds()),
	}
	if user.ExternalID != nil {
		preview.CurrentExternalID = *user.ExternalID
	}
	preview.Reasons = OAuthRebindReasons(user, provider, subject)
	if user.ExternalID != nil && *user.ExternalID == preview.NewExternalID {
		preview.AlreadyBound = true
		preview.Reasons = append(preview.Reasons, "该身份已绑定当前账户")
	}
	var conflictID string
	err = s.pool.QueryRow(ctx,
		`SELECT id::text FROM users WHERE external_id=$1 AND id<>$2::uuid`,
		preview.NewExternalID, user.ID).Scan(&conflictID)
	switch {
	case err == nil:
		preview.ConflictUserID = conflictID
		preview.Reasons = append(preview.Reasons, "该身份已绑定其他账户")
	case errors.Is(err, pgx.ErrNoRows):
	default:
		return OAuthRebindPreview{}, err
	}
	preview.Eligible = len(preview.Reasons) == 0
	return preview, nil
}

// CreateOAuthRebindConfirmation issues a single-use, expiring confirmation
// code for the already-authenticated existing account. Only the SHA-256 hash
// of the code is persisted (in oauth_login_states); the plaintext is returned
// once. Any earlier pending confirmation for the same account and provider is
// invalidated so only the newest code can complete a rebind.
func (s *Store) CreateOAuthRebindConfirmation(ctx context.Context, userID, provider, subject, email string, ttl time.Duration) (string, time.Time, error) {
	userID = strings.TrimSpace(userID)
	provider = strings.TrimSpace(provider)
	subject = strings.TrimSpace(subject)
	if userID == "" || provider != "oidc" || !validRebindSubject(subject) {
		return "", time.Time{}, RuleError{Status: 422, Detail: "重绑确认参数无效"}
	}
	if ttl <= 0 {
		ttl = oauthRebindDefaultTTL
	}
	codeBytes := make([]byte, 32)
	if _, err := rand.Read(codeBytes); err != nil {
		return "", time.Time{}, err
	}
	code := base64.RawURLEncoding.EncodeToString(codeBytes)
	sum := sha256.Sum256([]byte(code))
	stateHash := hex.EncodeToString(sum[:])
	expiresAt := time.Now().Add(ttl)
	providerKey := oauthRebindStateProvider(provider)

	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return "", time.Time{}, err
	}
	defer tx.Rollback(ctx)
	user, err := scanUser(tx.QueryRow(ctx, `SELECT `+userColumns+` FROM users WHERE id=$1::uuid`, userID))
	if err != nil {
		return "", time.Time{}, err
	}
	if reasons := OAuthRebindReasons(user, provider, subject); len(reasons) > 0 {
		return "", time.Time{}, RuleError{Status: 422, Detail: strings.Join(reasons, "；")}
	}
	if user.ExternalID != nil && *user.ExternalID == provider+":"+subject {
		return "", time.Time{}, ErrOAuthRebindAlreadyBound
	}
	var conflict string
	err = tx.QueryRow(ctx, `SELECT id::text FROM users WHERE external_id=$1 AND id<>$2::uuid`, provider+":"+subject, userID).Scan(&conflict)
	if err == nil {
		return "", time.Time{}, ErrOAuthRebindIdentityTaken
	}
	if !errors.Is(err, pgx.ErrNoRows) {
		return "", time.Time{}, err
	}
	// Only the newest confirmation for this account stays valid.
	if _, err := tx.Exec(ctx, `UPDATE oauth_login_states SET consumed_at=now()
		WHERE provider=$1 AND nonce=$2 AND consumed_at IS NULL`, providerKey, userID); err != nil {
		return "", time.Time{}, err
	}
	if _, err := tx.Exec(ctx, `INSERT INTO oauth_login_states
		(id, provider, state_hash, nonce, code_verifier, redirect_uri, expires_at)
		VALUES (gen_random_uuid(), $1, $2, $3, $4, $5, $6)`,
		providerKey, stateHash, userID, subject, strings.TrimSpace(email), expiresAt); err != nil {
		return "", time.Time{}, err
	}
	if _, err := tx.Exec(ctx, `INSERT INTO audit_logs
		(id, user_id, action, entity_type, entity_id, changes, actor_type, created_at)
		VALUES (gen_random_uuid(), $1::uuid, 'oauth.rebind_requested', 'user', $1::uuid, $2, 'human', now())`,
		userID, fmt.Sprintf(`{"provider":%q,"subject":%q,"expires_at":%q}`, provider, subject, expiresAt.UTC().Format(time.RFC3339))); err != nil {
		return "", time.Time{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return "", time.Time{}, err
	}
	return code, expiresAt, nil
}

// ApplyOAuthRebind consumes one confirmation code and rebinds the existing
// account to the verified identity inside a single transaction:
//
//  1. the code hash must match an unexpired, unconsumed row (atomic UPDATE);
//  2. the verified issuer|sub must equal the subject the existing account
//     pre-approved and the verified email must equal the account email;
//  3. the new provider:subject binding must not belong to another account;
//  4. external_id is replaced, auth_epoch is incremented so every previously
//     issued JWT stops working, and pending browser handoff codes are deleted;
//  5. an oauth.rebind audit row records the old and new binding.
//
// A subject/email mismatch rolls the transaction back so the code is not burnt
// by an attacker who does not hold the verified identity. When the account is
// already bound to the exact same identity the call is idempotent and does not
// bump the auth epoch.
func (s *Store) ApplyOAuthRebind(ctx context.Context, apply OAuthRebindApply) (User, error) {
	provider := strings.TrimSpace(apply.Provider)
	subject := strings.TrimSpace(apply.Subject)
	verifiedEmail := normalizeRebindEmail(apply.Email)
	codeHash := strings.TrimSpace(apply.CodeHash)
	if provider != "oidc" || !validRebindSubject(subject) || verifiedEmail == "" || codeHash == "" {
		return User{}, RuleError{Status: 422, Detail: "重绑请求参数无效"}
	}
	newBinding := provider + ":" + subject
	providerKey := oauthRebindStateProvider(provider)

	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return User{}, err
	}
	defer tx.Rollback(ctx)

	var userID, expectedSubject, expectedEmail string
	err = tx.QueryRow(ctx, `UPDATE oauth_login_states SET consumed_at=now()
		WHERE provider=$1 AND state_hash=$2 AND consumed_at IS NULL AND expires_at > now()
		RETURNING nonce, code_verifier, redirect_uri`,
		providerKey, codeHash).Scan(&userID, &expectedSubject, &expectedEmail)
	if errors.Is(err, pgx.ErrNoRows) {
		return User{}, ErrOAuthRebindInvalid
	}
	if err != nil {
		return User{}, err
	}
	if subtle.ConstantTimeCompare([]byte(strings.TrimSpace(expectedSubject)), []byte(subject)) != 1 {
		return User{}, ErrOAuthRebindSubjectMismatch
	}
	if normalizeRebindEmail(expectedEmail) != verifiedEmail {
		return User{}, ErrOAuthRebindEmailMismatch
	}
	user, err := scanUser(tx.QueryRow(ctx, `SELECT `+userColumns+` FROM users WHERE id=$1::uuid FOR UPDATE`, userID))
	if errors.Is(err, ErrNotFound) {
		return User{}, ErrOAuthRebindInvalid
	}
	if err != nil {
		return User{}, err
	}
	if user.UserKind == "agent" {
		return User{}, RuleError{Status: 403, Detail: "Agent 身份不能重绑 OAuth"}
	}
	if !user.IsActive {
		return User{}, RuleError{Status: 403, Detail: "用户已被禁用"}
	}
	if normalizeRebindEmail(user.Email) != verifiedEmail {
		return User{}, ErrOAuthRebindEmailMismatch
	}
	var conflict string
	err = tx.QueryRow(ctx, `SELECT id::text FROM users WHERE external_id=$1 AND id<>$2::uuid`, newBinding, user.ID).Scan(&conflict)
	if err == nil {
		return User{}, ErrOAuthRebindIdentityTaken
	}
	if !errors.Is(err, pgx.ErrNoRows) {
		return User{}, err
	}

	oldBinding := ""
	if user.ExternalID != nil {
		oldBinding = *user.ExternalID
	}
	if oldBinding == newBinding {
		if err := tx.Commit(ctx); err != nil {
			return User{}, err
		}
		return user, nil
	}

	var oldEpoch, newEpoch int
	oldEpoch = user.AuthEpoch
	err = tx.QueryRow(ctx, `UPDATE users SET external_id=$1, auth_epoch=auth_epoch+1, updated_at=now()
		WHERE id=$2::uuid RETURNING auth_epoch`, newBinding, user.ID).Scan(&newEpoch)
	if err != nil {
		return User{}, err
	}
	if _, err := tx.Exec(ctx, `DELETE FROM oauth_login_states
		WHERE provider='oidc-handoff' AND nonce=$1 AND consumed_at IS NULL`, user.ID); err != nil {
		return User{}, err
	}
	if _, err := tx.Exec(ctx, `INSERT INTO audit_logs
		(id, user_id, action, entity_type, entity_id, changes, ip_address, user_agent, actor_type, created_at)
		VALUES (gen_random_uuid(), $1::uuid, 'oauth.rebind', 'user', $1::uuid, $2, $3, $4, 'human', now())`,
		user.ID,
		fmt.Sprintf(`{"provider":%q,"old_external_id":%q,"new_external_id":%q,"email":%q,"previous_auth_epoch":%d,"new_auth_epoch":%d,"sessions_revoked":true}`, provider, oldBinding, newBinding, user.Email, oldEpoch, newEpoch),
		nullableString(apply.IPAddress), nullableString(apply.UserAgent)); err != nil {
		return User{}, err
	}
	updated, err := scanUser(tx.QueryRow(ctx, `SELECT `+userColumns+` FROM users WHERE id=$1::uuid`, user.ID))
	if err != nil {
		return User{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return User{}, err
	}
	return updated, nil
}
