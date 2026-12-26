package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"sort"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

const (
	riskInterventionTypePrefix      = "flow_intervention_"
	riskInterventionConfigKey       = "risk_intervention"
	riskInterventionDefaultInterval = 60
	riskInterventionMaxInterval     = 1440
	riskInterventionListLimit       = 500
	riskInterventionScheduleLimit   = 200
	riskInterventionEvidenceVersion = 1
)

// RiskInterventionReminderEvent is the in-app notification preference event
// used when a waiting-timeout intervention reminds the responsible owner.
const RiskInterventionReminderEvent = "risk.intervention.reminder"

// RiskInterventionEscalationEvent is the in-app notification preference event
// used when a severe intervention escalates to the project owner.
const RiskInterventionEscalationEvent = "risk.intervention.escalation"

// RiskInterventionAutoScanConfig is the explicit opt-in configuration stored
// in projects.ai_settings under the risk_intervention key.
type RiskInterventionAutoScanConfig struct {
	Enabled         bool       `json:"enabled"`
	IntervalMinutes int        `json:"interval_minutes"`
	LastScanAt      *time.Time `json:"last_scan_at,omitempty"`
	UpdatedAt       *time.Time `json:"updated_at,omitempty"`
	UpdatedBy       *string    `json:"updated_by,omitempty"`
}

// RiskIntervention is one intervention projected from a risk_alerts row and
// its evidence JSON.
type RiskIntervention struct {
	ID                      string     `json:"id"`
	RiskID                  string     `json:"risk_id"`
	ProjectID               string     `json:"project_id"`
	Fingerprint             string     `json:"fingerprint"`
	Kind                    string     `json:"kind"`
	KindLabel               string     `json:"kind_label"`
	WorkItemID              string     `json:"work_item_id"`
	WorkItemTitle           string     `json:"work_item_title"`
	Severity                string     `json:"severity"`
	State                   string     `json:"state"`
	Status                  string     `json:"status"`
	Reasons                 []string   `json:"reasons"`
	WaitingDays             float64    `json:"waiting_days,omitempty"`
	TransitionCount         int        `json:"transition_count,omitempty"`
	ReworkCount             int        `json:"rework_count,omitempty"`
	OwnerID                 *string    `json:"owner_id,omitempty"`
	ReporterID              *string    `json:"reporter_id,omitempty"`
	DetectedAt              time.Time  `json:"detected_at"`
	LastSeenAt              time.Time  `json:"last_seen_at"`
	RecoveredAt             *time.Time `json:"recovered_at,omitempty"`
	Outcome                 string     `json:"outcome,omitempty"`
	NotifiedRecipients      []string   `json:"notified_recipients"`
	EscalatedRecipients     []string   `json:"escalated_recipients"`
	RetrospectiveWorkItemID *string    `json:"retrospective_work_item_id,omitempty"`
	RetrospectiveCreatedAt  *time.Time `json:"retrospective_created_at,omitempty"`
	ScanCount               int        `json:"scan_count"`
}

// RiskInterventionScanOptions controls one intervention scan.
type RiskInterventionScanOptions struct {
	DryRun          bool
	AutoScanEnabled *bool
	IntervalMinutes *int
	Now             time.Time
}

// RiskInterventionScanResult summarizes one scan and its planned or applied work.
type RiskInterventionScanResult struct {
	ProjectID      string                         `json:"project_id"`
	DryRun         bool                           `json:"dry_run"`
	GeneratedAt    time.Time                      `json:"generated_at"`
	Created        int                            `json:"created"`
	Updated        int                            `json:"updated"`
	Recovered      int                            `json:"recovered"`
	Notifications  int                            `json:"notifications"`
	Escalations    int                            `json:"escalations"`
	Findings       []RiskIntervention             `json:"findings"`
	RecoveredItems []RiskIntervention             `json:"recovered_items"`
	AutoScan       RiskInterventionAutoScanConfig `json:"auto_scan"`
}

// RiskInterventionRetrospectiveInput carries optional user supplied text for
// the single retrospective work item bound to an intervention.
type RiskInterventionRetrospectiveInput struct {
	Title       string
	Description string
}

// RiskInterventionRetrospectiveResult reports the bound retrospective item.
type RiskInterventionRetrospectiveResult struct {
	RiskID       string           `json:"risk_id"`
	WorkItemID   string           `json:"work_item_id"`
	Created      bool             `json:"created"`
	Intervention RiskIntervention `json:"intervention"`
}

// RiskInterventionScheduleResult summarizes one scheduled auto-scan tick.
type RiskInterventionScheduleResult struct {
	CheckedAt       time.Time                    `json:"checked_at"`
	ScannedProjects int                          `json:"scanned_projects"`
	SkippedProjects int                          `json:"skipped_projects"`
	Results         []RiskInterventionScanResult `json:"results"`
}

type riskInterventionEvidence struct {
	Version                 int        `json:"version"`
	Fingerprint             string     `json:"fingerprint"`
	Kind                    string     `json:"kind"`
	WorkItemID              string     `json:"work_item_id"`
	WorkItemTitle           string     `json:"work_item_title"`
	Severity                string     `json:"severity"`
	Reasons                 []string   `json:"reasons"`
	WaitingDays             float64    `json:"waiting_days,omitempty"`
	TransitionCount         int        `json:"transition_count,omitempty"`
	ReworkCount             int        `json:"rework_count,omitempty"`
	OwnerID                 *string    `json:"owner_id,omitempty"`
	ReporterID              *string    `json:"reporter_id,omitempty"`
	State                   string     `json:"state"`
	DetectedAt              time.Time  `json:"detected_at"`
	LastSeenAt              time.Time  `json:"last_seen_at"`
	RecoveredAt             *time.Time `json:"recovered_at,omitempty"`
	Outcome                 string     `json:"outcome,omitempty"`
	NotifiedRecipients      []string   `json:"notified_recipients"`
	EscalatedRecipients     []string   `json:"escalated_recipients"`
	RetrospectiveWorkItemID *string    `json:"retrospective_work_item_id,omitempty"`
	RetrospectiveCreatedAt  *time.Time `json:"retrospective_created_at,omitempty"`
	ScanCount               int        `json:"scan_count"`
}

type riskInterventionFinding struct {
	Fingerprint string
	Kind        string
	Item        FlowDiagnosisItem
}

type riskInterventionRow struct {
	ID          string
	ProjectID   string
	RiskType    string
	Severity    string
	Title       string
	Description string
	Status      string
	Evidence    string
	CreatedAt   time.Time
	UpdatedAt   time.Time
}

type riskInterventionExisting struct {
	Row      riskInterventionRow
	Evidence riskInterventionEvidence
}

func riskInterventionFingerprint(kind, workItemID string) string {
	return strings.TrimSpace(kind) + ":" + strings.TrimSpace(workItemID)
}

func riskInterventionIntervalOrDefault(value int) int {
	if value <= 0 {
		return riskInterventionDefaultInterval
	}
	return value
}

func riskInterventionDue(cfg RiskInterventionAutoScanConfig, now time.Time) bool {
	if !cfg.Enabled {
		return false
	}
	if cfg.LastScanAt == nil {
		return true
	}
	interval := time.Duration(riskInterventionIntervalOrDefault(cfg.IntervalMinutes)) * time.Minute
	return !now.Before(cfg.LastScanAt.Add(interval))
}

func riskInterventionFindings(result FlowDiagnosisResult) []riskInterventionFinding {
	findings := []riskInterventionFinding{}
	for _, category := range result.Diagnoses {
		if category.Severity == "ok" {
			continue
		}
		for _, item := range category.Items {
			if item.Severity == "ok" || item.WorkItemID == "" {
				continue
			}
			findings = append(findings, riskInterventionFinding{
				Fingerprint: riskInterventionFingerprint(category.Kind, item.WorkItemID),
				Kind:        category.Kind,
				Item:        item,
			})
			if len(findings) >= riskInterventionListLimit {
				return findings
			}
		}
	}
	return findings
}

func riskInterventionTruncatedKinds(result FlowDiagnosisResult) map[string]bool {
	out := map[string]bool{}
	for _, category := range result.Diagnoses {
		if category.Truncated {
			out[category.Kind] = true
		}
	}
	return out
}

func riskInterventionNewEvidence(finding riskInterventionFinding, now time.Time) riskInterventionEvidence {
	item := finding.Item
	reasons := append([]string{}, item.Reasons...)
	return riskInterventionEvidence{
		Version:             riskInterventionEvidenceVersion,
		Fingerprint:         finding.Fingerprint,
		Kind:                finding.Kind,
		WorkItemID:          item.WorkItemID,
		WorkItemTitle:       item.Title,
		Severity:            item.Severity,
		Reasons:             reasons,
		WaitingDays:         item.WaitingDays,
		TransitionCount:     item.TransitionCount,
		ReworkCount:         item.ReworkCount,
		OwnerID:             item.OwnerID,
		ReporterID:          item.ReporterID,
		State:               "open",
		DetectedAt:          now,
		LastSeenAt:          now,
		NotifiedRecipients:  []string{},
		EscalatedRecipients: []string{},
		ScanCount:           1,
	}
}

func riskInterventionRefreshEvidence(ev *riskInterventionEvidence, finding riskInterventionFinding, now time.Time) {
	item := finding.Item
	ev.Version = riskInterventionEvidenceVersion
	ev.Kind = finding.Kind
	ev.WorkItemID = item.WorkItemID
	ev.WorkItemTitle = item.Title
	ev.Severity = item.Severity
	ev.Reasons = append([]string{}, item.Reasons...)
	ev.WaitingDays = item.WaitingDays
	ev.TransitionCount = item.TransitionCount
	ev.ReworkCount = item.ReworkCount
	ev.OwnerID = item.OwnerID
	ev.ReporterID = item.ReporterID
	ev.LastSeenAt = now
	ev.ScanCount++
	if ev.NotifiedRecipients == nil {
		ev.NotifiedRecipients = []string{}
	}
	if ev.EscalatedRecipients == nil {
		ev.EscalatedRecipients = []string{}
	}
}

func riskInterventionEncodeEvidence(ev riskInterventionEvidence) (string, error) {
	if ev.Reasons == nil {
		ev.Reasons = []string{}
	}
	if ev.NotifiedRecipients == nil {
		ev.NotifiedRecipients = []string{}
	}
	if ev.EscalatedRecipients == nil {
		ev.EscalatedRecipients = []string{}
	}
	raw, err := json.Marshal(ev)
	if err != nil {
		return "", err
	}
	return string(raw), nil
}

func riskInterventionParseEvidence(raw string) (riskInterventionEvidence, error) {
	var ev riskInterventionEvidence
	if strings.TrimSpace(raw) == "" {
		return ev, errors.New("empty intervention evidence")
	}
	if err := json.Unmarshal([]byte(raw), &ev); err != nil {
		return ev, err
	}
	if ev.Version <= 0 || ev.Fingerprint == "" || ev.WorkItemID == "" {
		return ev, errors.New("incomplete intervention evidence")
	}
	if ev.Reasons == nil {
		ev.Reasons = []string{}
	}
	if ev.NotifiedRecipients == nil {
		ev.NotifiedRecipients = []string{}
	}
	if ev.EscalatedRecipients == nil {
		ev.EscalatedRecipients = []string{}
	}
	return ev, nil
}

func riskInterventionOutcome(ev riskInterventionEvidence) string {
	if ev.RetrospectiveWorkItemID != nil && *ev.RetrospectiveWorkItemID != "" {
		return "recovered_after_retrospective"
	}
	return "recovered_without_retrospective"
}

func riskInterventionAlertSeverity(severity string) string {
	if severity == "critical" {
		return "critical"
	}
	return "high"
}

func riskInterventionTruncate(value string, limit int) string {
	runes := []rune(value)
	if len(runes) <= limit {
		return value
	}
	return string(runes[:limit])
}

func riskInterventionTitle(finding riskInterventionFinding) string {
	title := FlowDiagnosisKindLabel(finding.Kind) + "干预：" + finding.Item.Title
	return riskInterventionTruncate(title, 480)
}

func riskInterventionDescription(ev riskInterventionEvidence) string {
	if len(ev.Reasons) == 0 {
		return "流程诊断发现需要干预的事项"
	}
	return strings.Join(ev.Reasons, "；")
}

func riskInterventionResponse(row riskInterventionRow, ev riskInterventionEvidence) RiskIntervention {
	return RiskIntervention{
		ID:                      row.ID,
		RiskID:                  row.ID,
		ProjectID:               row.ProjectID,
		Fingerprint:             ev.Fingerprint,
		Kind:                    ev.Kind,
		KindLabel:               FlowDiagnosisKindLabel(ev.Kind),
		WorkItemID:              ev.WorkItemID,
		WorkItemTitle:           ev.WorkItemTitle,
		Severity:                ev.Severity,
		State:                   ev.State,
		Status:                  row.Status,
		Reasons:                 ev.Reasons,
		WaitingDays:             ev.WaitingDays,
		TransitionCount:         ev.TransitionCount,
		ReworkCount:             ev.ReworkCount,
		OwnerID:                 ev.OwnerID,
		ReporterID:              ev.ReporterID,
		DetectedAt:              ev.DetectedAt,
		LastSeenAt:              ev.LastSeenAt,
		RecoveredAt:             ev.RecoveredAt,
		Outcome:                 ev.Outcome,
		NotifiedRecipients:      ev.NotifiedRecipients,
		EscalatedRecipients:     ev.EscalatedRecipients,
		RetrospectiveWorkItemID: ev.RetrospectiveWorkItemID,
		RetrospectiveCreatedAt:  ev.RetrospectiveCreatedAt,
		ScanCount:               ev.ScanCount,
	}
}

func riskInterventionConfigFromBytes(raw []byte) RiskInterventionAutoScanConfig {
	cfg := RiskInterventionAutoScanConfig{IntervalMinutes: riskInterventionDefaultInterval}
	if len(raw) == 0 {
		return cfg
	}
	var doc struct {
		Config *RiskInterventionAutoScanConfig `json:"risk_intervention"`
	}
	if err := json.Unmarshal(raw, &doc); err != nil || doc.Config == nil {
		return cfg
	}
	cfg = *doc.Config
	cfg.IntervalMinutes = riskInterventionIntervalOrDefault(cfg.IntervalMinutes)
	return cfg
}

func riskInterventionConfigQuery(ctx context.Context, q Querier, projectID string) (RiskInterventionAutoScanConfig, error) {
	var raw []byte
	err := q.QueryRow(ctx, `SELECT ai_settings FROM projects WHERE id=$1::uuid`, projectID).Scan(&raw)
	if errors.Is(err, pgx.ErrNoRows) {
		return RiskInterventionAutoScanConfig{}, ErrNotFound
	}
	if err != nil {
		return RiskInterventionAutoScanConfig{}, err
	}
	return riskInterventionConfigFromBytes(raw), nil
}

// GetRiskInterventionAutoScanConfig reads the explicit auto-scan config for one project.
func (s *Store) GetRiskInterventionAutoScanConfig(ctx context.Context, projectID string) (RiskInterventionAutoScanConfig, error) {
	return riskInterventionConfigQuery(ctx, s.pool, projectID)
}

func riskInterventionConfigWrite(ctx context.Context, tx pgx.Tx, projectID string, cfg RiskInterventionAutoScanConfig) error {
	raw, err := json.Marshal(cfg)
	if err != nil {
		return err
	}
	_, err = tx.Exec(ctx, `UPDATE projects SET ai_settings = jsonb_set(CASE WHEN ai_settings IS NULL OR ai_settings::text='null' THEN '{}'::jsonb ELSE ai_settings::jsonb END, '{risk_intervention}', $2::jsonb, true)::json, updated_at=now() WHERE id=$1::uuid`, projectID, string(raw))
	return err
}

// SetRiskInterventionAutoScanConfig explicitly enables or disables periodic
// checks for a project. It requires project edit permission.
func (s *Store) SetRiskInterventionAutoScanConfig(ctx context.Context, p authz.Principal, projectID string, enabled bool, intervalMinutes int) (RiskInterventionAutoScanConfig, error) {
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, &projectID, authz.ResourceProjects, authz.ActionEdit); err != nil {
		return RiskInterventionAutoScanConfig{}, err
	}
	if intervalMinutes < 1 || intervalMinutes > riskInterventionMaxInterval {
		return RiskInterventionAutoScanConfig{}, RuleError{Status: 422, Detail: "自动检查间隔必须在 1 到 1440 分钟之间"}
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return RiskInterventionAutoScanConfig{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	cfg, err := riskInterventionConfigQuery(ctx, tx, projectID)
	if err != nil {
		return RiskInterventionAutoScanConfig{}, err
	}
	now := time.Now().UTC()
	cfg.Enabled = enabled
	cfg.IntervalMinutes = intervalMinutes
	cfg.UpdatedAt = &now
	if p.UserID != "" {
		cfg.UpdatedBy = &p.UserID
	}
	if err := riskInterventionConfigWrite(ctx, tx, projectID, cfg); err != nil {
		return RiskInterventionAutoScanConfig{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return RiskInterventionAutoScanConfig{}, err
	}
	return cfg, nil
}

func riskInterventionSelectRows(ctx context.Context, q Querier, projectID string) ([]riskInterventionRow, error) {
	rows, err := q.Query(ctx, `SELECT id::text,project_id::text,risk_type,severity,title,description,status,evidence,created_at,updated_at FROM risk_alerts WHERE project_id=$1::uuid AND risk_type LIKE 'flow_intervention_%' ORDER BY created_at DESC,id DESC LIMIT $2`, projectID, riskInterventionListLimit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []riskInterventionRow{}
	for rows.Next() {
		var row riskInterventionRow
		if err := rows.Scan(&row.ID, &row.ProjectID, &row.RiskType, &row.Severity, &row.Title, &row.Description, &row.Status, &row.Evidence, &row.CreatedAt, &row.UpdatedAt); err != nil {
			return nil, err
		}
		out = append(out, row)
	}
	return out, rows.Err()
}

func riskInterventionActiveRowsQuery(ctx context.Context, q Querier, projectID string) ([]riskInterventionRow, error) {
	rows, err := q.Query(ctx, `SELECT id::text,project_id::text,risk_type,severity,title,description,status,evidence,created_at,updated_at FROM risk_alerts WHERE project_id=$1::uuid AND risk_type LIKE 'flow_intervention_%' AND status NOT IN ('resolved','dismissed') ORDER BY created_at ASC,id ASC LIMIT $2`, projectID, riskInterventionListLimit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []riskInterventionRow{}
	for rows.Next() {
		var row riskInterventionRow
		if err := rows.Scan(&row.ID, &row.ProjectID, &row.RiskType, &row.Severity, &row.Title, &row.Description, &row.Status, &row.Evidence, &row.CreatedAt, &row.UpdatedAt); err != nil {
			return nil, err
		}
		out = append(out, row)
	}
	return out, rows.Err()
}

// ListRiskInterventions lists intervention records for one project, including
// recovered history. It enforces project view and work item view permissions.
func (s *Store) ListRiskInterventions(ctx context.Context, p authz.Principal, projectID string) ([]RiskIntervention, error) {
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, &projectID, authz.ResourceProjects, authz.ActionView); err != nil {
		return nil, err
	}
	if !p.IsAdmin {
		allowed, err := authz.Allowed(ctx, s.pool, p, &projectID, authz.ResourceWorkItems, authz.ActionView)
		if err != nil {
			return nil, err
		}
		if !allowed {
			return []RiskIntervention{}, nil
		}
	}
	rows, err := riskInterventionSelectRows(ctx, s.pool, projectID)
	if err != nil {
		return nil, err
	}
	out := make([]RiskIntervention, 0, len(rows))
	for _, row := range rows {
		ev, err := riskInterventionParseEvidence(row.Evidence)
		if err != nil {
			continue
		}
		out = append(out, riskInterventionResponse(row, ev))
	}
	return out, nil
}

func riskInterventionValidateOptions(opts RiskInterventionScanOptions) error {
	if opts.IntervalMinutes != nil && (*opts.IntervalMinutes < 1 || *opts.IntervalMinutes > riskInterventionMaxInterval) {
		return RuleError{Status: 422, Detail: "自动检查间隔必须在 1 到 1440 分钟之间"}
	}
	return nil
}

func riskInterventionExistingMap(rows []riskInterventionRow) map[string]riskInterventionExisting {
	out := make(map[string]riskInterventionExisting, len(rows))
	for _, row := range rows {
		ev, err := riskInterventionParseEvidence(row.Evidence)
		if err != nil {
			continue
		}
		out[ev.Fingerprint] = riskInterventionExisting{Row: row, Evidence: ev}
	}
	return out
}

func riskInterventionNewRow(projectID string, finding riskInterventionFinding, ev riskInterventionEvidence, now time.Time) riskInterventionRow {
	return riskInterventionRow{
		ProjectID:   projectID,
		RiskType:    riskInterventionTypePrefix + finding.Kind,
		Severity:    riskInterventionAlertSeverity(ev.Severity),
		Title:       riskInterventionTitle(finding),
		Description: riskInterventionDescription(ev),
		Status:      "active",
		CreatedAt:   now,
		UpdatedAt:   now,
	}
}

func riskInterventionContains(values []string, target string) bool {
	for _, value := range values {
		if value == target {
			return true
		}
	}
	return false
}

func riskInterventionResponsible(ev riskInterventionEvidence) string {
	if ev.OwnerID != nil && *ev.OwnerID != "" {
		return *ev.OwnerID
	}
	if ev.ReporterID != nil {
		return *ev.ReporterID
	}
	return ""
}

func riskInterventionProjectOwner(ctx context.Context, tx pgx.Tx, projectID string) (string, error) {
	var owner string
	err := tx.QueryRow(ctx, `SELECT owner_id::text FROM projects WHERE id=$1::uuid`, projectID).Scan(&owner)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", nil
	}
	return owner, err
}

func riskInterventionRecipientAllowed(ctx context.Context, tx pgx.Tx, projectID, recipient, event string) (bool, error) {
	var active bool
	err := tx.QueryRow(ctx, `SELECT is_active FROM users WHERE id=$1::uuid`, recipient).Scan(&active)
	if errors.Is(err, pgx.ErrNoRows) || !active {
		return false, nil
	}
	if err != nil {
		return false, err
	}
	allowed, err := authz.Allowed(ctx, tx, authz.Principal{UserID: recipient}, &projectID, authz.ResourceProjects, authz.ActionView)
	if err != nil || !allowed {
		return false, nil
	}
	enabled, err := NotificationChannelEnabledTx(ctx, tx, recipient, event, projectID, "in_app")
	if err != nil || !enabled {
		return false, nil
	}
	return true, nil
}

func riskInterventionNotify(ctx context.Context, tx pgx.Tx, projectID, riskID, recipient, event, title, message string) (bool, error) {
	ok, err := riskInterventionRecipientAllowed(ctx, tx, projectID, recipient, event)
	if err != nil || !ok {
		return false, err
	}
	comment := Comment{EntityType: "risk_alert", EntityID: riskID}
	if err := commentNotify(ctx, tx, projectID, recipient, event, title, message, "风险干预", comment, CommentEmailConfig{Enabled: false}); err != nil {
		return false, err
	}
	return true, nil
}

func riskInterventionNotifyIntervention(ctx context.Context, tx pgx.Tx, projectID, riskID string, ev *riskInterventionEvidence) (int, int, error) {
	notifications, escalations := 0, 0
	if ev.Kind == "waiting" && len(ev.NotifiedRecipients) == 0 {
		target := riskInterventionResponsible(*ev)
		if target != "" {
			sent, err := riskInterventionNotify(ctx, tx, projectID, riskID, target,
				RiskInterventionReminderEvent, "等待超时提醒", riskInterventionReminderMessage(*ev))
			if err != nil {
				return notifications, escalations, err
			}
			if sent {
				ev.NotifiedRecipients = append(ev.NotifiedRecipients, target)
				notifications++
			}
		}
	}
	if ev.Severity == "critical" && len(ev.EscalatedRecipients) == 0 {
		owner, err := riskInterventionProjectOwner(ctx, tx, projectID)
		if err != nil {
			return notifications, escalations, err
		}
		if owner != "" && !riskInterventionContains(ev.EscalatedRecipients, owner) {
			sent, err := riskInterventionNotify(ctx, tx, projectID, riskID, owner,
				RiskInterventionEscalationEvent, "严重流程风险升级", riskInterventionEscalationMessage(*ev))
			if err != nil {
				return notifications, escalations, err
			}
			if sent {
				ev.EscalatedRecipients = append(ev.EscalatedRecipients, owner)
				escalations++
			}
		}
	}
	if ev.State != "recovered" {
		ev.State = riskInterventionNextState(*ev)
	}
	return notifications, escalations, nil
}

func riskInterventionReminderMessage(ev riskInterventionEvidence) string {
	return fmt.Sprintf("事项「%s」已等待 %.2f 天，请负责人跟进处理。%s",
		ev.WorkItemTitle, ev.WaitingDays, riskInterventionDescription(ev))
}

func riskInterventionEscalationMessage(ev riskInterventionEvidence) string {
	return fmt.Sprintf("严重流程风险：事项「%s」需要项目负责人协调处理。%s",
		ev.WorkItemTitle, riskInterventionDescription(ev))
}

func riskInterventionNextState(ev riskInterventionEvidence) string {
	if len(ev.EscalatedRecipients) > 0 {
		return "escalated"
	}
	if len(ev.NotifiedRecipients) > 0 {
		return "reminded"
	}
	return "open"
}

func riskInterventionLockProject(ctx context.Context, tx pgx.Tx, projectID string) error {
	_, err := tx.Exec(ctx, `SELECT pg_advisory_xact_lock(hashtext($1))`, "risk_intervention:"+projectID)
	return err
}

func riskInterventionUpdateConfig(ctx context.Context, tx pgx.Tx, p authz.Principal, projectID string, opts RiskInterventionScanOptions, now time.Time) (RiskInterventionAutoScanConfig, error) {
	cfg, err := riskInterventionConfigQuery(ctx, tx, projectID)
	if err != nil {
		return cfg, err
	}
	write := false
	if opts.AutoScanEnabled != nil {
		cfg.Enabled = *opts.AutoScanEnabled
		write = true
	}
	if opts.IntervalMinutes != nil {
		cfg.IntervalMinutes = *opts.IntervalMinutes
		write = true
	}
	cfg.IntervalMinutes = riskInterventionIntervalOrDefault(cfg.IntervalMinutes)
	if write {
		cfg.UpdatedAt = &now
		if p.UserID != "" {
			cfg.UpdatedBy = &p.UserID
		}
	}
	if write || cfg.Enabled {
		cfg.LastScanAt = &now
		if err := riskInterventionConfigWrite(ctx, tx, projectID, cfg); err != nil {
			return cfg, err
		}
	}
	return cfg, nil
}

func riskInterventionApplyFinding(ctx context.Context, tx pgx.Tx, projectID string, finding riskInterventionFinding, existing *riskInterventionExisting, now time.Time) (RiskIntervention, int, int, bool, error) {
	var ev riskInterventionEvidence
	var row riskInterventionRow
	created := false
	if existing != nil {
		ev = existing.Evidence
		row = existing.Row
		riskInterventionRefreshEvidence(&ev, finding, now)
	} else {
		ev = riskInterventionNewEvidence(finding, now)
		row = riskInterventionNewRow(projectID, finding, ev, now)
		created = true
	}
	if created {
		if err := tx.QueryRow(ctx, `SELECT gen_random_uuid()::text`).Scan(&row.ID); err != nil {
			return RiskIntervention{}, 0, 0, false, err
		}
	}
	notifications, escalations, err := riskInterventionNotifyIntervention(ctx, tx, projectID, row.ID, &ev)
	if err != nil {
		return RiskIntervention{}, 0, 0, false, err
	}
	encoded, err := riskInterventionEncodeEvidence(ev)
	if err != nil {
		return RiskIntervention{}, 0, 0, false, err
	}
	row.Severity = riskInterventionAlertSeverity(ev.Severity)
	row.Title = riskInterventionTitle(finding)
	row.Description = riskInterventionDescription(ev)
	row.Evidence = encoded
	row.UpdatedAt = now
	if created {
		_, err = tx.Exec(ctx, `INSERT INTO risk_alerts(id,project_id,risk_type,severity,title,description,evidence,status,created_at,updated_at) VALUES($1::uuid,$2::uuid,$3,$4,$5,$6,$7,'active',$8,$9)`, row.ID, projectID, row.RiskType, row.Severity, row.Title, row.Description, row.Evidence, now, now)
	} else {
		_, err = tx.Exec(ctx, `UPDATE risk_alerts SET risk_type=$2,severity=$3,title=$4,description=$5,evidence=$6,status='active',updated_at=$7 WHERE id=$1::uuid AND project_id=$8::uuid`, row.ID, row.RiskType, row.Severity, row.Title, row.Description, row.Evidence, now, projectID)
	}
	if err != nil {
		return RiskIntervention{}, 0, 0, false, err
	}
	return riskInterventionResponse(row, ev), notifications, escalations, created, nil
}

func riskInterventionRecoverRow(ctx context.Context, tx pgx.Tx, existing riskInterventionExisting, now time.Time) (RiskIntervention, error) {
	ev := existing.Evidence
	row := existing.Row
	ev.State = "recovered"
	ev.RecoveredAt = &now
	ev.Outcome = riskInterventionOutcome(ev)
	encoded, err := riskInterventionEncodeEvidence(ev)
	if err != nil {
		return RiskIntervention{}, err
	}
	row.Status = "resolved"
	row.Evidence = encoded
	row.UpdatedAt = now
	if _, err := tx.Exec(ctx, `UPDATE risk_alerts SET status='resolved',evidence=$2,updated_at=$3 WHERE id=$1::uuid`, row.ID, encoded, now); err != nil {
		return RiskIntervention{}, err
	}
	return riskInterventionResponse(row, ev), nil
}

func riskInterventionScanApply(ctx context.Context, tx pgx.Tx, p authz.Principal, projectID string, findings []riskInterventionFinding, existing []riskInterventionRow, truncatedKinds map[string]bool, now time.Time, opts RiskInterventionScanOptions) (RiskInterventionScanResult, error) {
	result := RiskInterventionScanResult{ProjectID: projectID, GeneratedAt: now, Findings: []RiskIntervention{}, RecoveredItems: []RiskIntervention{}}
	active := riskInterventionExistingMap(existing)
	seen := make(map[string]bool, len(findings))
	for _, finding := range findings {
		seen[finding.Fingerprint] = true
		var entry *riskInterventionExisting
		if value, ok := active[finding.Fingerprint]; ok {
			copy := value
			entry = &copy
		}
		response, notifications, escalations, created, err := riskInterventionApplyFinding(ctx, tx, projectID, finding, entry, now)
		if err != nil {
			return result, err
		}
		result.Findings = append(result.Findings, response)
		result.Notifications += notifications
		result.Escalations += escalations
		if created {
			result.Created++
		} else {
			result.Updated++
		}
	}
	for fingerprint, entry := range active {
		if seen[fingerprint] || truncatedKinds[entry.Evidence.Kind] {
			continue
		}
		response, err := riskInterventionRecoverRow(ctx, tx, entry, now)
		if err != nil {
			return result, err
		}
		result.Recovered++
		result.RecoveredItems = append(result.RecoveredItems, response)
	}
	cfg, err := riskInterventionUpdateConfig(ctx, tx, p, projectID, opts, now)
	if err != nil {
		return result, err
	}
	result.AutoScan = cfg
	return result, nil
}

func riskInterventionPlanDryRun(ctx context.Context, s *Store, projectID string, findings []riskInterventionFinding, truncatedKinds map[string]bool, now time.Time) (RiskInterventionScanResult, error) {
	result := RiskInterventionScanResult{ProjectID: projectID, DryRun: true, GeneratedAt: now, Findings: []RiskIntervention{}, RecoveredItems: []RiskIntervention{}}
	rows, err := riskInterventionActiveRowsQuery(ctx, s.pool, projectID)
	if err != nil {
		return result, err
	}
	active := riskInterventionExistingMap(rows)
	seen := make(map[string]bool, len(findings))
	for _, finding := range findings {
		seen[finding.Fingerprint] = true
		if entry, ok := active[finding.Fingerprint]; ok {
			ev := entry.Evidence
			riskInterventionRefreshEvidence(&ev, finding, now)
			row := entry.Row
			row.Severity = riskInterventionAlertSeverity(ev.Severity)
			row.Title = riskInterventionTitle(finding)
			row.Description = riskInterventionDescription(ev)
			result.Findings = append(result.Findings, riskInterventionResponse(row, ev))
			result.Updated++
		} else {
			ev := riskInterventionNewEvidence(finding, now)
			row := riskInterventionNewRow(projectID, finding, ev, now)
			result.Findings = append(result.Findings, riskInterventionResponse(row, ev))
			result.Created++
		}
	}
	for fingerprint, entry := range active {
		if seen[fingerprint] || truncatedKinds[entry.Evidence.Kind] {
			continue
		}
		ev := entry.Evidence
		ev.State = "recovered"
		ev.RecoveredAt = &now
		ev.Outcome = riskInterventionOutcome(ev)
		row := entry.Row
		row.Status = "resolved"
		result.RecoveredItems = append(result.RecoveredItems, riskInterventionResponse(row, ev))
		result.Recovered++
	}
	cfg, err := riskInterventionConfigQuery(ctx, s.pool, projectID)
	if err != nil {
		return result, err
	}
	result.AutoScan = cfg
	return result, nil
}

func riskInterventionEnablerPrincipal(ctx context.Context, q authz.Querier, projectID string, cfg RiskInterventionAutoScanConfig) (authz.Principal, bool, error) {
	if cfg.UpdatedBy == nil || strings.TrimSpace(*cfg.UpdatedBy) == "" {
		return authz.Principal{}, false, nil
	}
	var active bool
	var role string
	err := q.QueryRow(ctx, `SELECT is_active, role FROM users WHERE id=$1::uuid`, *cfg.UpdatedBy).Scan(&active, &role)
	if errors.Is(err, pgx.ErrNoRows) || !active {
		return authz.Principal{}, false, nil
	}
	if err != nil {
		return authz.Principal{}, false, err
	}
	p := authz.Principal{UserID: *cfg.UpdatedBy, IsAdmin: role == "admin"}
	if err := authz.EnsureProjectPermission(ctx, q, p, &projectID, authz.ResourceProjects, authz.ActionEdit); err != nil {
		if errors.Is(err, authz.ErrPermissionDenied) || errors.Is(err, authz.ErrNotProjectMember) || errors.Is(err, authz.ErrProjectNotFound) {
			return authz.Principal{}, false, nil
		}
		return authz.Principal{}, false, err
	}
	return p, true, nil
}

// ScanRiskInterventions runs one FlowDiagnosis-backed intervention scan for a
// project. It requires project edit permission, serializes concurrent scans,
// deduplicates active findings, tracks recovery, and writes only in-app
// notifications. With DryRun set it performs no writes at all.
func (s *Store) ScanRiskInterventions(ctx context.Context, p authz.Principal, projectID string, opts RiskInterventionScanOptions) (RiskInterventionScanResult, error) {
	result, _, err := s.scanRiskInterventions(ctx, p, projectID, opts, false)
	return result, err
}

// scanRiskInterventions applies one scan transaction; scheduled scans recheck
// config enablement, due time and enabler permission under the project lock.
func (s *Store) scanRiskInterventions(ctx context.Context, p authz.Principal, projectID string, opts RiskInterventionScanOptions, scheduled bool) (RiskInterventionScanResult, bool, error) {
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, &projectID, authz.ResourceProjects, authz.ActionEdit); err != nil {
		return RiskInterventionScanResult{}, false, err
	}
	if err := riskInterventionValidateOptions(opts); err != nil {
		return RiskInterventionScanResult{}, false, err
	}
	now := opts.Now.UTC()
	if now.IsZero() || opts.Now.IsZero() {
		now = time.Now().UTC()
	}
	diagnosis, err := s.FlowDiagnosis(ctx, p, projectID)
	if err != nil {
		return RiskInterventionScanResult{}, false, err
	}
	findings := riskInterventionFindings(diagnosis)
	truncatedKinds := riskInterventionTruncatedKinds(diagnosis)
	if opts.DryRun {
		result, err := riskInterventionPlanDryRun(ctx, s, projectID, findings, truncatedKinds, now)
		return result, false, err
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return RiskInterventionScanResult{}, false, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	if err := riskInterventionLockProject(ctx, tx, projectID); err != nil {
		return RiskInterventionScanResult{}, false, err
	}
	if scheduled {
		cfg, err := riskInterventionConfigQuery(ctx, tx, projectID)
		if err != nil {
			return RiskInterventionScanResult{}, false, err
		}
		if !cfg.Enabled || !riskInterventionDue(cfg, now) {
			return RiskInterventionScanResult{ProjectID: projectID, GeneratedAt: now}, true, nil
		}
		enabler, ok, err := riskInterventionEnablerPrincipal(ctx, tx, projectID, cfg)
		if err != nil {
			return RiskInterventionScanResult{}, false, err
		}
		if !ok || enabler.UserID != p.UserID {
			return RiskInterventionScanResult{ProjectID: projectID, GeneratedAt: now}, true, nil
		}
	}
	rows, err := riskInterventionActiveRowsQuery(ctx, tx, projectID)
	if err != nil {
		return RiskInterventionScanResult{}, false, err
	}
	result, err := riskInterventionScanApply(ctx, tx, p, projectID, findings, rows, truncatedKinds, now, opts)
	if err != nil {
		return RiskInterventionScanResult{}, false, err
	}
	if err := tx.Commit(ctx); err != nil {
		return RiskInterventionScanResult{}, false, err
	}
	return result, false, nil
}

// RunScheduledRiskInterventions is the scheduler integration entry point. It
// scans only projects whose explicit risk_intervention auto-scan config is
// enabled and whose interval is due, ordered by due time so no project starves.
func (s *Store) RunScheduledRiskInterventions(ctx context.Context, now time.Time) (RiskInterventionScheduleResult, error) {
	now = now.UTC()
	out := RiskInterventionScheduleResult{CheckedAt: now, Results: []RiskInterventionScanResult{}}
	rows, err := s.pool.Query(ctx, `SELECT id::text,ai_settings FROM projects WHERE ai_settings->'risk_intervention'->>'enabled'='true'`)
	if err != nil {
		return out, err
	}
	type scheduledProject struct {
		id  string
		cfg RiskInterventionAutoScanConfig
	}
	projects := []scheduledProject{}
	for rows.Next() {
		var id string
		var raw []byte
		if err := rows.Scan(&id, &raw); err != nil {
			rows.Close()
			return out, err
		}
		projects = append(projects, scheduledProject{id: id, cfg: riskInterventionConfigFromBytes(raw)})
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return out, err
	}
	rows.Close()
	sort.Slice(projects, func(i, j int) bool {
		left, right := projects[i].cfg.LastScanAt, projects[j].cfg.LastScanAt
		if left == nil && right != nil {
			return true
		}
		if left != nil && right == nil {
			return false
		}
		if left != nil && right != nil && !left.Equal(*right) {
			return left.Before(*right)
		}
		return projects[i].id < projects[j].id
	})
	for _, project := range projects {
		if !riskInterventionDue(project.cfg, now) {
			out.SkippedProjects++
			continue
		}
		p, ok, err := riskInterventionEnablerPrincipal(ctx, s.pool, project.id, project.cfg)
		if err != nil || !ok {
			out.SkippedProjects++
			continue
		}
		result, skipped, err := s.scanRiskInterventions(ctx, p, project.id, RiskInterventionScanOptions{Now: now}, true)
		if err != nil || skipped {
			out.SkippedProjects++
			continue
		}
		out.ScannedProjects++
		out.Results = append(out.Results, result)
	}
	return out, nil
}

func riskInterventionRowByID(ctx context.Context, tx pgx.Tx, projectID, riskID string) (riskInterventionRow, riskInterventionEvidence, error) {
	var row riskInterventionRow
	err := tx.QueryRow(ctx, `SELECT id::text,project_id::text,risk_type,severity,title,description,status,evidence,created_at,updated_at FROM risk_alerts WHERE id=$1::uuid AND project_id=$2::uuid AND risk_type LIKE 'flow_intervention_%' FOR UPDATE`, riskID, projectID).Scan(&row.ID, &row.ProjectID, &row.RiskType, &row.Severity, &row.Title, &row.Description, &row.Status, &row.Evidence, &row.CreatedAt, &row.UpdatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return row, riskInterventionEvidence{}, RuleError{Status: 404, Detail: "风险干预记录不存在"}
	}
	if err != nil {
		return row, riskInterventionEvidence{}, err
	}
	ev, err := riskInterventionParseEvidence(row.Evidence)
	if err != nil {
		return row, riskInterventionEvidence{}, RuleError{Status: 422, Detail: "风险干预证据无法解析"}
	}
	return row, ev, nil
}

func riskInterventionRetrospectiveText(input RiskInterventionRetrospectiveInput, ev riskInterventionEvidence) (string, string) {
	title := strings.TrimSpace(input.Title)
	if title == "" {
		title = "复盘：" + FlowDiagnosisKindLabel(ev.Kind) + " - " + ev.WorkItemTitle
	}
	title = riskInterventionTruncate(title, 500)
	description := strings.TrimSpace(input.Description)
	if description == "" {
		description = fmt.Sprintf("由风险干预记录触发的一次复盘事项。\n诊断维度：%s\n来源事项：%s（%s）\n原因：%s",
			FlowDiagnosisKindLabel(ev.Kind), ev.WorkItemTitle, ev.WorkItemID, riskInterventionDescription(ev))
	}
	return title, description
}

// CreateRiskInterventionRetrospective creates and binds exactly one
// retrospective work item for an intervention. Repeated calls return the same
// bound item. It requires project edit and work item create permissions.
func (s *Store) CreateRiskInterventionRetrospective(ctx context.Context, p authz.Principal, projectID, riskID string, input RiskInterventionRetrospectiveInput) (RiskInterventionRetrospectiveResult, error) {
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, &projectID, authz.ResourceProjects, authz.ActionEdit); err != nil {
		return RiskInterventionRetrospectiveResult{}, err
	}
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, &projectID, authz.ResourceWorkItems, authz.ActionCreate); err != nil {
		return RiskInterventionRetrospectiveResult{}, err
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return RiskInterventionRetrospectiveResult{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	if err := riskInterventionLockProject(ctx, tx, projectID); err != nil {
		return RiskInterventionRetrospectiveResult{}, err
	}
	row, ev, err := riskInterventionRowByID(ctx, tx, projectID, riskID)
	if err != nil {
		return RiskInterventionRetrospectiveResult{}, err
	}
	if ev.RetrospectiveWorkItemID != nil && *ev.RetrospectiveWorkItemID != "" {
		result := RiskInterventionRetrospectiveResult{RiskID: row.ID, WorkItemID: *ev.RetrospectiveWorkItemID, Created: false, Intervention: riskInterventionResponse(row, ev)}
		return result, tx.Commit(ctx)
	}
	title, description := riskInterventionRetrospectiveText(input, ev)
	source := "risk_intervention:" + row.ID
	item, err := s.CreateWorkItemTx(ctx, tx, p.UserID, p.IsAdmin, WorkItemCreate{
		Entrypoint:    "risk_intervention",
		Title:         title,
		Description:   &description,
		Type:          "task",
		Status:        "needs_triage",
		Priority:      "high",
		ProjectID:     &projectID,
		SourceSummary: &source,
	})
	if err != nil {
		return RiskInterventionRetrospectiveResult{}, err
	}
	now := time.Now().UTC()
	ev.RetrospectiveWorkItemID = &item.ID
	ev.RetrospectiveCreatedAt = &now
	encoded, err := riskInterventionEncodeEvidence(ev)
	if err != nil {
		return RiskInterventionRetrospectiveResult{}, err
	}
	row.Evidence = encoded
	row.UpdatedAt = now
	if _, err := tx.Exec(ctx, `UPDATE risk_alerts SET evidence=$2,updated_at=$3 WHERE id=$1::uuid`, row.ID, encoded, now); err != nil {
		return RiskInterventionRetrospectiveResult{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return RiskInterventionRetrospectiveResult{}, err
	}
	return RiskInterventionRetrospectiveResult{RiskID: row.ID, WorkItemID: item.ID, Created: true, Intervention: riskInterventionResponse(row, ev)}, nil
}
