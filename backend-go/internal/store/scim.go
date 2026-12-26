package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
)

// SCIM 2.0 schema identifiers the provisioning surface emits.
const (
	SCIMUserSchema  = "urn:ietf:params:scim:schemas:core:2.0:User"
	SCIMGroupSchema = "urn:ietf:params:scim:schemas:core:2.0:Group"
	SCIMListSchema  = "urn:ietf:params:scim:api:messages:2.0:ListResponse"
	SCIMPatchSchema = "urn:ietf:params:scim:api:messages:2.0:PatchOp"
)

// SCIMEmail is one SCIM multi-valued email entry.
type SCIMEmail struct {
	Value   string `json:"value"`
	Primary bool   `json:"primary,omitempty"`
}

// SCIMUserInput is the SCIM 2.0 compatible user provisioning payload. Active is
// a pointer so an omitted field keeps the SCIM default (active) instead of
// silently disabling the account.
type SCIMUserInput struct {
	ExternalID  string      `json:"externalId"`
	UserName    string      `json:"userName"`
	DisplayName string      `json:"displayName"`
	Emails      []SCIMEmail `json:"emails"`
	Email       string      `json:"email"`
	Active      *bool       `json:"active"`
}

// primaryEmail picks the first primary email, then the first email, then the
// legacy flat email field.
func (in SCIMUserInput) primaryEmail() string {
	for _, entry := range in.Emails {
		if entry.Primary && strings.TrimSpace(entry.Value) != "" {
			return strings.TrimSpace(entry.Value)
		}
	}
	for _, entry := range in.Emails {
		if strings.TrimSpace(entry.Value) != "" {
			return strings.TrimSpace(entry.Value)
		}
	}
	return strings.TrimSpace(in.Email)
}

// desiredActive applies the SCIM default: an omitted active means active.
func (in SCIMUserInput) desiredActive() bool { return in.Active == nil || *in.Active }

// SCIMResourceMeta is the SCIM meta block every resource carries.
type SCIMResourceMeta struct {
	ResourceType string `json:"resourceType"`
	Created      string `json:"created,omitempty"`
	LastModified string `json:"lastModified,omitempty"`
	Location     string `json:"location,omitempty"`
}

// SCIMUserResource is a SCIM 2.0 user resource representation.
type SCIMUserResource struct {
	Schemas     []string         `json:"schemas"`
	ID          string           `json:"id"`
	ExternalID  string           `json:"externalId"`
	UserName    string           `json:"userName"`
	DisplayName string           `json:"displayName"`
	Active      bool             `json:"active"`
	Emails      []SCIMEmail      `json:"emails,omitempty"`
	Meta        SCIMResourceMeta `json:"meta"`
}

// SCIMUserFilter narrows a SCIM user listing. UserName and ExternalID are exact
// matches, matching the only two filters the endpoint accepts.
type SCIMUserFilter struct {
	UserName       string
	ExternalID     string
	OrganizationID string
	StartIndex     int
	Count          int
}

const scimUserColumns = `id::text, coalesce(scim_external_id,''), username, coalesce(full_name,''), is_active, email, created_at, updated_at`

func scimUserLocation(id string) string { return "/api/v1/scim/v2/Users/" + id }

// scimUnscopedStrictFilter confines an unscoped SCIM service token (one without
// RDTOOLS_SCIM__ORGANIZATION_ID) to accounts outside every strict
// organization. Without it a global provisioning token could read, disable or
// reactivate a strict tenant's user by id, silently crossing the strict
// boundary the rest of the product enforces.
const scimUnscopedStrictFilter = "(users.organization_id IS NULL OR NOT EXISTS (SELECT 1 FROM organizations o WHERE o.id = users.organization_id AND o.isolation_mode = 'strict'))"

func scanSCIMUser(row pgx.Row) (SCIMUserResource, error) {
	var u SCIMUserResource
	var email string
	var created, updated time.Time
	err := row.Scan(&u.ID, &u.ExternalID, &u.UserName, &u.DisplayName, &u.Active, &email, &created, &updated)
	if errors.Is(err, pgx.ErrNoRows) {
		return SCIMUserResource{}, ErrNotFound
	}
	if err != nil {
		return SCIMUserResource{}, err
	}
	u.Schemas = []string{SCIMUserSchema}
	if email != "" {
		u.Emails = []SCIMEmail{{Value: email, Primary: true}}
	}
	u.Meta = SCIMResourceMeta{
		ResourceType: "User",
		Created:      created.UTC().Format(time.RFC3339),
		LastModified: updated.UTC().Format(time.RFC3339),
		Location:     scimUserLocation(u.ID),
	}
	return u, nil
}

// scimConflict turns a unique-constraint violation into a 409 rule error so an
// IdP sees a conflict instead of a server error.
func scimConflict(err error) error {
	var pgErr *pgconn.PgError
	if errors.As(err, &pgErr) && pgErr.Code == "23505" {
		return RuleError{Status: 409, Detail: "userName、email 或 externalId 与已有用户冲突"}
	}
	return err
}

// recordSCIMSync writes one scim_sync_logs row outside a failed transaction so a
// failed provisioning attempt leaves a trace instead of vanishing.
func (s *Store) recordSCIMSync(ctx context.Context, externalID, username, operation, status, detail string) {
	_, _ = s.pool.Exec(ctx,
		`INSERT INTO scim_sync_logs (id, external_id, username, operation, status, detail)
		 VALUES (gen_random_uuid(), $1, $2, $3, $4, $5)`, externalID, username, operation, status, detail)
}

// scimAudit writes the provisioning audit row inside the caller's transaction so
// the audit trail and the user change commit or roll back together.
func scimAudit(ctx context.Context, tx pgx.Tx, action, userID string, changes map[string]any) error {
	raw, err := json.Marshal(changes)
	if err != nil {
		return err
	}
	_, err = tx.Exec(ctx, `INSERT INTO audit_logs
		(id, user_id, action, entity_type, entity_id, changes, actor_type, created_at)
		VALUES (gen_random_uuid(), NULL, $1, 'user', $2, $3, 'service', now())`, action, userID, string(raw))
	return err
}

// revokeSCIMAccess bumps the user's auth_epoch so every issued JWT stops working
// and drops the user's project memberships so a deprovisioned account keeps no
// project authorization.
func (s *Store) revokeSCIMAccess(ctx context.Context, tx pgx.Tx, userID string) error {
	if _, err := tx.Exec(ctx, `UPDATE users SET auth_epoch = auth_epoch + 1 WHERE id=$1::uuid`, userID); err != nil {
		return err
	}
	_, err := tx.Exec(ctx, `DELETE FROM project_members WHERE user_id=$1::uuid`, userID)
	return err
}

// UpsertSCIMUser provisions or updates a user from an enterprise IdP via SCIM
// 2.0. The users row, the scim_sync_logs row and the audit row share one
// transaction; a failure rolls the user change back and records a "failed"
// sync log row so an operator can see the rejected attempt.
func (s *Store) UpsertSCIMUser(ctx context.Context, in SCIMUserInput, organizationID string) (SCIMUserResource, error) {
	username := strings.TrimSpace(in.UserName)
	email := in.primaryEmail()
	if username == "" || email == "" {
		return SCIMUserResource{}, RuleError{Status: 422, Detail: "userName 与 email 必填"}
	}
	active := in.desiredActive()
	externalID := strings.TrimSpace(in.ExternalID)
	org := strings.TrimSpace(organizationID)
	var orgParam *string
	if org != "" {
		orgParam = &org
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return SCIMUserResource{}, err
	}
	defer tx.Rollback(ctx)

	var id string
	err = tx.QueryRow(ctx, `
INSERT INTO users (id, username, email, full_name, scim_external_id, is_active, role, user_kind, auth_epoch, mfa_enabled, must_change_password, organization_id)
VALUES (gen_random_uuid(), $1, $2, nullif($3,''), nullif($4,''), $5, 'member', 'human', 0, false, false, $6::uuid)
ON CONFLICT (username) DO UPDATE SET
  email = EXCLUDED.email,
  full_name = coalesce(EXCLUDED.full_name, users.full_name),
  scim_external_id = coalesce(EXCLUDED.scim_external_id, users.scim_external_id),
  is_active = EXCLUDED.is_active,
  organization_id = coalesce(EXCLUDED.organization_id, users.organization_id),
  updated_at = now()
WHERE users.organization_id IS NOT DISTINCT FROM EXCLUDED.organization_id
RETURNING id::text
`, username, email, strings.TrimSpace(in.DisplayName), externalID, active, orgParam).Scan(&id)
	if errors.Is(err, pgx.ErrNoRows) {
		// A same-named account exists outside the SCIM token's organization (or
		// has no organization at all). Never rewrite or migrate it.
		_ = tx.Rollback(ctx)
		detail := "userName 已属于其他组织，禁止跨组织改写"
		s.recordSCIMSync(ctx, externalID, username, "upsert", "failed", detail)
		return SCIMUserResource{}, RuleError{Status: 409, Detail: detail}
	}
	if err != nil {
		_ = tx.Rollback(ctx)
		s.recordSCIMSync(ctx, externalID, username, "upsert", "failed", err.Error())
		return SCIMUserResource{}, scimConflict(err)
	}
	if !active {
		if err := s.revokeSCIMAccess(ctx, tx, id); err != nil {
			_ = tx.Rollback(ctx)
			s.recordSCIMSync(ctx, externalID, username, "upsert", "failed", err.Error())
			return SCIMUserResource{}, err
		}
	}
	resource, err := scanSCIMUser(tx.QueryRow(ctx, `SELECT `+scimUserColumns+` FROM users WHERE id=$1::uuid`, id))
	if err != nil {
		_ = tx.Rollback(ctx)
		s.recordSCIMSync(ctx, externalID, username, "upsert", "failed", err.Error())
		return SCIMUserResource{}, err
	}
	if _, err := tx.Exec(ctx, `INSERT INTO scim_sync_logs (id, external_id, username, operation, status, detail)
		VALUES (gen_random_uuid(), $1, $2, 'upsert', 'succeeded', 'SCIM user synchronized')`, externalID, username); err != nil {
		_ = tx.Rollback(ctx)
		s.recordSCIMSync(ctx, externalID, username, "upsert", "failed", err.Error())
		return SCIMUserResource{}, err
	}
	if err := scimAudit(ctx, tx, "scim.user.provision", id, map[string]any{
		"username": username, "email": email, "active": active, "organization_id": org, "external_id": externalID,
	}); err != nil {
		_ = tx.Rollback(ctx)
		s.recordSCIMSync(ctx, externalID, username, "upsert", "failed", err.Error())
		return SCIMUserResource{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		s.recordSCIMSync(ctx, externalID, username, "upsert", "failed", err.Error())
		return SCIMUserResource{}, err
	}
	return resource, nil
}

// DisableSCIMUser deprovisions a user: is_active=false, auth_epoch bumped so
// every existing JWT is refused immediately, project memberships removed, and a
// sync log plus audit row written in the same transaction.
func (s *Store) DisableSCIMUser(ctx context.Context, userID, organizationID string) (SCIMUserResource, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return SCIMUserResource{}, err
	}
	defer tx.Rollback(ctx)

	statement := `UPDATE users SET is_active=false, auth_epoch=auth_epoch+1, updated_at=now() WHERE id=$1::uuid`
	args := []any{userID}
	if org := strings.TrimSpace(organizationID); org != "" {
		statement += ` AND organization_id=$2::uuid`
		args = append(args, org)
	} else {
		statement += ` AND ` + scimUnscopedStrictFilter
	}
	var username, externalID string
	err = tx.QueryRow(ctx, statement+` RETURNING username, coalesce(scim_external_id,'')`, args...).Scan(&username, &externalID)
	if errors.Is(err, pgx.ErrNoRows) {
		return SCIMUserResource{}, ErrNotFound
	}
	if err != nil {
		_ = tx.Rollback(ctx)
		s.recordSCIMSync(ctx, "", "", "disable", "failed", err.Error())
		return SCIMUserResource{}, err
	}
	if _, err := tx.Exec(ctx, `DELETE FROM project_members WHERE user_id=$1::uuid`, userID); err != nil {
		_ = tx.Rollback(ctx)
		s.recordSCIMSync(ctx, externalID, username, "disable", "failed", err.Error())
		return SCIMUserResource{}, err
	}
	resource, err := scanSCIMUser(tx.QueryRow(ctx, `SELECT `+scimUserColumns+` FROM users WHERE id=$1::uuid`, userID))
	if err != nil {
		_ = tx.Rollback(ctx)
		s.recordSCIMSync(ctx, externalID, username, "disable", "failed", err.Error())
		return SCIMUserResource{}, err
	}
	if _, err := tx.Exec(ctx, `INSERT INTO scim_sync_logs (id, external_id, username, operation, status, detail)
		VALUES (gen_random_uuid(), $1, $2, 'disable', 'succeeded', 'SCIM user deprovisioned')`, externalID, username); err != nil {
		_ = tx.Rollback(ctx)
		s.recordSCIMSync(ctx, externalID, username, "disable", "failed", err.Error())
		return SCIMUserResource{}, err
	}
	if err := scimAudit(ctx, tx, "scim.user.disable", userID, map[string]any{
		"username": username, "active": false, "sessions_revoked": true, "memberships_removed": true,
	}); err != nil {
		_ = tx.Rollback(ctx)
		s.recordSCIMSync(ctx, externalID, username, "disable", "failed", err.Error())
		return SCIMUserResource{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		s.recordSCIMSync(ctx, externalID, username, "disable", "failed", err.Error())
		return SCIMUserResource{}, err
	}
	return resource, nil
}

// SetSCIMUserActive applies a SCIM PATCH active change. Deactivation delegates
// to DisableSCIMUser so the revocation path is identical; reactivation flips
// is_active back on and audits the change.
func (s *Store) SetSCIMUserActive(ctx context.Context, userID string, active bool, organizationID string) (SCIMUserResource, error) {
	if !active {
		return s.DisableSCIMUser(ctx, userID, organizationID)
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return SCIMUserResource{}, err
	}
	defer tx.Rollback(ctx)
	statement := `UPDATE users SET is_active=true, updated_at=now() WHERE id=$1::uuid`
	args := []any{userID}
	if org := strings.TrimSpace(organizationID); org != "" {
		statement += ` AND organization_id=$2::uuid`
		args = append(args, org)
	} else {
		statement += ` AND ` + scimUnscopedStrictFilter
	}
	var username, externalID string
	err = tx.QueryRow(ctx, statement+` RETURNING username, coalesce(scim_external_id,'')`, args...).Scan(&username, &externalID)
	if errors.Is(err, pgx.ErrNoRows) {
		return SCIMUserResource{}, ErrNotFound
	}
	if err != nil {
		_ = tx.Rollback(ctx)
		s.recordSCIMSync(ctx, "", "", "enable", "failed", err.Error())
		return SCIMUserResource{}, err
	}
	resource, err := scanSCIMUser(tx.QueryRow(ctx, `SELECT `+scimUserColumns+` FROM users WHERE id=$1::uuid`, userID))
	if err != nil {
		_ = tx.Rollback(ctx)
		s.recordSCIMSync(ctx, externalID, username, "enable", "failed", err.Error())
		return SCIMUserResource{}, err
	}
	if _, err := tx.Exec(ctx, `INSERT INTO scim_sync_logs (id, external_id, username, operation, status, detail)
		VALUES (gen_random_uuid(), $1, $2, 'enable', 'succeeded', 'SCIM user reactivated')`, externalID, username); err != nil {
		_ = tx.Rollback(ctx)
		s.recordSCIMSync(ctx, externalID, username, "enable", "failed", err.Error())
		return SCIMUserResource{}, err
	}
	if err := scimAudit(ctx, tx, "scim.user.enable", userID, map[string]any{"username": username, "active": true}); err != nil {
		_ = tx.Rollback(ctx)
		s.recordSCIMSync(ctx, externalID, username, "enable", "failed", err.Error())
		return SCIMUserResource{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		s.recordSCIMSync(ctx, externalID, username, "enable", "failed", err.Error())
		return SCIMUserResource{}, err
	}
	return resource, nil
}

// GetSCIMUser loads one SCIM user. When organizationID is set the lookup is
// confined to that organization, so a provisioning token cannot read another
// tenant's account.
func (s *Store) GetSCIMUser(ctx context.Context, userID, organizationID string) (SCIMUserResource, error) {
	statement := `SELECT ` + scimUserColumns + ` FROM users WHERE id=$1::uuid`
	args := []any{userID}
	if org := strings.TrimSpace(organizationID); org != "" {
		statement += ` AND organization_id=$2::uuid`
		args = append(args, org)
	} else {
		statement += ` AND ` + scimUnscopedStrictFilter
	}
	return scanSCIMUser(s.pool.QueryRow(ctx, statement, args...))
}

// ListSCIMUsers returns one page of SCIM users plus the total match count. The
// list is confined to organizationID when the SCIM service token is scoped.
func (s *Store) ListSCIMUsers(ctx context.Context, filter SCIMUserFilter) ([]SCIMUserResource, int, error) {
	conditions := []string{"true"}
	args := []any{}
	if value := strings.TrimSpace(filter.UserName); value != "" {
		args = append(args, value)
		conditions = append(conditions, fmt.Sprintf("username = $%d", len(args)))
	}
	if value := strings.TrimSpace(filter.ExternalID); value != "" {
		args = append(args, value)
		conditions = append(conditions, fmt.Sprintf("scim_external_id = $%d", len(args)))
	}
	if org := strings.TrimSpace(filter.OrganizationID); org != "" {
		args = append(args, org)
		conditions = append(conditions, fmt.Sprintf("organization_id = $%d::uuid", len(args)))
	} else {
		conditions = append(conditions, scimUnscopedStrictFilter)
	}
	where := strings.Join(conditions, " AND ")
	var total int
	if err := s.pool.QueryRow(ctx, `SELECT count(*) FROM users WHERE `+where, args...).Scan(&total); err != nil {
		return nil, 0, err
	}
	start := filter.StartIndex
	if start < 1 {
		start = 1
	}
	count := filter.Count
	if count <= 0 {
		count = 100
	}
	if count > 200 {
		count = 200
	}
	args = append(args, count, start-1)
	rows, err := s.pool.Query(ctx,
		`SELECT `+scimUserColumns+` FROM users WHERE `+where+
			fmt.Sprintf(" ORDER BY created_at DESC, id LIMIT $%d OFFSET $%d", len(args)-1, len(args)), args...)
	if err != nil {
		return nil, 0, err
	}
	defer rows.Close()
	out := []SCIMUserResource{}
	for rows.Next() {
		resource, err := scanSCIMUser(rows)
		if err != nil {
			return nil, 0, err
		}
		out = append(out, resource)
	}
	if err := rows.Err(); err != nil {
		return nil, 0, err
	}
	return out, total, nil
}
