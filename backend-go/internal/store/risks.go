package store

import (
	"context"
	"encoding/json"
	"errors"

	"github.com/jackc/pgx/v5"
)

func riskNotFound() error { return RuleError{Status: 404, Detail: "Risk alert not found"} }

// RiskProject returns the project id of a risk alert, or a not-found rule error.
// Callers use it for project-scoped permission checks.
func (s *Store) RiskProject(ctx context.Context, id string) (string, error) {
	var project string
	err := s.pool.QueryRow(ctx, `SELECT project_id::text FROM risk_alerts WHERE id=$1::uuid`, id).Scan(&project)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", riskNotFound()
	}
	return project, err
}

// ListRisks lists a project's risk alerts as JSON, newest first. It is read-only
// and performs no permission check.
func (s *Store) ListRisks(ctx context.Context, project string) ([]json.RawMessage, error) {
	rows, err := s.pool.Query(ctx, `SELECT row_to_json(r) FROM risk_alerts r WHERE project_id=$1::uuid ORDER BY created_at DESC,id DESC`, project)
	if err != nil {
		return nil, err
	}
	return pgx.CollectRows(rows, pgx.RowTo[json.RawMessage])
}

// UpdateRiskStatus sets a risk alert status and, when actor is set, records the
// acknowledging user, in a single statement. updated_at moves only on a real
// change. It returns a not-found rule error for an unknown id.
func (s *Store) UpdateRiskStatus(ctx context.Context, id, status string, actor *string) (json.RawMessage, error) {
	var result json.RawMessage
	err := s.pool.QueryRow(ctx, `WITH r AS (UPDATE risk_alerts SET status=$2::text,acknowledged_by=coalesce($3::uuid,acknowledged_by),updated_at=CASE WHEN status IS DISTINCT FROM $2::text OR ($3 IS NOT NULL AND acknowledged_by IS DISTINCT FROM $3) THEN now() ELSE updated_at END WHERE id=$1::uuid RETURNING *) SELECT row_to_json(r) FROM r`, id, status, actor).Scan(&result)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, riskNotFound()
	}
	return result, err
}

// RiskDetectionContext builds the project context JSON used for risk detection
// in a read-only transaction.
func (s *Store) RiskDetectionContext(ctx context.Context, project string) ([]byte, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	return scheduledHealthContext(ctx, tx, project)
}

// DetectedRisk is one risk returned by detection. Nil Type, Severity and Title
// fall back to schedule, medium and "Detected Risk" on insert.
type DetectedRisk struct {
	Type            *string         `json:"type"`
	Severity        *string         `json:"severity"`
	Title           *string         `json:"title"`
	Description     string          `json:"description"`
	Evidence        json.RawMessage `json:"evidence"`
	SuggestedAction *string         `json:"suggested_action"`
}

// RecordRiskDashboard stores the detected risks as active alerts and returns the
// project's risk dashboard in one transaction. Alerts are always inserted; there
// is no de-duplication, so the caller must not retry a committed call.
func (s *Store) RecordRiskDashboard(ctx context.Context, project string, detected []DetectedRisk) (json.RawMessage, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	for _, risk := range detected {
		evidence := string(risk.Evidence)
		if evidence == "" {
			evidence = `""`
		}
		if _, err = tx.Exec(ctx, `INSERT INTO risk_alerts (id,project_id,risk_type,severity,title,description,evidence,suggested_action,status) VALUES (gen_random_uuid(),$1::uuid,coalesce($2,'schedule'),coalesce($3,'medium'),coalesce($4,'Detected Risk'),$5,$6,$7,'active')`, project, risk.Type, risk.Severity, risk.Title, risk.Description, evidence, risk.SuggestedAction); err != nil {
			return nil, err
		}
	}
	var result json.RawMessage
	err = tx.QueryRow(ctx, `WITH risks AS (SELECT * FROM risk_alerts WHERE project_id=$1::uuid),
 top AS (SELECT * FROM risks WHERE status='active' ORDER BY CASE severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 WHEN 'low' THEN 3 ELSE 4 END,created_at DESC,id DESC LIMIT 5)
 SELECT json_build_object('project_id',$1::uuid,'total_risks',count(*),
 'active_risks',count(*) FILTER(WHERE status='active'), 'acknowledged_risks',count(*) FILTER(WHERE status='acknowledged'),
 'resolved_risks',count(*) FILTER(WHERE status='resolved'),'dismissed_risks',count(*) FILTER(WHERE status='dismissed'),
 'risks_by_severity',coalesce((SELECT json_object_agg(severity,n) FROM (SELECT severity,count(*) n FROM risks GROUP BY severity) q),'{}'),
 'risks_by_type',coalesce((SELECT json_object_agg(risk_type,n) FROM (SELECT risk_type,count(*) n FROM risks GROUP BY risk_type) q),'{}'),
 'top_risks',coalesce((SELECT json_agg(top) FROM top),'[]'),'ai_analysis',NULL) FROM risks`, project).Scan(&result)
	if err != nil {
		return nil, err
	}
	return result, tx.Commit(ctx)
}
