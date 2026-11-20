package migrate

import (
	"context"
	"fmt"
	"github.com/jackc/pgx/v5"
)

func execSQL(ctx context.Context, tx pgx.Tx, sql string) error { _, e := tx.Exec(ctx, sql); return e }
func refuse(ctx context.Context, tx pgx.Tx, query, message string) error {
	var exists bool
	if e := tx.QueryRow(ctx, query).Scan(&exists); e != nil {
		return e
	}
	if exists {
		return fmt.Errorf("%s", message)
	}
	return nil
}
func init() { steps["20261117_0040"] = workflow0040; steps["20261001_0035"] = report0035 }
func workflow0040(ctx context.Context, tx pgx.Tx, up bool) error {
	if up {
		return execSQL(ctx, tx, `CREATE TABLE ai_schedule_adoptions (
 id UUID PRIMARY KEY, created_at TIMESTAMP NOT NULL DEFAULT now(), updated_at TIMESTAMP NOT NULL DEFAULT now(),
 suggestion_id UUID NOT NULL, operation_id VARCHAR(100) NOT NULL, request_hash VARCHAR(64) NOT NULL, decided_by UUID NOT NULL,
 created_ids JSON, updated_ids JSON, quality_feedback JSON,
 CONSTRAINT fk_ai_schedule_adoptions_suggestion_id FOREIGN KEY(suggestion_id) REFERENCES ai_schedule_suggestions(id) ON DELETE CASCADE,
 CONSTRAINT fk_ai_schedule_adoptions_decided_by FOREIGN KEY(decided_by) REFERENCES users(id),
 CONSTRAINT uq_ai_schedule_adoption_operation UNIQUE(suggestion_id,operation_id));
 CREATE INDEX ix_ai_schedule_adoptions_suggestion_id ON ai_schedule_adoptions(suggestion_id);
 CREATE TABLE work_item_acceptance_evidence (
 id UUID PRIMARY KEY, created_at TIMESTAMP NOT NULL DEFAULT now(), updated_at TIMESTAMP NOT NULL DEFAULT now(),
 project_id UUID NOT NULL, work_item_id UUID NOT NULL, kind VARCHAR(30) NOT NULL, url VARCHAR(2000), title VARCHAR(500), sha VARCHAR(40),
 test_name VARCHAR(200), test_status VARCHAR(20), verdict VARCHAR(10), note TEXT, fingerprint VARCHAR(64) NOT NULL,
 work_item_revision INTEGER NOT NULL, created_by UUID NOT NULL,
 CONSTRAINT fk_work_item_acceptance_evidence_project_id FOREIGN KEY(project_id) REFERENCES projects(id) ON DELETE CASCADE,
 CONSTRAINT fk_work_item_acceptance_evidence_work_item_id FOREIGN KEY(work_item_id) REFERENCES work_items(id) ON DELETE CASCADE,
 CONSTRAINT fk_work_item_acceptance_evidence_created_by FOREIGN KEY(created_by) REFERENCES users(id),
 CONSTRAINT uq_work_item_evidence_fingerprint UNIQUE(work_item_id,fingerprint));
 CREATE INDEX ix_work_item_acceptance_evidence_project_id ON work_item_acceptance_evidence(project_id);
 CREATE INDEX ix_work_item_acceptance_evidence_work_item_id ON work_item_acceptance_evidence(work_item_id);
 CREATE INDEX ix_work_item_acceptance_evidence_created_by ON work_item_acceptance_evidence(created_by);
 ALTER TABLE ai_draft_adoptions ADD COLUMN quality_feedback JSON;`)
	}
	// Block writers before all three checks; retain these locks until commit.
	if e := execSQL(ctx, tx, "LOCK TABLE ai_schedule_adoptions, work_item_acceptance_evidence, ai_draft_adoptions IN ACCESS EXCLUSIVE MODE"); e != nil {
		return e
	}
	for _, c := range [][2]string{
		{"SELECT EXISTS(SELECT 1 FROM ai_schedule_adoptions)", "cannot drop ai_schedule_adoptions while schedule-apply receipts exist"},
		{"SELECT EXISTS(SELECT 1 FROM work_item_acceptance_evidence)", "cannot drop work_item_acceptance_evidence while evidence rows exist"},
		{"SELECT EXISTS(SELECT 1 FROM ai_draft_adoptions WHERE quality_feedback IS NOT NULL)", "cannot drop ai_draft_adoptions.quality_feedback while feedback exists"},
	} {
		if e := refuse(ctx, tx, c[0], c[1]); e != nil {
			return e
		}
	}
	return execSQL(ctx, tx, `ALTER TABLE ai_draft_adoptions DROP COLUMN quality_feedback;
 DROP INDEX ix_work_item_acceptance_evidence_created_by; DROP INDEX ix_work_item_acceptance_evidence_work_item_id; DROP INDEX ix_work_item_acceptance_evidence_project_id;
 DROP TABLE work_item_acceptance_evidence; DROP INDEX ix_ai_schedule_adoptions_suggestion_id; DROP TABLE ai_schedule_adoptions;`)
}
func report0035(ctx context.Context, tx pgx.Tx, up bool) error {
	action := "action = 'scheduled_task'"
	if up {
		action = "action IN ('scheduled_task', 'project_report_draft')"
	} else {
		if e := execSQL(ctx, tx, "LOCK TABLE execution_jobs IN ACCESS EXCLUSIVE MODE"); e != nil {
			return e
		}
		if e := refuse(ctx, tx, "SELECT EXISTS(SELECT 1 FROM execution_jobs WHERE lineage_status = 'system' AND action = 'project_report_draft')", "cannot remove project_report_draft jobs while they exist"); e != nil {
			return e
		}
	}
	return execSQL(ctx, tx, `ALTER TABLE execution_jobs DROP CONSTRAINT ck_job_lineage_status;
 ALTER TABLE execution_jobs ADD CONSTRAINT ck_job_lineage_status CHECK (
 (lineage_status = 'bound' AND (agent_run_id IS NOT NULL OR coding_run_id IS NOT NULL)) OR
 (lineage_status = 'legacy_unresolved' AND agent_run_id IS NULL AND coding_run_id IS NULL) OR
 (lineage_status = 'system' AND `+action+` AND agent_run_id IS NULL AND coding_run_id IS NULL));`)
}
