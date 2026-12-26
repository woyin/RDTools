package migrate

import (
	"context"

	"github.com/jackc/pgx/v5"
)

// wave9OnboardingStarter0051 adds the per-account onboarding card preference
// and the project starter-template application receipt. The migration seeds
// every existing account as hidden so old users are not shown onboarding by
// default, while accounts created after the migration default to visible in
// the store until they skip or complete it.
func init() { steps["20261226_0051"] = wave9OnboardingStarter0051 }

func wave9OnboardingStarter0051(ctx context.Context, tx pgx.Tx, up bool) error {
	if up {
		return execSQL(ctx, tx, wave9OnboardingStarter0051Up)
	}
	if err := execSQL(ctx, tx, wave9OnboardingStarter0051Lock); err != nil {
		return err
	}
	for _, check := range wave9OnboardingStarter0051Guards {
		if err := refuse(ctx, tx, check[0], check[1]); err != nil {
			return err
		}
	}
	return execSQL(ctx, tx, wave9OnboardingStarter0051Down)
}

var wave9OnboardingStarter0051Up = `
CREATE TABLE user_onboarding_state (
  user_id UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  visible BOOLEAN NOT NULL DEFAULT true,
  created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT now(),
  updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT now()
);

INSERT INTO user_onboarding_state (user_id, visible, created_at, updated_at)
SELECT id, false, now(), now() FROM users
ON CONFLICT (user_id) DO NOTHING;

CREATE TABLE project_template_applications (
  project_id UUID PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
  template_id UUID NOT NULL,
  applied_by UUID REFERENCES users(id) ON DELETE SET NULL,
  applied_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT now()
);

CREATE INDEX ix_project_template_applications_template ON project_template_applications (template_id);
`

var wave9OnboardingStarter0051Lock = `
LOCK TABLE user_onboarding_state, project_template_applications IN ACCESS EXCLUSIVE MODE
`

var wave9OnboardingStarter0051Guards = [][2]string{
	{"SELECT EXISTS(SELECT 1 FROM project_template_applications)", "cannot drop starter template applications while projects have applied templates"},
}

var wave9OnboardingStarter0051Down = `
DROP INDEX IF EXISTS ix_project_template_applications_template;
DROP TABLE IF EXISTS project_template_applications;
DROP TABLE IF EXISTS user_onboarding_state;
`
