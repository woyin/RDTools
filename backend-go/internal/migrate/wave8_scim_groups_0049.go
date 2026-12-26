package migrate

import (
	"context"

	"github.com/jackc/pgx/v5"
)

// wave8SCIMGroups0049 adds the explicit, organization-scoped SCIM group to
// team mapping and records the provenance of every team membership so SCIM
// group creation/update/delete can never damage a manual team or manual grant.
func init() { steps["20261224_0049"] = wave8SCIMGroups0049 }

func wave8SCIMGroups0049(ctx context.Context, tx pgx.Tx, up bool) error {
	if up {
		return execSQL(ctx, tx, wave8SCIMGroups0049Up)
	}
	if err := execSQL(ctx, tx, wave8SCIMGroups0049Lock); err != nil {
		return err
	}
	for _, check := range wave8SCIMGroups0049Guards {
		if err := refuse(ctx, tx, check[0], check[1]); err != nil {
			return err
		}
	}
	return execSQL(ctx, tx, wave8SCIMGroups0049Down)
}

var wave8SCIMGroups0049Up = `
CREATE TABLE scim_group_mappings (
  id UUID PRIMARY KEY,
  organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
  team_id UUID NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
  external_id VARCHAR(200) NOT NULL,
  display_name VARCHAR(255) NOT NULL DEFAULT '',
  provisioned_by VARCHAR(20) NOT NULL DEFAULT 'admin' CHECK (provisioned_by IN ('admin','scim')),
  created_at TIMESTAMP NOT NULL DEFAULT now(),
  updated_at TIMESTAMP NOT NULL DEFAULT now(),
  CONSTRAINT uq_scim_group_mapping_org_external UNIQUE (organization_id, external_id),
  CONSTRAINT uq_scim_group_mapping_team UNIQUE (team_id)
);
CREATE INDEX ix_scim_group_mappings_org ON scim_group_mappings (organization_id);
CREATE INDEX ix_scim_group_mappings_team ON scim_group_mappings (team_id);

ALTER TABLE team_members
  ADD COLUMN provisioned_by VARCHAR(20) NOT NULL DEFAULT 'manual',
  ADD COLUMN provisioned_group_id UUID;
ALTER TABLE team_members ADD CONSTRAINT ck_team_member_provisioned_by CHECK (provisioned_by IN ('manual','scim'));
ALTER TABLE team_members ADD CONSTRAINT fk_team_members_scim_group FOREIGN KEY (provisioned_group_id) REFERENCES scim_group_mappings(id) ON DELETE SET NULL;
CREATE INDEX ix_team_members_provisioned_group ON team_members (provisioned_group_id);
`

var wave8SCIMGroups0049Lock = `
LOCK TABLE scim_group_mappings, team_members IN ACCESS EXCLUSIVE MODE
`

var wave8SCIMGroups0049Guards = [][2]string{
	{"SELECT EXISTS(SELECT 1 FROM scim_group_mappings)", "cannot drop SCIM group mappings while mappings exist"},
	{"SELECT EXISTS(SELECT 1 FROM team_members WHERE provisioned_by = 'scim' OR provisioned_group_id IS NOT NULL)", "cannot drop SCIM member provenance while SCIM-provisioned members exist"},
}

var wave8SCIMGroups0049Down = `
DROP INDEX IF EXISTS ix_team_members_provisioned_group;
ALTER TABLE team_members DROP CONSTRAINT IF EXISTS fk_team_members_scim_group;
ALTER TABLE team_members DROP CONSTRAINT IF EXISTS ck_team_member_provisioned_by;
ALTER TABLE team_members DROP COLUMN IF EXISTS provisioned_group_id;
ALTER TABLE team_members DROP COLUMN IF EXISTS provisioned_by;
DROP TABLE IF EXISTS scim_group_mappings;
`
