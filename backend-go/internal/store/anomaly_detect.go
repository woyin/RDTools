package store

import (
	"context"
	"encoding/json"
	"fmt"
	"math"
	"sort"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// Anomaly is one detected metric anomaly before it is persisted to metric_anomalies.
type Anomaly struct {
	Type          string         `json:"type"`
	Severity      string         `json:"severity"`
	Message       string         `json:"message"`
	MetricValue   float64        `json:"metric_value"`
	ExpectedRange map[string]any `json:"expected_range"`
	Evidence      map[string]any `json:"evidence"`
	DedupeKey     string         `json:"dedupe_key"`
	DetectedAt    time.Time      `json:"detected_at"`
}

// AnomalyThresholds maps an anomaly type to its project-level threshold override.
type AnomalyThresholds map[string]map[string]any

// DefaultAnomalyThresholds mirrors the historical hard-coded rules: 2 sigma,
// -30% throughput, one over-limit status, more than five stuck items, +50% defects.
func DefaultAnomalyThresholds() AnomalyThresholds {
	return AnomalyThresholds{
		"cycle_time_spike":   {"sigma": 2.0},
		"throughput_drop":    {"pct": -30.0},
		"wip_overload":       {"over_limit_count": 1.0},
		"bottleneck_buildup": {"max_stuck": 5.0},
		"defect_spike":       {"pct": 50.0},
	}
}

// anomalyTypes lists the supported anomaly types in a stable order.
func anomalyTypes() []string {
	return []string{"cycle_time_spike", "throughput_drop", "wip_overload", "bottleneck_buildup", "defect_spike"}
}

// anomalyThresholdRule describes the single configurable field for one anomaly
// type together with its legal numeric range. Keeping the field name and range
// here makes unknown fields and out-of-range values fail fast instead of being
// stored and silently ignored by the detector.
type anomalyThresholdRule struct {
	Field        string
	Min          float64
	Max          float64
	MinInclusive bool
	MaxInclusive bool
	Integer      bool
}

var anomalyThresholdRules = map[string]anomalyThresholdRule{
	"cycle_time_spike":   {Field: "sigma", Min: 0, Max: 10},
	"throughput_drop":    {Field: "pct", Min: -100, Max: 0, MinInclusive: true},
	"wip_overload":       {Field: "over_limit_count", Min: 1, Max: 100, MinInclusive: true, MaxInclusive: true, Integer: true},
	"bottleneck_buildup": {Field: "max_stuck", Min: 0, Max: 1000, MinInclusive: true, MaxInclusive: true, Integer: true},
	"defect_spike":       {Field: "pct", Min: 0, Max: 1000, MinInclusive: true, MaxInclusive: true},
}

// rangeText renders the legal range for error messages, e.g. "(0, 10]".
func (r anomalyThresholdRule) rangeText() string {
	open, close := "(", ")"
	if r.MinInclusive {
		open = "["
	}
	if r.MaxInclusive {
		close = "]"
	}
	return fmt.Sprintf("%s%g, %g%s", open, r.Min, r.Max, close)
}

// numericThreshold converts a decoded JSON value to float64, rejecting
// non-numeric, NaN and infinite values.
func numericThreshold(value any) (float64, bool) {
	var out float64
	switch v := value.(type) {
	case float64:
		out = v
	case float32:
		out = float64(v)
	case int:
		out = float64(v)
	case int64:
		out = float64(v)
	case json.Number:
		parsed, err := v.Float64()
		if err != nil {
			return 0, false
		}
		out = parsed
	default:
		return 0, false
	}
	if math.IsNaN(out) || math.IsInf(out, 0) {
		return 0, false
	}
	return out, true
}

// ValidateAnomalyThresholds rejects unknown anomaly types, unknown or missing
// fields inside a type and values outside the documented legal range.
func ValidateAnomalyThresholds(thresholds AnomalyThresholds) error {
	for kind, values := range thresholds {
		rule, ok := anomalyThresholdRules[kind]
		if !ok {
			return RuleError{Status: 422, Detail: "未知的异常类型: " + kind}
		}
		for field := range values {
			if field != rule.Field {
				return RuleError{Status: 422, Detail: fmt.Sprintf("异常类型 %s 不支持字段 %s（仅支持 %s）", kind, field, rule.Field)}
			}
		}
		raw, present := values[rule.Field]
		if !present {
			return RuleError{Status: 422, Detail: fmt.Sprintf("异常类型 %s 缺少字段 %s", kind, rule.Field)}
		}
		num, ok := numericThreshold(raw)
		if !ok {
			return RuleError{Status: 422, Detail: fmt.Sprintf("异常类型 %s 字段 %s 必须为数字", kind, rule.Field)}
		}
		if rule.Integer && num != math.Trunc(num) {
			return RuleError{Status: 422, Detail: fmt.Sprintf("异常类型 %s 字段 %s 必须为整数", kind, rule.Field)}
		}
		belowMin := num < rule.Min || (!rule.MinInclusive && num == rule.Min)
		aboveMax := num > rule.Max || (!rule.MaxInclusive && num == rule.Max)
		if belowMin || aboveMax {
			return RuleError{Status: 422, Detail: fmt.Sprintf("异常类型 %s 字段 %s 超出合法范围 %s", kind, rule.Field, rule.rangeText())}
		}
	}
	return nil
}

// thresholdNumber reads one numeric threshold, falling back to the supplied default.
func thresholdNumber(values map[string]any, key string, fallback float64) float64 {
	if values == nil {
		return fallback
	}
	switch v := values[key].(type) {
	case float64:
		return v
	case float32:
		return float64(v)
	case int:
		return float64(v)
	case int64:
		return float64(v)
	case json.Number:
		if parsed, err := v.Float64(); err == nil {
			return parsed
		}
	}
	return fallback
}

// anomalyThresholdsQuerier merges stored project overrides over the defaults.
func anomalyThresholdsQuerier(ctx context.Context, q Querier, projectID string) (AnomalyThresholds, error) {
	merged := DefaultAnomalyThresholds()
	rows, err := q.Query(ctx, `SELECT type, threshold FROM anomaly_thresholds WHERE project_id=$1::uuid`, projectID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var kind string
		var raw []byte
		if err := rows.Scan(&kind, &raw); err != nil {
			return nil, err
		}
		stored := map[string]any{}
		if json.Unmarshal(raw, &stored) != nil || stored == nil {
			continue
		}
		base := merged[kind]
		if base == nil {
			base = map[string]any{}
		}
		for key, value := range stored {
			base[key] = value
		}
		merged[kind] = base
	}
	return merged, rows.Err()
}

// cycleTimesQuerier returns cycle time in hours for the supplied items using q.
func cycleTimesQuerier(ctx context.Context, q Querier, ids []string) (map[string]float64, error) {
	out := map[string]float64{}
	if len(ids) == 0 {
		return out, nil
	}
	rows, err := q.Query(ctx, `SELECT entity_id, changes, created_at FROM audit_logs WHERE entity_id = ANY($1::text[]) AND entity_type='work_item' AND action='status_changed' ORDER BY entity_id, created_at`, ids)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	type span struct{ started, completed *time.Time }
	spans := map[string]*span{}
	for rows.Next() {
		var id string
		var raw []byte
		var stamp time.Time
		if err := rows.Scan(&id, &raw, &stamp); err != nil {
			return nil, err
		}
		item := spans[id]
		if item == nil {
			item = &span{}
			spans[id] = item
		}
		switch statusChange(raw) {
		case "in_progress":
			if item.started == nil {
				v := stamp
				item.started = &v
			}
		case "done", "closed":
			v := stamp
			item.completed = &v
		}
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	for id, item := range spans {
		if item.started != nil && item.completed != nil {
			out[id] = item.completed.Sub(*item.started).Hours()
		}
	}
	return out, nil
}

// cyclePoint is one daily p50 cycle-time sample.
type cyclePoint struct {
	Date string  `json:"date"`
	P50  float64 `json:"p50"`
}

// anomalyInputs carries every metric snapshot the anomaly rules evaluate.
type anomalyInputs struct {
	cycleDaily         []cyclePoint
	throughputCurrent  int
	throughputPrevious int
	wip                map[string]int
	wipLimits          map[string]int
	stuckItems         []map[string]any
	bugsCurrent        int
	bugsPrevious       int
	bugIDs             []string
}

// anomalyInputs collects project metrics for the last 30 days without an authz check.
func (s *Store) anomalyInputs(ctx context.Context, q Querier, projectID string, now time.Time) (anomalyInputs, error) {
	in := anomalyInputs{
		wip:       map[string]int{},
		wipLimits: map[string]int{"needs_triage": 20, "needs_review": 15, "ready_for_planning": 20, "in_progress": 10, "needs_validation": 8},
	}
	cutoff := now.AddDate(0, 0, -30)
	rows, err := q.Query(ctx, `SELECT id::text, updated_at FROM work_items WHERE project_id=$1::uuid AND status IN('done','closed') AND updated_at >= $2 ORDER BY updated_at`, projectID, cutoff)
	if err != nil {
		return in, err
	}
	ids := []string{}
	stamps := map[string]time.Time{}
	for rows.Next() {
		var id string
		var stamp time.Time
		if err := rows.Scan(&id, &stamp); err != nil {
			rows.Close()
			return in, err
		}
		ids = append(ids, id)
		stamps[id] = stamp
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return in, err
	}
	times, err := cycleTimesQuerier(ctx, q, ids)
	if err != nil {
		return in, err
	}
	daily := map[string][]float64{}
	for _, id := range ids {
		hours, ok := times[id]
		if !ok {
			continue
		}
		day := stamps[id].Format("2006-01-02")
		daily[day] = append(daily[day], hours)
	}
	dates := make([]string, 0, len(daily))
	for date := range daily {
		dates = append(dates, date)
	}
	sort.Strings(dates)
	for _, date := range dates {
		point := metricsSummary(daily[date])
		p50, ok := point["p50"].(float64)
		if !ok {
			continue
		}
		in.cycleDaily = append(in.cycleDaily, cyclePoint{Date: date, P50: p50})
	}
	if err := q.QueryRow(ctx, `SELECT count(*) FILTER(WHERE updated_at >= $2),count(*) FILTER(WHERE updated_at >= $3 AND updated_at < $2) FROM work_items WHERE project_id=$1::uuid AND status IN('done','closed') AND updated_at >= $3`, projectID, cutoff, cutoff.AddDate(0, 0, -30)).Scan(&in.throughputCurrent, &in.throughputPrevious); err != nil {
		return in, err
	}
	rows, err = q.Query(ctx, `SELECT status,count(*) FROM work_items WHERE project_id=$1::uuid GROUP BY status`, projectID)
	if err != nil {
		return in, err
	}
	for rows.Next() {
		var status string
		var n int
		if err := rows.Scan(&status, &n); err != nil {
			rows.Close()
			return in, err
		}
		in.wip[status] = n
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return in, err
	}
	rows, err = q.Query(ctx, `SELECT id::text,title,status,updated_at FROM work_items WHERE project_id=$1::uuid AND status NOT IN('done','closed') AND updated_at < $2 ORDER BY updated_at`, projectID, now.AddDate(0, 0, -7))
	if err != nil {
		return in, err
	}
	for rows.Next() {
		var id, title, status string
		var updated time.Time
		if err := rows.Scan(&id, &title, &status, &updated); err != nil {
			rows.Close()
			return in, err
		}
		in.stuckItems = append(in.stuckItems, map[string]any{"id": id, "title": title, "status": status, "waiting_days": int(now.Sub(updated).Hours() / 24)})
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return in, err
	}
	if err := q.QueryRow(ctx, `SELECT count(*) FILTER(WHERE created_at >= $2),count(*) FILTER(WHERE created_at < $2) FROM work_items WHERE project_id=$1::uuid AND type='bug' AND created_at >= $3`, projectID, cutoff, cutoff.AddDate(0, 0, -30)).Scan(&in.bugsCurrent, &in.bugsPrevious); err != nil {
		return in, err
	}
	rows, err = q.Query(ctx, `SELECT id::text FROM work_items WHERE project_id=$1::uuid AND type='bug' AND created_at >= $2 ORDER BY created_at DESC LIMIT 20`, projectID, cutoff)
	if err != nil {
		return in, err
	}
	for rows.Next() {
		var id string
		if err := rows.Scan(&id); err != nil {
			rows.Close()
			return in, err
		}
		in.bugIDs = append(in.bugIDs, id)
	}
	err = rows.Err()
	rows.Close()
	return in, err
}

// detectAnomalies evaluates the configurable rules against one project snapshot.
func detectAnomalies(ctx context.Context, q Querier, projectID string, now time.Time) ([]Anomaly, error) {
	thresholds, err := anomalyThresholdsQuerier(ctx, q, projectID)
	if err != nil {
		return nil, err
	}
	in, err := (&Store{}).anomalyInputs(ctx, q, projectID, now)
	if err != nil {
		return nil, err
	}
	day := now.UTC().Format("2006-01-02")
	dedupe := func(kind string) string { return kind + ":" + day }
	out := []Anomaly{}
	if len(in.cycleDaily) >= 5 {
		values := make([]float64, 0, len(in.cycleDaily))
		for _, point := range in.cycleDaily {
			values = append(values, point.P50)
		}
		mean := 0.0
		for _, v := range values {
			mean += v
		}
		mean /= float64(len(values))
		variance := 0.0
		for _, v := range values {
			variance += (v - mean) * (v - mean)
		}
		sd := math.Sqrt(variance / float64(len(values)-1))
		latest := values[len(values)-1]
		sigma := thresholdNumber(thresholds["cycle_time_spike"], "sigma", 2)
		if sd > 0 && math.Abs(latest-mean) > sigma*sd {
			severity := "info"
			if latest > mean {
				severity = "high"
			}
			out = append(out, Anomaly{
				Type:        "cycle_time_spike",
				Severity:    severity,
				Message:     fmt.Sprintf("Cycle time 异常: 最新 %.1fh, 均值 %.1fh (±%.1f)", latest, mean, sigma*sd),
				MetricValue: latest,
				ExpectedRange: map[string]any{
					"min":   math.Round((mean-sigma*sd)*100) / 100,
					"max":   math.Round((mean+sigma*sd)*100) / 100,
					"mean":  math.Round(mean*100) / 100,
					"sigma": sigma,
				},
				Evidence:   map[string]any{"daily": in.cycleDaily, "latest": latest, "sample_count": len(values)},
				DedupeKey:  dedupe("cycle_time_spike"),
				DetectedAt: now,
			})
		}
	}
	trend := 0.0
	if in.throughputPrevious > 0 {
		trend = float64(in.throughputCurrent-in.throughputPrevious) / float64(in.throughputPrevious) * 100
	} else if in.throughputCurrent > 0 {
		trend = 100
	}
	trend = math.Round(trend*10) / 10
	if trend < thresholdNumber(thresholds["throughput_drop"], "pct", -30) {
		out = append(out, Anomaly{
			Type:          "throughput_drop",
			Severity:      "medium",
			Message:       fmt.Sprintf("吞吐量下降 %v%%: 本期 %d vs 上期 %d", math.Abs(trend), in.throughputCurrent, in.throughputPrevious),
			MetricValue:   float64(in.throughputCurrent),
			ExpectedRange: map[string]any{"trend_pct_min": thresholdNumber(thresholds["throughput_drop"], "pct", -30)},
			Evidence:      map[string]any{"current_count": in.throughputCurrent, "previous_count": in.throughputPrevious, "trend_pct": trend, "period_days": 30},
			DedupeKey:     dedupe("throughput_drop"),
			DetectedAt:    now,
		})
	}
	over := []map[string]any{}
	statuses := make([]string, 0, len(in.wip))
	for status := range in.wip {
		statuses = append(statuses, status)
	}
	sort.Strings(statuses)
	for _, status := range statuses {
		limit := in.wipLimits[status]
		if limit > 0 && in.wip[status] > limit {
			over = append(over, map[string]any{"status": status, "count": in.wip[status], "wip_limit": limit})
		}
	}
	if len(over) > 0 && float64(len(over)) >= thresholdNumber(thresholds["wip_overload"], "over_limit_count", 1) {
		out = append(out, Anomaly{
			Type:          "wip_overload",
			Severity:      "medium",
			Message:       fmt.Sprintf("WIP 超限: %d 个状态超限", len(over)),
			MetricValue:   float64(len(over)),
			ExpectedRange: map[string]any{"over_limit_count": thresholdNumber(thresholds["wip_overload"], "over_limit_count", 1)},
			Evidence:      map[string]any{"statuses": over},
			DedupeKey:     dedupe("wip_overload"),
			DetectedAt:    now,
		})
	}
	if float64(len(in.stuckItems)) > thresholdNumber(thresholds["bottleneck_buildup"], "max_stuck", 5) {
		ids := make([]string, 0, len(in.stuckItems))
		details := in.stuckItems
		if len(details) > 20 {
			details = details[:20]
		}
		for _, item := range details {
			ids = append(ids, item["id"].(string))
		}
		out = append(out, Anomaly{
			Type:          "bottleneck_buildup",
			Severity:      "high",
			Message:       fmt.Sprintf("瓶颈堆积: %d 个工作项停滞超过 7 天", len(in.stuckItems)),
			MetricValue:   float64(len(in.stuckItems)),
			ExpectedRange: map[string]any{"max_stuck": thresholdNumber(thresholds["bottleneck_buildup"], "max_stuck", 5)},
			Evidence:      map[string]any{"total_stuck": len(in.stuckItems), "work_item_ids": ids, "items": details},
			DedupeKey:     dedupe("bottleneck_buildup"),
			DetectedAt:    now,
		})
	}
	defectTrend := 0.0
	if in.bugsPrevious > 0 {
		defectTrend = math.Round(float64(in.bugsCurrent-in.bugsPrevious)/float64(in.bugsPrevious)*1000) / 10
	} else if in.bugsCurrent > 0 {
		defectTrend = 100
	}
	if defectTrend > thresholdNumber(thresholds["defect_spike"], "pct", 50) {
		out = append(out, Anomaly{
			Type:          "defect_spike",
			Severity:      "high",
			Message:       fmt.Sprintf("缺陷密度激增 %v%%: 本期 %d vs 上期 %d", defectTrend, in.bugsCurrent, in.bugsPrevious),
			MetricValue:   float64(in.bugsCurrent),
			ExpectedRange: map[string]any{"trend_pct_max": thresholdNumber(thresholds["defect_spike"], "pct", 50)},
			Evidence:      map[string]any{"current_count": in.bugsCurrent, "previous_count": in.bugsPrevious, "trend_pct": defectTrend, "work_item_ids": in.bugIDs, "period_days": 30},
			DedupeKey:     dedupe("defect_spike"),
			DetectedAt:    now,
		})
	}
	return out, nil
}

// DetectProjectAnomalies evaluates the configurable anomaly rules for one project
// without persisting anything. It performs no permission check and is intended
// for the scheduler, background scans and the HTTP layer after authorization.
func (s *Store) DetectProjectAnomalies(ctx context.Context, projectID string) ([]Anomaly, error) {
	return detectAnomalies(ctx, s.pool, projectID, time.Now().UTC())
}

// ScanProjectAnomaliesTx detects and persists anomalies inside the caller's
// transaction. The stable (project_id, dedupe_key) key keeps repeated scans
// idempotent: an existing row is refreshed in place, so acknowledged or
// dismissed decisions and the recorded ai_status survive a rescan.
func (s *Store) ScanProjectAnomaliesTx(ctx context.Context, tx pgx.Tx, projectID string) (int, error) {
	now := time.Now().UTC()
	anomalies, err := detectAnomalies(ctx, tx, projectID, now)
	if err != nil {
		return 0, err
	}
	for _, a := range anomalies {
		expected, err := json.Marshal(a.ExpectedRange)
		if err != nil {
			return 0, err
		}
		evidence, err := json.Marshal(a.Evidence)
		if err != nil {
			return 0, err
		}
		if _, err := tx.Exec(ctx, `INSERT INTO metric_anomalies(id,project_id,type,severity,metric_value,expected_range,evidence,ai_status,ai_analysis,dedupe_key,detected_at,created_at) VALUES(gen_random_uuid(),$1::uuid,$2,$3,$4,$5::jsonb,$6::jsonb,'unavailable','',$7,$8,now()) ON CONFLICT(project_id,dedupe_key) DO UPDATE SET severity=EXCLUDED.severity,metric_value=EXCLUDED.metric_value,expected_range=EXCLUDED.expected_range,evidence=EXCLUDED.evidence,detected_at=EXCLUDED.detected_at`, projectID, a.Type, a.Severity, a.MetricValue, string(expected), string(evidence), a.DedupeKey, now); err != nil {
			return 0, err
		}
	}
	return len(anomalies), nil
}

// ScanProjectAnomalies runs the scan in its own transaction and returns the
// number of anomalies detected (created or refreshed).
func (s *Store) ScanProjectAnomalies(ctx context.Context, projectID string) (int, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return 0, err
	}
	defer tx.Rollback(ctx)
	count, err := s.ScanProjectAnomaliesTx(ctx, tx, projectID)
	if err != nil {
		return 0, err
	}
	return count, tx.Commit(ctx)
}

// anomalySelect is the shared projection for persisted anomaly rows.
const anomalySelect = `SELECT id::text,project_id::text,type,severity,metric_value,expected_range,evidence,ai_status,ai_analysis,dedupe_key,detected_at,acknowledged_at,dismissed_at FROM metric_anomalies`

// scanAnomaly reads one persisted anomaly row.
func scanAnomaly(scan func(...any) error) (map[string]any, error) {
	var id, project, kind, severity, aiStatus, aiAnalysis, dedupe string
	var value float64
	var expected, evidence []byte
	var detected time.Time
	var ackAt, dismissAt *time.Time
	if err := scan(&id, &project, &kind, &severity, &value, &expected, &evidence, &aiStatus, &aiAnalysis, &dedupe, &detected, &ackAt, &dismissAt); err != nil {
		return nil, err
	}
	rangeOut := map[string]any{}
	_ = json.Unmarshal(expected, &rangeOut)
	evidenceOut := map[string]any{}
	_ = json.Unmarshal(evidence, &evidenceOut)
	return map[string]any{
		"id": id, "project_id": project, "type": kind, "severity": severity,
		"metric_value": value, "expected_range": rangeOut, "evidence": evidenceOut,
		"ai_status": aiStatus, "ai_analysis": aiAnalysis, "dedupe_key": dedupe,
		"detected_at":     detected.UTC().Format(time.RFC3339Nano),
		"acknowledged_at": nullableTimestamp(ackAt), "dismissed_at": nullableTimestamp(dismissAt),
	}, nil
}

// nullableTimestamp renders an optional timestamp the same way the API does.
func nullableTimestamp(value *time.Time) any {
	if value == nil {
		return nil
	}
	return value.UTC().Format(time.RFC3339Nano)
}

// ProjectAnomalies lists persisted anomalies for a project the caller can view.
func (s *Store) ProjectAnomalies(ctx context.Context, p authz.Principal, projectID string, days int, kind string, includeDismissed bool) ([]map[string]any, error) {
	if err := authz.EnsureProjectPermission(ctx, s, p, &projectID, authz.ResourceAnalytics, authz.ActionView); err != nil {
		return nil, err
	}
	if err := s.ensureOrgProject(ctx, p, projectID); err != nil {
		return nil, err
	}
	rows, err := s.pool.Query(ctx, anomalySelect+` WHERE project_id=$1::uuid AND detected_at >= now()-($2||' days')::interval AND ($3='' OR type=$3) AND ($4 OR dismissed_at IS NULL) ORDER BY detected_at DESC,id DESC LIMIT 200`, projectID, fmt.Sprint(days), kind, includeDismissed)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []map[string]any{}
	for rows.Next() {
		item, err := scanAnomaly(rows.Scan)
		if err != nil {
			return nil, err
		}
		out = append(out, item)
	}
	return out, rows.Err()
}

// SetAnomalyDecision acknowledges or dismisses one anomaly for an authorized caller.
func (s *Store) SetAnomalyDecision(ctx context.Context, p authz.Principal, projectID, anomalyID string, dismiss bool) (map[string]any, error) {
	if err := authz.EnsureProjectPermission(ctx, s, p, &projectID, authz.ResourceAnalytics, authz.ActionEdit); err != nil {
		return nil, err
	}
	if err := s.ensureOrgProject(ctx, p, projectID); err != nil {
		return nil, err
	}
	assignment := "acknowledged_by=$2::uuid,acknowledged_at=now()"
	if dismiss {
		assignment = "dismissed_by=$2::uuid,dismissed_at=now()"
	}
	row := s.pool.QueryRow(ctx, `UPDATE metric_anomalies SET `+assignment+` WHERE id=$1::uuid AND project_id=$3::uuid RETURNING id::text,project_id::text,type,severity,metric_value,expected_range,evidence,ai_status,ai_analysis,dedupe_key,detected_at,acknowledged_at,dismissed_at`, anomalyID, p.UserID, projectID)
	item, err := scanAnomaly(row.Scan)
	if err == pgx.ErrNoRows {
		return nil, RuleError{Status: 404, Detail: "异常不存在"}
	}
	if err != nil {
		return nil, err
	}
	return item, nil
}

// AnomalyThresholds returns the merged project thresholds (stored overrides over defaults).
func (s *Store) AnomalyThresholds(ctx context.Context, p authz.Principal, projectID string) (AnomalyThresholds, error) {
	if err := authz.EnsureProjectPermission(ctx, s, p, &projectID, authz.ResourceAnalytics, authz.ActionView); err != nil {
		return nil, err
	}
	if err := s.ensureOrgProject(ctx, p, projectID); err != nil {
		return nil, err
	}
	return anomalyThresholdsQuerier(ctx, s.pool, projectID)
}

// SetAnomalyThresholds stores project-level overrides for the supplied anomaly types.
func (s *Store) SetAnomalyThresholds(ctx context.Context, p authz.Principal, projectID string, thresholds AnomalyThresholds) (AnomalyThresholds, error) {
	if err := authz.EnsureProjectPermission(ctx, s, p, &projectID, authz.ResourceAnalytics, authz.ActionEdit); err != nil {
		return nil, err
	}
	if err := s.ensureOrgProject(ctx, p, projectID); err != nil {
		return nil, err
	}
	if err := ValidateAnomalyThresholds(thresholds); err != nil {
		return nil, err
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	for kind, values := range thresholds {
		raw, err := json.Marshal(values)
		if err != nil {
			return nil, err
		}
		if _, err := tx.Exec(ctx, `INSERT INTO anomaly_thresholds(project_id,type,threshold,updated_by,updated_at) VALUES($1::uuid,$2,$3::jsonb,$4::uuid,now()) ON CONFLICT(project_id,type) DO UPDATE SET threshold=EXCLUDED.threshold,updated_by=EXCLUDED.updated_by,updated_at=now()`, projectID, kind, string(raw), p.UserID); err != nil {
			return nil, err
		}
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, err
	}
	return anomalyThresholdsQuerier(ctx, s.pool, projectID)
}
