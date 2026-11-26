package store

import (
	"context"
	"encoding/json"
)

// RiskAlertPage is one page of risk alerts for the MCP risk tool, with paging
// metadata.
type RiskAlertPage struct {
	Items    json.RawMessage `json:"items"`
	Page     int             `json:"page"`
	PageSize int             `json:"page_size"`
	Total    int             `json:"total"`
}

// RiskAlertsForMCP applies the tool policy's authorized project scope before
// counting and paginating. A nil scope permits the caller's unrestricted query.
func (s *Store) RiskAlertsForMCP(ctx context.Context, project, severity, status *string, authorizedProjects []string, page, pageSize int) (RiskAlertPage, error) {
	result := RiskAlertPage{Page: page}
	if page < 1 || pageSize < 0 {
		return result, RuleError{Status: 422, Detail: "页码或页大小无效"}
	}
	err := s.pool.QueryRow(ctx, `WITH alerts AS (
 SELECT * FROM risk_alerts WHERE ($1::uuid IS NULL OR project_id=$1) AND ($2::text IS NULL OR severity=$2) AND ($3::text IS NULL OR status=$3)
 AND ($4::text[] IS NULL OR project_id::text=ANY($4))
 ), selected AS (SELECT * FROM alerts ORDER BY created_at DESC,id DESC LIMIT $5 OFFSET ($6::bigint-1)*$5::bigint)
 SELECT coalesce((SELECT json_agg(selected) FROM selected),'[]'),(SELECT count(*) FROM selected),(SELECT count(*) FROM alerts)`, project, severity, status, authorizedProjects, pageSize, page).Scan(&result.Items, &result.PageSize, &result.Total)
	return result, err
}
