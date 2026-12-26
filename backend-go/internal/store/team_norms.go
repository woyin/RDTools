package store

import (
	"context"
	"encoding/json"
	"errors"
	"strings"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// teamNormPlaceholder is the response body when a team has no stored norm for
// the requested scope. It keeps the same keys as a stored row with null id and
// inherited_from "project_dod" so clients can render inherited defaults.
func teamNormPlaceholder(teamID string, projectID *string) map[string]any {
	var project any
	if projectID != nil {
		project = *projectID
	}
	return map[string]any{
		"id": nil, "team_id": teamID, "project_id": project,
		"norms": map[string]any{}, "version": 0, "updated_by": nil,
		"updated_at": nil, "inherited_from": "project_dod",
	}
}

func teamNormResponse(id, teamID string, projectID *string, normsText string, version int, updatedBy *string, updatedAt string) map[string]any {
	norms := map[string]any{}
	if strings.TrimSpace(normsText) != "" && normsText != "null" {
		_ = json.Unmarshal([]byte(normsText), &norms)
	}
	var project any
	if projectID != nil {
		project = *projectID
	}
	var updatedByValue any
	if updatedBy != nil {
		updatedByValue = *updatedBy
	}
	return map[string]any{
		"id": id, "team_id": teamID, "project_id": project, "norms": norms,
		"version": version, "updated_by": updatedByValue, "updated_at": updatedAt,
		"inherited_from": nil,
	}
}

func teamName(ctx context.Context, q Querier, teamID string) (string, error) {
	var name string
	err := q.QueryRow(ctx, `SELECT name FROM teams WHERE id=$1::uuid`, teamID).Scan(&name)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", RuleError{Status: 404, Detail: "团队不存在"}
	}
	return name, err
}

// teamInOrganization reports whether teamID belongs to orgID through its
// portfolio binding or through a project link inside that organization. An
// empty organization means row-level isolation is inactive and matches.
func teamInOrganization(ctx context.Context, q Querier, teamID, orgID string) (bool, error) {
	if orgID == "" {
		return true, nil
	}
	var matched bool
	err := q.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM teams t JOIN organization_portfolios op ON op.portfolio_id = t.portfolio_id WHERE t.id=$1::uuid AND op.organization_id=$2::uuid) OR EXISTS(SELECT 1 FROM project_teams pt JOIN projects pr ON pr.id = pt.project_id WHERE pt.team_id=$1::uuid AND pr.organization_id=$2::uuid)`, teamID, orgID).Scan(&matched)
	return matched, err
}

// projectOrganization returns whether projectID exists and the organization it
// is assigned to (empty when the column is NULL).
func projectOrganization(ctx context.Context, q Querier, projectID string) (bool, string, error) {
	var org *string
	err := q.QueryRow(ctx, `SELECT organization_id::text FROM projects WHERE id=$1::uuid`, projectID).Scan(&org)
	if errors.Is(err, pgx.ErrNoRows) {
		return false, "", nil
	}
	if err != nil {
		return false, "", err
	}
	if org == nil {
		return true, "", nil
	}
	return true, *org, nil
}

// projectTeamLinked reports whether project_teams associates the team and project.
func projectTeamLinked(ctx context.Context, q Querier, teamID, projectID string) (bool, error) {
	var linked bool
	err := q.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM project_teams WHERE team_id=$1::uuid AND project_id=$2::uuid)`, teamID, projectID).Scan(&linked)
	return linked, err
}

// requireTeamNormWriter allows a platform administrator or a team owner/admin.
func requireTeamNormWriter(ctx context.Context, q Querier, p authz.Principal, teamID string) error {
	if p.IsAdmin {
		return nil
	}
	denied := RuleError{Status: 403, Detail: "只有团队所有者或管理员可以修改团队规范"}
	var role *string
	err := q.QueryRow(ctx, `SELECT role FROM team_members WHERE team_id=$1::uuid AND user_id=$2::uuid`, teamID, p.UserID).Scan(&role)
	if errors.Is(err, pgx.ErrNoRows) {
		return denied
	}
	if err != nil {
		return err
	}
	if role == nil || (*role != "owner" && *role != "admin") {
		return denied
	}
	return nil
}

// ensureTeamInOrg fails closed with 404 when a strict-organization caller
// targets a team that is not bound to that organization.
func ensureTeamInOrg(ctx context.Context, q Querier, org, teamID string) error {
	matched, err := teamInOrganization(ctx, q, teamID, org)
	if err != nil {
		return err
	}
	if !matched {
		return RuleError{Status: 404, Detail: "团队不存在"}
	}
	return nil
}

// validateTeamProjectScope checks that a project-scoped norm only targets an
// existing project inside the caller's strict organization that is linked to
// the team.
func validateTeamProjectScope(ctx context.Context, q Querier, org, teamID, projectID string) error {
	exists, projectOrg, err := projectOrganization(ctx, q, projectID)
	if err != nil {
		return err
	}
	if !exists || (org != "" && projectOrg != org) {
		return RuleError{Status: 404, Detail: "项目不存在"}
	}
	linked, err := projectTeamLinked(ctx, q, teamID, projectID)
	if err != nil {
		return err
	}
	if !linked {
		return RuleError{Status: 422, Detail: "项目未关联该团队"}
	}
	return nil
}

const teamNormTimeSQL = `to_char(updated_at,'YYYY-MM-DD"T"HH24:MI:SS')`

// GetTeamNorms returns the team's norm for the exact scope (project scoped when
// projectID is set, team-wide otherwise). When no row exists it returns the
// inherited placeholder with norms {} and inherited_from "project_dod". It is
// read-only and requires the team to exist.
func (s *Store) GetTeamNorms(ctx context.Context, p authz.Principal, teamID string, projectID *string) (map[string]any, error) {
	if _, err := teamName(ctx, s, teamID); err != nil {
		return nil, err
	}
	org, err := s.OrgScope(ctx, p)
	if err != nil {
		return nil, err
	}
	if err := ensureTeamInOrg(ctx, s, org, teamID); err != nil {
		return nil, err
	}
	if projectID != nil {
		if err := validateTeamProjectScope(ctx, s, org, teamID, *projectID); err != nil {
			return nil, err
		}
	}
	var id, normsText, updatedAt string
	var rowProject, updatedBy *string
	var version int
	err = s.pool.QueryRow(ctx, `SELECT id::text, project_id::text, norms::text, version, updated_by::text, `+teamNormTimeSQL+` FROM team_norms WHERE team_id=$1::uuid AND project_id IS NOT DISTINCT FROM $2::uuid`,
		teamID, nullableUUIDPtr(projectID)).Scan(&id, &rowProject, &normsText, &version, &updatedBy, &updatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return teamNormPlaceholder(teamID, projectID), nil
	}
	if err != nil {
		return nil, err
	}
	return teamNormResponse(id, teamID, rowProject, normsText, version, updatedBy, updatedAt), nil
}

// PutTeamNorms creates or updates a team norm in one transaction. A caller
// must be a platform administrator or a team owner/admin. A version mismatch
// returns a 409 rule error, a missing team 404, and a denied caller 403. The
// write records an activity_logs entry in the same transaction.
func (s *Store) PutTeamNorms(ctx context.Context, p authz.Principal, teamID string, projectID *string, norms map[string]any, version *int) (map[string]any, error) {
	org, err := s.OrgScope(ctx, p)
	if err != nil {
		return nil, err
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	name, err := teamName(ctx, tx, teamID)
	if err != nil {
		return nil, err
	}
	if err := ensureTeamInOrg(ctx, tx, org, teamID); err != nil {
		return nil, err
	}
	if projectID != nil {
		if err := validateTeamProjectScope(ctx, tx, org, teamID, *projectID); err != nil {
			return nil, err
		}
	}
	if err := requireTeamNormWriter(ctx, tx, p, teamID); err != nil {
		return nil, err
	}
	encoded, err := json.Marshal(norms)
	if err != nil {
		return nil, err
	}
	var id string
	var currentVersion int
	err = tx.QueryRow(ctx, `SELECT id::text, version FROM team_norms WHERE team_id=$1::uuid AND project_id IS NOT DISTINCT FROM $2::uuid FOR UPDATE`, teamID, nullableUUIDPtr(projectID)).Scan(&id, &currentVersion)
	var newVersion int
	switch {
	case errors.Is(err, pgx.ErrNoRows):
		if version != nil && *version != 0 {
			return nil, RuleError{Status: 409, Detail: "团队规范版本冲突"}
		}
		if err = tx.QueryRow(ctx, `INSERT INTO team_norms (id, team_id, project_id, norms, version, updated_by, created_at, updated_at) VALUES (gen_random_uuid(), $1::uuid, $2::uuid, $3::jsonb, 1, $4::uuid, now(), now()) RETURNING id::text, version`,
			teamID, nullableUUIDPtr(projectID), string(encoded), nullableUUIDText(p.UserID)).Scan(&id, &newVersion); err != nil {
			return nil, err
		}
	case err != nil:
		return nil, err
	default:
		if version != nil && *version != currentVersion {
			return nil, RuleError{Status: 409, Detail: "团队规范版本冲突"}
		}
		if err = tx.QueryRow(ctx, `UPDATE team_norms SET norms=$2::jsonb, version=version+1, updated_by=$3::uuid, updated_at=now() WHERE id=$1::uuid RETURNING version`,
			id, string(encoded), nullableUUIDText(p.UserID)).Scan(&newVersion); err != nil {
			return nil, err
		}
	}
	title := name
	if title == "" {
		title = "团队规范"
	}
	if _, err = tx.Exec(ctx, `INSERT INTO activity_logs (id, project_id, user_id, action, entity_type, entity_id, entity_title, details, created_at, updated_at) VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'team.norms_updated', 'team_norm', $3::uuid, $4, $5, now(), now())`,
		nullableUUIDPtr(projectID), p.UserID, id, title, string(encoded)); err != nil {
		return nil, err
	}
	var updatedAt string
	if err = tx.QueryRow(ctx, `SELECT `+teamNormTimeSQL+` FROM team_norms WHERE id=$1::uuid`, id).Scan(&updatedAt); err != nil {
		return nil, err
	}
	if err = tx.Commit(ctx); err != nil {
		return nil, err
	}
	return teamNormResponse(id, teamID, projectID, string(encoded), newVersion, &p.UserID, updatedAt), nil
}
