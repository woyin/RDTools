package store

import (
	"context"
	"errors"
	"fmt"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"math"
	"time"
)

// MetricPrediction estimates project delivery dates or sprint completion from historical performance.
func (s *Store) MetricPrediction(ctx context.Context, p authz.Principal, id, kind string) (map[string]any, error) {
	now := time.Now().UTC()
	if kind == "delivery-prediction" {
		return s.metricDeliveryPrediction(ctx, p, id, now)
	}
	var project, name string
	var end *time.Time
	err := s.pool.QueryRow(ctx, `SELECT project_id::text,name,end_date FROM sprints WHERE id=$1::uuid`, id).Scan(&project, &name, &end)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, RuleError{Status: 404, Detail: "迭代不存在"}
	}
	if err != nil {
		return nil, err
	}
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, &project, authz.ResourceSprints, authz.ActionView); err != nil {
		return nil, err
	}
	if err := s.ensureOrgProject(ctx, p, project); err != nil {
		return nil, err
	}
	var total, done int
	if err := s.pool.QueryRow(ctx, `SELECT count(*),count(*) FILTER(WHERE w.status IN('done','closed')) FROM sprint_items i JOIN work_items w ON w.id=i.work_item_id WHERE i.sprint_id=$1::uuid`, id).Scan(&total, &done); err != nil {
		return nil, err
	}
	var velocity float64
	if err := s.pool.QueryRow(ctx, `SELECT COALESCE(avg(n),0)::float8 FROM(SELECT (SELECT count(*) FROM sprint_items i JOIN work_items w ON w.id=i.work_item_id WHERE i.sprint_id=s.id AND w.status IN('done','closed')) n FROM sprints s WHERE project_id=$1::uuid AND status='completed' ORDER BY end_date DESC LIMIT 3) recent`, project).Scan(&velocity); err != nil {
		return nil, err
	}
	days := 0
	if end != nil {
		today := time.Date(now.Year(), now.Month(), now.Day(), 0, 0, 0, 0, time.UTC)
		days = int(end.Sub(today).Hours() / 24)
		if days < 0 {
			days = 0
		}
	}
	remaining := total - done
	rate := .5
	if velocity > 0 {
		rate = velocity / 14
	}
	probability := 0.0
	if remaining <= 0 || days <= 0 {
		if done == total {
			probability = 1
		}
	} else {
		probability = math.Min(1, rate/(float64(remaining)/float64(days)))
	}
	var estimated any
	if rate > 0 && remaining > 0 {
		estimated = now.Add(time.Duration(float64(remaining)/rate*24) * time.Hour).Format("2006-01-02")
	} else if end != nil {
		estimated = end.Format("2006-01-02")
	}
	completion := 0.0
	if total > 0 {
		completion = float64(done) / float64(total)
	}
	risks := []string{}
	if probability < .5 {
		risks = append(risks, "完成概率低于 50%，建议缩减范围或增加资源")
	}
	if days <= 2 && remaining > 3 {
		risks = append(risks, "剩余时间不足，大量工作项待完成")
	}
	if completion < .3 && days < 7 {
		risks = append(risks, "Sprint 过半但完成率不足 30%")
	}
	return map[string]any{"sprint_id": id, "sprint_name": name, "total_items": total, "completed_items": done, "remaining_items": remaining, "days_remaining": days, "completion_probability": math.Round(probability*100) / 100, "estimated_completion_date": estimated, "historical_velocity": math.Round(velocity*10) / 10, "risk_factors": risks, "ai_recommendations": nil}, nil
}

// MetricAnomalies identifies unusual values in project metrics.
func (s *Store) MetricAnomalies(ctx context.Context, p authz.Principal, id string) (map[string]any, error) {
	cycle, err := s.MetricTimeStats(ctx, p, id, "cycle-time", 30)
	if err != nil {
		return nil, err
	}
	tp, err := s.MetricThroughput(ctx, p, id, 30)
	if err != nil {
		return nil, err
	}
	wip, err := s.MetricWIP(ctx, p, id)
	if err != nil {
		return nil, err
	}
	bottlenecks, err := s.MetricBottlenecks(ctx, p, id)
	if err != nil {
		return nil, err
	}
	quality, err := s.MetricQuality(ctx, p, id, 30)
	if err != nil {
		return nil, err
	}
	anomalies := []map[string]any{}
	daily := []float64{}
	for _, point := range cycle["daily"].([]map[string]any) {
		if v, ok := point["p50"].(float64); ok && v != 0 {
			daily = append(daily, v)
		}
	}
	if len(daily) >= 5 {
		mean := 0.0
		for _, v := range daily {
			mean += v
		}
		mean /= float64(len(daily))
		variance := 0.0
		for _, v := range daily {
			variance += (v - mean) * (v - mean)
		}
		sd := math.Sqrt(variance / float64(len(daily)-1))
		latest := daily[len(daily)-1]
		if sd > 0 && math.Abs(latest-mean) > 2*sd {
			severity := "info"
			if latest > mean {
				severity = "high"
			}
			anomalies = append(anomalies, map[string]any{"type": "cycle_time_spike", "severity": severity, "message": fmt.Sprintf("Cycle time 异常: 最新 %.1fh, 均值 %.1fh (±%.1f)", latest, mean, sd), "metric_value": latest, "expected_range": []float64{mean - 2*sd, mean + 2*sd}})
		}
	}
	if tp["trend_pct"].(float64) < -30 {
		anomalies = append(anomalies, map[string]any{"type": "throughput_drop", "severity": "medium", "message": fmt.Sprintf("吞吐量下降 %v%%: 本期 %v vs 上期 %v", math.Abs(tp["trend_pct"].(float64)), tp["current_count"], tp["previous_count"]), "metric_value": tp["current_count"]})
	}
	over := []map[string]any{}
	for status, raw := range wip["statuses"].(map[string]any) {
		v := raw.(map[string]any)
		if v["over_limit"] == true {
			v["status"] = status
			over = append(over, v)
		}
	}
	if len(over) > 0 {
		anomalies = append(anomalies, map[string]any{"type": "wip_overload", "severity": "medium", "message": fmt.Sprintf("WIP 超限: %d 个状态超限", len(over)), "details": over})
	}
	if bottlenecks["total_stuck"].(int) > 5 {
		details := bottlenecks["bottlenecks"].([]map[string]any)
		if len(details) > 3 {
			details = details[:3]
		}
		anomalies = append(anomalies, map[string]any{"type": "bottleneck_buildup", "severity": "high", "message": fmt.Sprintf("瓶颈堆积: %v 个工作项停滞超过 7 天", bottlenecks["total_stuck"]), "details": details})
	}
	density := quality["defect_density"].(map[string]any)
	if density["trend_pct"].(float64) > 50 {
		anomalies = append(anomalies, map[string]any{"type": "defect_spike", "severity": "high", "message": fmt.Sprintf("缺陷密度激增 %v%%: 本期 %v vs 上期 %v", density["trend_pct"], density["current_count"], density["previous_count"]), "metric_value": density["current_count"]})
	}
	return map[string]any{"project_id": id, "anomalies": anomalies, "anomaly_count": len(anomalies), "ai_analysis": nil, "checked_at": time.Now().UTC().Format(time.RFC3339Nano)}, nil
}

// MetricAlerts returns alerts based on project metric thresholds.
func (s *Store) MetricAlerts(ctx context.Context, p authz.Principal, id string) (map[string]any, error) {
	ct, err := s.MetricTimeStats(ctx, p, id, "cycle-time", 14)
	if err != nil {
		return nil, err
	}
	tp, err := s.MetricThroughput(ctx, p, id, 14)
	if err != nil {
		return nil, err
	}
	b, err := s.MetricBottlenecks(ctx, p, id)
	if err != nil {
		return nil, err
	}
	wip, err := s.MetricWIP(ctx, p, id)
	if err != nil {
		return nil, err
	}
	alerts := []map[string]any{}
	titles := []string{}
	add := func(kind, severity, title, message string) {
		alerts = append(alerts, map[string]any{"type": kind, "severity": severity, "message": message, "project_id": id})
		titles = append(titles, title)
	}
	if p95, ok := ct["summary"].(map[string]any)["p95"].(float64); ok && p95 > 72 {
		add("cycle_time_high", "warning", "⚠️ Cycle Time 告警", fmt.Sprintf("Cycle Time P95 达到 %.1fh (阈值 72h)", p95))
	}
	if trend := tp["trend_pct"].(float64); trend < -40 {
		add("throughput_drop", "warning", "📉 吞吐量下降", fmt.Sprintf("吞吐量下降 %v%% (阈值 40%%)", -trend))
	}
	if b["total_stuck"].(int) > 5 {
		add("bottleneck_buildup", "critical", "🚨 流程瓶颈", fmt.Sprintf("%v 个工作项停滞超过 7 天", b["total_stuck"]))
	}
	over := 0
	for _, raw := range wip["statuses"].(map[string]any) {
		if raw.(map[string]any)["over_limit"] == true {
			over++
		}
	}
	if over >= 2 {
		add("wip_overlimit", "warning", "⚠️ WIP 超限", fmt.Sprintf("%d 个状态超过 WIP 限制", over))
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	for i, a := range alerts {
		if _, err := tx.Exec(ctx, `INSERT INTO notifications(id,project_id,recipient_id,title,message,status,created_at,updated_at) SELECT gen_random_uuid(),$1::uuid,user_id,$2,$3,'pending',now(),now() FROM project_members WHERE project_id=$1::uuid`, id, titles[i], a["message"]); err != nil {
			return nil, err
		}
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, err
	}
	return map[string]any{"project_id": id, "alerts_triggered": len(alerts), "details": alerts}, nil
}

func (s *Store) metricDeliveryPrediction(ctx context.Context, p authz.Principal, id string, now time.Time) (map[string]any, error) {
	if err := s.ensureOrgProject(ctx, p, id); err != nil {
		return nil, err
	}
	tp, err := s.MetricThroughput(ctx, p, id, 30)
	if err != nil {
		return nil, err
	}
	ct, err := s.MetricTimeStats(ctx, p, id, "cycle-time", 30)
	if err != nil {
		return nil, err
	}
	var remaining int
	if err := s.pool.QueryRow(ctx, `SELECT count(*) FROM work_items WHERE project_id=$1::uuid AND status NOT IN('done','closed')`, id).Scan(&remaining); err != nil {
		return nil, err
	}
	weekly := float64(tp["current_count"].(int)) / 4.3
	var estimated any
	if weekly > 0 {
		estimated = now.Add(time.Duration(float64(remaining)/weekly*7*24) * time.Hour).Format("2006-01-02")
	}
	var avg any
	if v, ok := ct["summary"].(map[string]any)["avg"].(float64); ok {
		avg = math.Round(v*10) / 10
	}
	return map[string]any{"project_id": id, "remaining_items": remaining, "weekly_throughput": math.Round(weekly*10) / 10, "throughput_trend_pct": tp["trend_pct"], "avg_cycle_time_hours": avg, "estimated_completion_date": estimated, "ai_analysis": nil}, nil
}
