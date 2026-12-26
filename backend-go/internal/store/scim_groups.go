package store

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
)

// SCIMGroupMember is one SCIM 2.0 Group member entry. Value is the user UUID.
type SCIMGroupMember struct {
	Value   string `json:"value"`
	Display string `json:"display,omitempty"`
	Ref     string `json:"$ref,omitempty"`
	Type    string `json:"type,omitempty"`
}

// SCIMGroupResource is a SCIM 2.0 Group backed by a team. A team either has an
// explicit organization-scoped mapping (scim_group_mappings) or, for legacy
// unmapped teams, an ownership derived from its portfolio. Only provable
// ownership is ever exposed.
type SCIMGroupResource struct {
	Schemas     []string          `json:"schemas"`
	ID          string            `json:"id"`
	ExternalID  string            `json:"externalId"`
	DisplayName string            `json:"displayName"`
	Members     []SCIMGroupMember `json:"members"`
	Meta        SCIMResourceMeta  `json:"meta"`
}

// SCIMGroupInput is the SCIM Group create payload.
type SCIMGroupInput struct {
	ExternalID  string
	DisplayName string
	Members     []string
}

// SCIMGroupFilter narrows a SCIM group listing. DisplayName matches the group
// display name and ExternalID matches the mapped external id (or team key).
type SCIMGroupFilter struct {
	DisplayName    string
	ExternalID     string
	OrganizationID string
	StartIndex     int
	Count          int
}

// SCIMGroupMapping is one explicit organization-scoped SCIM group to team
// mapping. ProvisionedBy is "scim" when SCIM created the team, "admin" when an
// administrator mapped an existing team.
type SCIMGroupMapping struct {
	ID             string `json:"id"`
	OrganizationID string `json:"organization_id"`
	TeamID         string `json:"team_id"`
	ExternalID     string `json:"external_id"`
	DisplayName    string `json:"display_name"`
	ProvisionedBy  string `json:"provisioned_by"`
	CreatedAt      string `json:"created_at"`
	UpdatedAt      string `json:"updated_at"`
}

var scimUUIDPattern = regexp.MustCompile(`^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$`)

const scimGroupSelect = `t.id::text, COALESCE(m.external_id, t.key), COALESCE(NULLIF(m.display_name,''), t.name), t.created_at, t.updated_at`

func scimGroupLocation(id string) string { return "/api/v1/scim/v2/Groups/" + id }

// scimTeamDerivedOwnerOrgsExpr resolves every organization that can claim a
// team via its portfolio: explicit organization_portfolios bindings plus any
// project of an organization that references the portfolio.
const scimTeamDerivedOwnerOrgsExpr = `ARRAY(SELECT DISTINCT oid FROM (
  SELECT op.organization_id AS oid FROM organization_portfolios op WHERE op.portfolio_id = t.portfolio_id
  UNION
  SELECT p.organization_id AS oid FROM projects p WHERE p.portfolio_id = t.portfolio_id AND p.organization_id IS NOT NULL
) scim_team_owners)`

// scimTeamEffectiveOwnerCountExpr and scimTeamEffectiveOwnerExpr prefer an
// explicit mapping over derived portfolio ownership.
const scimTeamEffectiveOwnerCountExpr = `CASE WHEN m.organization_id IS NOT NULL THEN 1 ELSE cardinality(` + scimTeamDerivedOwnerOrgsExpr + `) END`
const scimTeamEffectiveOwnerExpr = `COALESCE(m.organization_id::text, (` + scimTeamDerivedOwnerOrgsExpr + `)[1]::text, '')`

const scimGroupJoin = `FROM teams t LEFT JOIN scim_group_mappings m ON m.team_id = t.id`

// scimGroupScopeClause renders the row filter for a SCIM group query. A scoped
// token only sees teams mapped to that organization or legacy teams whose sole
// derived owner is that organization. An unscoped token only sees unmapped
// legacy teams and may only write to unowned ones.
func scimGroupScopeClause(organizationID string, writable bool, orgParam string) string {
	org := strings.TrimSpace(organizationID)
	if org != "" {
		return fmt.Sprintf("((m.organization_id IS NOT NULL AND m.organization_id = %s) OR (m.organization_id IS NULL AND cardinality(%s) = 1 AND %s = ANY(%s)))",
			orgParam, scimTeamDerivedOwnerOrgsExpr, orgParam, scimTeamDerivedOwnerOrgsExpr)
	}
	if writable {
		return fmt.Sprintf("m.organization_id IS NULL AND cardinality(%s) = 0", scimTeamDerivedOwnerOrgsExpr)
	}
	return fmt.Sprintf("m.organization_id IS NULL AND cardinality(%s) <= 1 AND NOT EXISTS (SELECT 1 FROM organizations o WHERE o.isolation_mode = 'strict' AND o.id = ANY(%s))", scimTeamDerivedOwnerOrgsExpr, scimTeamDerivedOwnerOrgsExpr)
}

// scimQuerier is the subset of pool/tx the group store needs.
type scimQuerier interface {
	Query(ctx context.Context, sql string, args ...any) (pgx.Rows, error)
	QueryRow(ctx context.Context, sql string, args ...any) pgx.Row
}

// scimGroupRow pairs a group resource with ownership and mapping facts.
type scimGroupRow struct {
	Resource             SCIMGroupResource
	OwnerCount           int
	OwnerOrg             string
	MappingID            string
	MappingProvisionedBy string
}

func scimGroupWritable(row scimGroupRow, organizationID string) bool {
	org := strings.TrimSpace(organizationID)
	if org != "" {
		return row.OwnerCount == 1 && row.OwnerOrg == org
	}
	return row.OwnerCount == 0
}

// loadSCIMGroupMembers reads the team's members in a stable order and de-dupes
// by user id so the response never repeats a member even if data drifted.
func (s *Store) loadSCIMGroupMembers(ctx context.Context, q scimQuerier, groupID string) ([]SCIMGroupMember, error) {
	rows, err := q.Query(ctx, `SELECT tm.user_id::text, coalesce(u.username,'')
		FROM team_members tm LEFT JOIN users u ON u.id = tm.user_id
		WHERE tm.team_id = $1::uuid ORDER BY tm.created_at, tm.user_id`, groupID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	members := []SCIMGroupMember{}
	seen := map[string]bool{}
	for rows.Next() {
		var member SCIMGroupMember
		var username string
		if err := rows.Scan(&member.Value, &username); err != nil {
			return nil, err
		}
		if seen[member.Value] {
			continue
		}
		seen[member.Value] = true
		member.Display = username
		member.Type = "User"
		member.Ref = scimUserLocation(member.Value)
		members = append(members, member)
	}
	return members, rows.Err()
}

// loadSCIMGroupQ loads one group inside the token's read scope and, optionally,
// locks the team row for a follow-up mutation.
func (s *Store) loadSCIMGroupQ(ctx context.Context, q scimQuerier, groupID, organizationID string, forUpdate bool) (scimGroupRow, error) {
	org := strings.TrimSpace(organizationID)
	args := []any{groupID}
	clause := scimGroupScopeClause("", false, "")
	if org != "" {
		args = append(args, org)
		clause = scimGroupScopeClause(org, false, fmt.Sprintf("$%d::uuid", len(args)))
	}
	statement := `SELECT ` + scimGroupSelect + `,
		` + scimTeamEffectiveOwnerCountExpr + `,
		` + scimTeamEffectiveOwnerExpr + `,
		COALESCE(m.id::text,''), COALESCE(m.provisioned_by,'')
		` + scimGroupJoin + ` WHERE t.id = $1::uuid AND ` + clause
	if forUpdate {
		statement += ` FOR UPDATE OF t`
	}
	var row scimGroupRow
	var created, updated time.Time
	err := q.QueryRow(ctx, statement, args...).Scan(
		&row.Resource.ID, &row.Resource.ExternalID, &row.Resource.DisplayName,
		&created, &updated, &row.OwnerCount, &row.OwnerOrg,
		&row.MappingID, &row.MappingProvisionedBy)
	if errors.Is(err, pgx.ErrNoRows) {
		return scimGroupRow{}, ErrNotFound
	}
	if err != nil {
		return scimGroupRow{}, err
	}
	row.Resource.Schemas = []string{SCIMGroupSchema}
	row.Resource.Meta = SCIMResourceMeta{
		ResourceType: "Group",
		Created:      created.UTC().Format(time.RFC3339),
		LastModified: updated.UTC().Format(time.RFC3339),
		Location:     scimGroupLocation(row.Resource.ID),
	}
	members, err := s.loadSCIMGroupMembers(ctx, q, row.Resource.ID)
	if err != nil {
		return scimGroupRow{}, err
	}
	row.Resource.Members = members
	return row, nil
}

// scimGroupForWrite loads a group and refuses the mutation unless the token can
// prove it owns the team's organization.
func (s *Store) scimGroupForWrite(ctx context.Context, tx pgx.Tx, groupID, organizationID string) (scimGroupRow, error) {
	row, err := s.loadSCIMGroupQ(ctx, tx, groupID, organizationID, true)
	if err != nil {
		return scimGroupRow{}, err
	}
	if !scimGroupWritable(row, organizationID) {
		return scimGroupRow{}, RuleError{Status: 409, Detail: "该 SCIM 组在当前令牌范围内只读：无法证明组织归属，或需要限定组织令牌"}
	}
	return row, nil
}

// scimGroupAudit writes a service-actor audit row for a group change inside the
// caller's transaction so the audit and the membership change commit together.
func scimGroupAudit(ctx context.Context, tx pgx.Tx, action, groupID string, changes map[string]any) error {
	raw, err := json.Marshal(changes)
	if err != nil {
		return err
	}
	_, err = tx.Exec(ctx, `INSERT INTO audit_logs
		(id, user_id, action, entity_type, entity_id, changes, actor_type, created_at)
		VALUES (gen_random_uuid(), NULL, $1, 'team', $2, $3, 'service', now())`, action, groupID, string(raw))
	return err
}

func scimUserAudit(ctx context.Context, tx pgx.Tx, actorUserID, action, teamID string, changes map[string]any) error {
	raw, err := json.Marshal(changes)
	if err != nil {
		return err
	}
	_, err = tx.Exec(ctx, `INSERT INTO audit_logs
		(id, user_id, action, entity_type, entity_id, changes, actor_type, created_at)
		VALUES (gen_random_uuid(), $1::uuid, $2, 'team', $3, $4, 'human', now())`, actorUserID, action, teamID, string(raw))
	return err
}

func (s *Store) scimSyncLog(ctx context.Context, tx pgx.Tx, groupID, memberID, operation, status, detail string) error {
	_, err := tx.Exec(ctx, `INSERT INTO scim_sync_logs (id, external_id, username, operation, status, detail)
		VALUES (gen_random_uuid(), $1, $2, $3, $4, $5)`, groupID, memberID, operation, status, detail)
	return err
}

// scimMappingIDParam converts an empty mapping id to a nil UUID parameter.
func scimMappingIDParam(mappingID string) any {
	if strings.TrimSpace(mappingID) == "" {
		return nil
	}
	return mappingID
}

// scimAddMemberTx validates and inserts one SCIM-provisioned membership inside
// the caller's transaction. It returns false when the user is already a member
// (manual or SCIM), keeping the existing row untouched.
func (s *Store) scimAddMemberTx(ctx context.Context, tx pgx.Tx, groupID, mappingID, ownerOrg, memberID string) (bool, error) {
	var userOrg *string
	var active bool
	err := tx.QueryRow(ctx, `SELECT organization_id::text, is_active FROM users WHERE id = $1::uuid`, memberID).Scan(&userOrg, &active)
	if errors.Is(err, pgx.ErrNoRows) {
		return false, RuleError{Status: 404, Detail: "SCIM 成员用户不存在"}
	}
	if err != nil {
		return false, err
	}
	if !active {
		return false, RuleError{Status: 422, Detail: "SCIM 成员用户已停用，拒绝加入组"}
	}
	memberOrg := ""
	if userOrg != nil {
		memberOrg = *userOrg
	}
	if memberOrg != ownerOrg {
		return false, RuleError{Status: 409, Detail: "成员与组不属于同一组织，禁止跨组织授权"}
	}
	var existingID string
	err = tx.QueryRow(ctx, `SELECT id::text FROM team_members WHERE team_id = $1::uuid AND user_id = $2::uuid`, groupID, memberID).Scan(&existingID)
	if err == nil {
		return false, nil
	}
	if !errors.Is(err, pgx.ErrNoRows) {
		return false, err
	}
	var memberRowID string
	err = tx.QueryRow(ctx, `INSERT INTO team_members (id, team_id, user_id, role, provisioned_by, provisioned_group_id)
		VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'member', 'scim', $3::uuid)
		RETURNING id::text`, groupID, memberID, scimMappingIDParam(mappingID)).Scan(&memberRowID)
	if err != nil {
		return false, err
	}
	detail, _ := json.Marshal(map[string]any{"member_id": memberRowID, "role": "member", "mapping_id": mappingID})
	if err := s.scimSyncLog(ctx, tx, groupID, memberID, "group.member.add", "succeeded", string(detail)); err != nil {
		return false, err
	}
	if err := scimGroupAudit(ctx, tx, "scim.group.member.add", groupID, map[string]any{
		"member_id": memberID, "role": "member", "organization_id": ownerOrg,
	}); err != nil {
		return false, err
	}
	return true, nil
}

// ListSCIMGroups returns one page of groups plus the total match count.
func (s *Store) ListSCIMGroups(ctx context.Context, filter SCIMGroupFilter) ([]SCIMGroupResource, int, error) {
	args := []any{}
	conditions := []string{}
	if org := strings.TrimSpace(filter.OrganizationID); org != "" {
		args = append(args, org)
		conditions = append(conditions, scimGroupScopeClause(org, false, fmt.Sprintf("$%d::uuid", len(args))))
	} else {
		conditions = append(conditions, scimGroupScopeClause("", false, ""))
	}
	if value := strings.TrimSpace(filter.DisplayName); value != "" {
		args = append(args, value)
		conditions = append(conditions, fmt.Sprintf("COALESCE(NULLIF(m.display_name,''), t.name) = $%d", len(args)))
	}
	if value := strings.TrimSpace(filter.ExternalID); value != "" {
		args = append(args, value)
		conditions = append(conditions, fmt.Sprintf("COALESCE(m.external_id, t.key) = $%d", len(args)))
	}
	where := strings.Join(conditions, " AND ")
	var total int
	if err := s.pool.QueryRow(ctx, `SELECT count(*) `+scimGroupJoin+` WHERE `+where, args...).Scan(&total); err != nil {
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
		`SELECT `+scimGroupSelect+` `+scimGroupJoin+` WHERE `+where+
			fmt.Sprintf(" ORDER BY t.created_at DESC, t.id LIMIT $%d OFFSET $%d", len(args)-1, len(args)), args...)
	if err != nil {
		return nil, 0, err
	}
	defer rows.Close()
	out := []SCIMGroupResource{}
	for rows.Next() {
		var g SCIMGroupResource
		var created, updated time.Time
		if err := rows.Scan(&g.ID, &g.ExternalID, &g.DisplayName, &created, &updated); err != nil {
			return nil, 0, err
		}
		g.Schemas = []string{SCIMGroupSchema}
		g.Meta = SCIMResourceMeta{
			ResourceType: "Group",
			Created:      created.UTC().Format(time.RFC3339),
			LastModified: updated.UTC().Format(time.RFC3339),
			Location:     scimGroupLocation(g.ID),
		}
		out = append(out, g)
	}
	if err := rows.Err(); err != nil {
		return nil, 0, err
	}
	rows.Close()
	for i := range out {
		members, err := s.loadSCIMGroupMembers(ctx, s.pool, out[i].ID)
		if err != nil {
			return nil, 0, err
		}
		out[i].Members = members
	}
	return out, total, nil
}

// GetSCIMGroup loads one group inside the token's read scope.
func (s *Store) GetSCIMGroup(ctx context.Context, groupID, organizationID string) (SCIMGroupResource, error) {
	row, err := s.loadSCIMGroupQ(ctx, s.pool, groupID, organizationID, false)
	if err != nil {
		return SCIMGroupResource{}, err
	}
	return row.Resource, nil
}

// scimCreateTeamKey chooses a globally unique team key for a SCIM-created team.
func (s *Store) scimCreateTeamKey(ctx context.Context, tx pgx.Tx, org, externalID string) (string, error) {
	candidate := strings.TrimSpace(externalID)
	if candidate == "" || len(candidate) > 40 {
		candidate = ""
	}
	usable := candidate != ""
	if usable {
		var exists bool
		if err := tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM teams WHERE key=$1)`, candidate).Scan(&exists); err != nil {
			return "", err
		}
		usable = !exists
	}
	if usable {
		return candidate, nil
	}
	sum := sha256.Sum256([]byte(org + "|" + externalID))
	key := "SCIM-" + hex.EncodeToString(sum[:6])
	var exists bool
	if err := tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM teams WHERE key=$1)`, key).Scan(&exists); err != nil {
		return "", err
	}
	if exists {
		return "", RuleError{Status: 409, Detail: "SCIM 团队标识冲突"}
	}
	return key, nil
}

// CreateSCIMGroup creates a SCIM-provisioned team, its explicit organization
// mapping and initial members in one transaction. Duplicate delivery of the
// same (organization, externalId) is idempotent and returns the existing group.
func (s *Store) CreateSCIMGroup(ctx context.Context, input SCIMGroupInput, organizationID string) (SCIMGroupResource, bool, error) {
	org := strings.TrimSpace(organizationID)
	if org == "" {
		return SCIMGroupResource{}, false, RuleError{Status: 403, Detail: "SCIM 组创建需要限定组织令牌"}
	}
	externalID := strings.TrimSpace(input.ExternalID)
	displayName := strings.TrimSpace(input.DisplayName)
	if externalID == "" {
		return SCIMGroupResource{}, false, RuleError{Status: 400, Detail: "externalId 不能为空"}
	}
	if displayName == "" {
		return SCIMGroupResource{}, false, RuleError{Status: 400, Detail: "displayName 不能为空"}
	}
	for _, member := range input.Members {
		if !scimUUIDPattern.MatchString(strings.TrimSpace(member)) {
			return SCIMGroupResource{}, false, RuleError{Status: 400, Detail: "成员 value 必须为用户 UUID"}
		}
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return SCIMGroupResource{}, false, err
	}
	defer tx.Rollback(ctx)
	if _, err := tx.Exec(ctx, `SELECT pg_advisory_xact_lock(hashtextextended($1, 0))`, "scim-group:"+org+":"+externalID); err != nil {
		return SCIMGroupResource{}, false, err
	}
	var existingID, existingTeam, existingBy string
	err = tx.QueryRow(ctx, `SELECT id::text, team_id::text, provisioned_by FROM scim_group_mappings
		WHERE organization_id = $1::uuid AND external_id = $2`, org, externalID).Scan(&existingID, &existingTeam, &existingBy)
	if err == nil {
		if existingBy != "scim" {
			return SCIMGroupResource{}, false, RuleError{Status: 409, Detail: "该外部组已映射到人工团队，拒绝覆盖"}
		}
		row, lerr := s.loadSCIMGroupQ(ctx, tx, existingTeam, org, false)
		if lerr != nil {
			return SCIMGroupResource{}, false, lerr
		}
		if err := tx.Commit(ctx); err != nil {
			return SCIMGroupResource{}, false, err
		}
		return row.Resource, false, nil
	}
	if !errors.Is(err, pgx.ErrNoRows) {
		return SCIMGroupResource{}, false, err
	}
	key, err := s.scimCreateTeamKey(ctx, tx, org, externalID)
	if err != nil {
		return SCIMGroupResource{}, false, err
	}
	var teamID string
	if err := tx.QueryRow(ctx, `INSERT INTO teams (id, name, key, status, description)
		VALUES (gen_random_uuid(), $1, $2, 'active', '') RETURNING id::text`, displayName, key).Scan(&teamID); err != nil {
		return SCIMGroupResource{}, false, err
	}
	var mappingID string
	if err := tx.QueryRow(ctx, `INSERT INTO scim_group_mappings
		(id, organization_id, team_id, external_id, display_name, provisioned_by)
		VALUES (gen_random_uuid(), $1::uuid, $2::uuid, $3, $4, 'scim') RETURNING id::text`,
		org, teamID, externalID, displayName).Scan(&mappingID); err != nil {
		return SCIMGroupResource{}, false, err
	}
	for _, member := range input.Members {
		if _, err := s.scimAddMemberTx(ctx, tx, teamID, mappingID, org, strings.TrimSpace(member)); err != nil {
			return SCIMGroupResource{}, false, err
		}
	}
	if err := scimGroupAudit(ctx, tx, "scim.group.create", teamID, map[string]any{
		"externalId": externalID, "displayName": displayName, "organization_id": org, "members": len(input.Members),
	}); err != nil {
		return SCIMGroupResource{}, false, err
	}
	row, err := s.loadSCIMGroupQ(ctx, tx, teamID, org, false)
	if err != nil {
		return SCIMGroupResource{}, false, err
	}
	if err := tx.Commit(ctx); err != nil {
		return SCIMGroupResource{}, false, err
	}
	return row.Resource, true, nil
}

// DeleteSCIMGroup removes a SCIM-provisioned group. It refuses to delete a
// manual team (no mapping or admin mapping), a team holding any manual or
// manually altered member, or a team referenced by project/work-item data.
func (s *Store) DeleteSCIMGroup(ctx context.Context, groupID, organizationID string) error {
	org := strings.TrimSpace(organizationID)
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	row, err := s.scimGroupForWrite(ctx, tx, groupID, org)
	if err != nil {
		return err
	}
	if row.MappingID == "" {
		return RuleError{Status: 409, Detail: "人工团队未由 SCIM 创建，禁止删除"}
	}
	if row.MappingProvisionedBy != "scim" {
		return RuleError{Status: 409, Detail: "人工映射团队未由 SCIM 创建，禁止删除"}
	}
	var manual bool
	if err := tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM team_members
		WHERE team_id = $1::uuid AND (provisioned_by <> 'scim' OR role <> 'member'))`, groupID).Scan(&manual); err != nil {
		return err
	}
	if manual {
		return RuleError{Status: 409, Detail: "团队包含人工成员或已人工修改成员，禁止删除"}
	}
	var referenced bool
	if err := tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM project_teams WHERE team_id = $1::uuid)
		OR EXISTS(SELECT 1 FROM work_items WHERE team_id = $1::uuid)
		OR EXISTS(SELECT 1 FROM team_norms WHERE team_id = $1::uuid)
		OR EXISTS(SELECT 1 FROM metrics_daily WHERE team_id = $1::uuid)
		OR EXISTS(SELECT 1 FROM workflow_transitions WHERE team_id = $1::uuid)`, groupID).Scan(&referenced); err != nil {
		return err
	}
	if referenced {
		return RuleError{Status: 409, Detail: "团队已被项目或工作项引用，禁止删除"}
	}
	if err := scimGroupAudit(ctx, tx, "scim.group.delete", groupID, map[string]any{
		"externalId": row.Resource.ExternalID, "organization_id": row.OwnerOrg,
	}); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `DELETE FROM team_members WHERE team_id = $1::uuid AND provisioned_by = 'scim'`, groupID); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `DELETE FROM teams WHERE id = $1::uuid`, groupID); err != nil {
		return RuleError{Status: 409, Detail: "团队仍被其他数据引用，禁止删除"}
	}
	return tx.Commit(ctx)
}

// AddSCIMGroupMember adds one user to a group. It is additive and idempotent:
// an existing membership (manual or SCIM) is never rewritten or downgraded.
func (s *Store) AddSCIMGroupMember(ctx context.Context, groupID, memberID, organizationID string) (SCIMGroupResource, bool, error) {
	org := strings.TrimSpace(organizationID)
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return SCIMGroupResource{}, false, err
	}
	defer tx.Rollback(ctx)
	row, err := s.scimGroupForWrite(ctx, tx, groupID, org)
	if err != nil {
		return SCIMGroupResource{}, false, err
	}
	inserted, err := s.scimAddMemberTx(ctx, tx, groupID, row.MappingID, row.OwnerOrg, memberID)
	if err != nil {
		_ = tx.Rollback(ctx)
		s.recordSCIMSync(ctx, groupID, memberID, "group.member.add", "failed", err.Error())
		return SCIMGroupResource{}, false, err
	}
	members, err := s.loadSCIMGroupMembers(ctx, tx, groupID)
	if err != nil {
		return SCIMGroupResource{}, false, err
	}
	row.Resource.Members = members
	if err := tx.Commit(ctx); err != nil {
		s.recordSCIMSync(ctx, groupID, memberID, "group.member.add", "failed", err.Error())
		return SCIMGroupResource{}, false, err
	}
	return row.Resource, inserted, nil
}

// RemoveSCIMGroupMember removes one membership only when the row is proven to
// be SCIM-provisioned, unaltered (role member) and owned by this group's
// mapping. Manual grants or manually altered rows are refused with 409.
func (s *Store) RemoveSCIMGroupMember(ctx context.Context, groupID, memberID, organizationID string) (SCIMGroupResource, error) {
	org := strings.TrimSpace(organizationID)
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return SCIMGroupResource{}, err
	}
	defer tx.Rollback(ctx)
	row, err := s.scimGroupForWrite(ctx, tx, groupID, org)
	if err != nil {
		return SCIMGroupResource{}, err
	}
	var memberRowID, role, provisionedBy string
	var groupRef *string
	err = tx.QueryRow(ctx, `SELECT id::text, role, provisioned_by, provisioned_group_id::text
		FROM team_members WHERE team_id = $1::uuid AND user_id = $2::uuid`, groupID, memberID).
		Scan(&memberRowID, &role, &provisionedBy, &groupRef)
	if errors.Is(err, pgx.ErrNoRows) {
		members, merr := s.loadSCIMGroupMembers(ctx, tx, groupID)
		if merr != nil {
			return SCIMGroupResource{}, merr
		}
		row.Resource.Members = members
		if err := tx.Commit(ctx); err != nil {
			return SCIMGroupResource{}, err
		}
		return row.Resource, nil
	}
	if err != nil {
		return SCIMGroupResource{}, err
	}
	owned := provisionedBy == "scim" && role == "member"
	if owned {
		if row.MappingID == "" {
			owned = groupRef == nil
		} else {
			owned = groupRef != nil && *groupRef == row.MappingID
		}
	}
	if !owned {
		_ = tx.Rollback(ctx)
		s.recordSCIMSync(ctx, groupID, memberID, "group.member.remove", "failed", "非 SCIM 管理授权或已被人工修改")
		return SCIMGroupResource{}, RuleError{Status: 409, Detail: "该成员不是本 SCIM 组授权或已被人工修改，拒绝移除"}
	}
	if _, err := tx.Exec(ctx, `DELETE FROM team_members WHERE id = $1::uuid`, memberRowID); err != nil {
		_ = tx.Rollback(ctx)
		s.recordSCIMSync(ctx, groupID, memberID, "group.member.remove", "failed", err.Error())
		return SCIMGroupResource{}, err
	}
	if err := s.scimSyncLog(ctx, tx, groupID, memberID, "group.member.remove", "succeeded", "SCIM group member removed"); err != nil {
		_ = tx.Rollback(ctx)
		return SCIMGroupResource{}, err
	}
	if err := scimGroupAudit(ctx, tx, "scim.group.member.remove", groupID, map[string]any{
		"member_id": memberID, "organization_id": row.OwnerOrg,
	}); err != nil {
		_ = tx.Rollback(ctx)
		return SCIMGroupResource{}, err
	}
	members, err := s.loadSCIMGroupMembers(ctx, tx, groupID)
	if err != nil {
		return SCIMGroupResource{}, err
	}
	row.Resource.Members = members
	if err := tx.Commit(ctx); err != nil {
		s.recordSCIMSync(ctx, groupID, memberID, "group.member.remove", "failed", err.Error())
		return SCIMGroupResource{}, err
	}
	return row.Resource, nil
}

// RenameSCIMGroup syncs the group displayName onto the mapped team name and
// mapping display name.
func (s *Store) RenameSCIMGroup(ctx context.Context, groupID, displayName, organizationID string) (SCIMGroupResource, error) {
	name := strings.TrimSpace(displayName)
	if name == "" {
		return SCIMGroupResource{}, RuleError{Status: 400, Detail: "displayName 不能为空"}
	}
	org := strings.TrimSpace(organizationID)
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return SCIMGroupResource{}, err
	}
	defer tx.Rollback(ctx)
	if _, err := s.scimGroupForWrite(ctx, tx, groupID, org); err != nil {
		return SCIMGroupResource{}, err
	}
	if _, err := tx.Exec(ctx, `UPDATE teams SET name = $2, updated_at = now() WHERE id = $1::uuid`, groupID, name); err != nil {
		return SCIMGroupResource{}, err
	}
	if _, err := tx.Exec(ctx, `UPDATE scim_group_mappings SET display_name = $2, updated_at = now() WHERE team_id = $1::uuid`, groupID, name); err != nil {
		return SCIMGroupResource{}, err
	}
	if err := scimGroupAudit(ctx, tx, "scim.group.rename", groupID, map[string]any{"displayName": name}); err != nil {
		return SCIMGroupResource{}, err
	}
	row, err := s.loadSCIMGroupQ(ctx, tx, groupID, org, false)
	if err != nil {
		return SCIMGroupResource{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return SCIMGroupResource{}, err
	}
	return row.Resource, nil
}

// ListSCIMGroupMappings lists explicit mappings, optionally scoped to one org.
func (s *Store) ListSCIMGroupMappings(ctx context.Context, organizationID string) ([]SCIMGroupMapping, error) {
	args := []any{}
	where := ""
	if org := strings.TrimSpace(organizationID); org != "" {
		args = append(args, org)
		where = " WHERE organization_id = $1::uuid"
	}
	rows, err := s.pool.Query(ctx, `SELECT id::text, organization_id::text, team_id::text, external_id, display_name, provisioned_by, created_at, updated_at
		FROM scim_group_mappings`+where+` ORDER BY created_at DESC, id`, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []SCIMGroupMapping{}
	for rows.Next() {
		var m SCIMGroupMapping
		var created, updated time.Time
		if err := rows.Scan(&m.ID, &m.OrganizationID, &m.TeamID, &m.ExternalID, &m.DisplayName, &m.ProvisionedBy, &created, &updated); err != nil {
			return nil, err
		}
		m.CreatedAt = created.UTC().Format(time.RFC3339)
		m.UpdatedAt = updated.UTC().Format(time.RFC3339)
		out = append(out, m)
	}
	return out, rows.Err()
}

// CreateSCIMGroupMapping binds an existing team to an organization explicitly.
// This is the administrator-only path; SCIM tokens never call it.
func (s *Store) CreateSCIMGroupMapping(ctx context.Context, actorUserID, organizationID, teamID, externalID, displayName string) (SCIMGroupMapping, error) {
	org := strings.TrimSpace(organizationID)
	team := strings.TrimSpace(teamID)
	ext := strings.TrimSpace(externalID)
	if org == "" || team == "" || ext == "" {
		return SCIMGroupMapping{}, RuleError{Status: 400, Detail: "organization_id、team_id 与 external_id 均不能为空"}
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return SCIMGroupMapping{}, err
	}
	defer tx.Rollback(ctx)
	var exists bool
	if err := tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM organizations WHERE id = $1::uuid)`, org).Scan(&exists); err != nil {
		return SCIMGroupMapping{}, err
	}
	if !exists {
		return SCIMGroupMapping{}, RuleError{Status: 404, Detail: "组织不存在"}
	}
	var teamName string
	err = tx.QueryRow(ctx, `SELECT name FROM teams WHERE id = $1::uuid FOR UPDATE`, team).Scan(&teamName)
	if errors.Is(err, pgx.ErrNoRows) {
		return SCIMGroupMapping{}, RuleError{Status: 404, Detail: "团队不存在"}
	}
	if err != nil {
		return SCIMGroupMapping{}, err
	}
	if strings.TrimSpace(displayName) == "" {
		displayName = teamName
	}
	if err := tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM scim_group_mappings WHERE team_id = $1::uuid)`, team).Scan(&exists); err != nil {
		return SCIMGroupMapping{}, err
	}
	if exists {
		return SCIMGroupMapping{}, RuleError{Status: 409, Detail: "该团队已有组织映射"}
	}
	if err := tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM scim_group_mappings WHERE organization_id = $1::uuid AND external_id = $2)`, org, ext).Scan(&exists); err != nil {
		return SCIMGroupMapping{}, err
	}
	if exists {
		return SCIMGroupMapping{}, RuleError{Status: 409, Detail: "该组织已映射相同 external_id"}
	}
	var m SCIMGroupMapping
	var created, updated time.Time
	if err := tx.QueryRow(ctx, `INSERT INTO scim_group_mappings
		(id, organization_id, team_id, external_id, display_name, provisioned_by)
		VALUES (gen_random_uuid(), $1::uuid, $2::uuid, $3, $4, 'admin')
		RETURNING id::text, organization_id::text, team_id::text, external_id, display_name, provisioned_by, created_at, updated_at`,
		org, team, ext, strings.TrimSpace(displayName)).Scan(&m.ID, &m.OrganizationID, &m.TeamID, &m.ExternalID, &m.DisplayName, &m.ProvisionedBy, &created, &updated); err != nil {
		return SCIMGroupMapping{}, err
	}
	m.CreatedAt = created.UTC().Format(time.RFC3339)
	m.UpdatedAt = updated.UTC().Format(time.RFC3339)
	if err := scimUserAudit(ctx, tx, actorUserID, "scim.group.mapping.create", team, map[string]any{
		"mapping_id": m.ID, "organization_id": org, "external_id": ext,
	}); err != nil {
		return SCIMGroupMapping{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return SCIMGroupMapping{}, err
	}
	return m, nil
}

// DeleteSCIMGroupMapping removes only the explicit mapping and hands SCIM
// provisioned members back to manual ownership. The team and every member row
// are preserved.
func (s *Store) DeleteSCIMGroupMapping(ctx context.Context, actorUserID, mappingID string) error {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	var teamID, externalID string
	err = tx.QueryRow(ctx, `SELECT team_id::text, external_id FROM scim_group_mappings WHERE id = $1::uuid FOR UPDATE`, mappingID).Scan(&teamID, &externalID)
	if errors.Is(err, pgx.ErrNoRows) {
		return ErrNotFound
	}
	if err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `UPDATE team_members SET provisioned_by = 'manual', provisioned_group_id = NULL, updated_at = now()
		WHERE provisioned_group_id = $1::uuid`, mappingID); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `DELETE FROM scim_group_mappings WHERE id = $1::uuid`, mappingID); err != nil {
		return err
	}
	if err := scimUserAudit(ctx, tx, actorUserID, "scim.group.mapping.delete", teamID, map[string]any{
		"mapping_id": mappingID, "external_id": externalID,
	}); err != nil {
		return err
	}
	return tx.Commit(ctx)
}
