package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

func pmLevel(score float64) string {
	switch {
	case score >= 90:
		return "卓越 (S)"
	case score >= 80:
		return "优秀 (A)"
	case score >= 70:
		return "良好 (B)"
	case score >= 60:
		return "合格 (C)"
	default:
		return "待改进 (D)"
	}
}

func pmRound(value float64) float64 { return math.RoundToEven(value*10) / 10 }

// AutoScorePMRecord recalculates a record's dimension scores from live project
// data over the last days and completes the record.
//
// It runs in one transaction. The record and its score rows are locked (FOR
// UPDATE), so concurrent scoring of the same record serializes. A manual score
// overrides the automatic one in the total. A record without dimension rows
// returns a 400 detail error.
func (s *Store) AutoScorePMRecord(ctx context.Context, id string, days int) (map[string]any, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	var project string
	err = tx.QueryRow(ctx, `SELECT project_id FROM assessment_records WHERE id=$1 FOR UPDATE`, id).Scan(&project)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, pmMissing("考核记录不存在")
	}
	if err != nil {
		return nil, err
	}
	rows, err := tx.Query(ctx, `SELECT s.id,d.auto_score_rule,d.weight,s.score,s.manual_score FROM dimension_scores s JOIN assessment_dimensions d ON d.id=s.dimension_id WHERE record_id=$1 FOR UPDATE OF s`, id)
	if err != nil {
		return nil, err
	}
	type dimension struct {
		id            string
		rule          *string
		weight, score float64
		manual        *float64
	}
	values, err := pgx.CollectRows(rows, func(row pgx.CollectableRow) (dimension, error) {
		var d dimension
		err := row.Scan(&d.id, &d.rule, &d.weight, &d.score, &d.manual)
		return d, err
	})
	if err != nil {
		return nil, err
	}
	if len(values) == 0 {
		return nil, ProjectCRUDDetailError{Status: 400, Detail: "考核记录没有维度评分条目"}
	}
	var sum, weight float64
	for _, d := range values {
		if d.rule != nil && *d.rule != "" {
			score, evidence, err := s.pmCalculate(ctx, tx, *d.rule, project, days)
			if err != nil {
				return nil, err
			}
			rounded := pmRound(score)
			d.score = rounded
			if d.manual != nil {
				d.score = *d.manual
			}
			if _, err := tx.Exec(ctx, `UPDATE dimension_scores SET auto_score=$2,score=$3,evidence=$4,updated_at=now() WHERE id=$1`, d.id, rounded, d.score, evidence); err != nil {
				return nil, err
			}
		}
		sum += d.score * d.weight
		weight += d.weight
	}
	total := 0.0
	if weight != 0 {
		total = sum / weight
	}
	level := pmLevel(total)
	stamp := time.Now().UTC().Format("2006-01-02T15:04:05.000+00:00")
	if _, err := tx.Exec(ctx, `UPDATE assessment_records SET total_score=$2,max_score=100,level=$3,status='completed',auto_scored_at=$4,updated_at=now() WHERE id=$1`, id, pmRound(total), level, stamp); err != nil {
		return nil, err
	}
	raw, err := pmRecord(ctx, tx, id)
	if err != nil {
		return nil, err
	}
	var record map[string]any
	if err := json.Unmarshal(raw, &record); err != nil {
		return nil, err
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, err
	}
	return map[string]any{"record_id": id, "total_score": pmRound(total), "level": level, "dimension_scores": record["dimension_scores"], "auto_scored_at": stamp}, nil
}

// pmCalculate computes one automatic dimension score for rule over the last days
// of project data, using tx for reads only. It returns the score, a human
// readable evidence string and an error. When the project has no data for the
// rule it returns a default fallback score with an explanatory evidence message.
// An unknown rule scores 0 with an "unimplemented" evidence message.
func (s *Store) pmCalculate(ctx context.Context, tx pgx.Tx, rule, project string, days int) (float64, string, error) {
	var query, missing, label string
	var fallback float64 = 70
	switch rule {
	case "on_time_delivery":
		query = `SELECT count(*),count(*) FILTER(WHERE start_date IS NOT NULL AND end_date IS NOT NULL) FROM sprints WHERE project_id=$1 AND status='completed'`
		missing = "无已完成的迭代数据，默认给70分"
	case "requirement_completion":
		query = `SELECT count(*),count(*) FILTER(WHERE status IN ('done','closed')) FROM work_items WHERE project_id=$1 AND requirement_kind IS NOT NULL`
		missing = "无需求记录，默认给70分"
		label = "需求完成率"
	case "defect_density":
		query = `SELECT count(*),count(*) FILTER(WHERE type='bug' AND status NOT IN ('done','closed')) FROM work_items WHERE project_id=$1`
		missing = "无工作项数据，默认给70分"
	case "test_pass_rate":
		query = `SELECT count(*),count(*) FILTER(WHERE rr.status='passed') FROM test_run_results rr JOIN test_runs r ON r.id=rr.run_id WHERE r.project_id=$1`
		missing = "无测试执行数据，默认给70分"
		label = "测试通过率"
	case "process_compliance":
		query = `SELECT count(*),count(*) FILTER(WHERE start_date IS NOT NULL AND end_date IS NOT NULL AND status IN ('completed','active','planning')) FROM sprints WHERE project_id=$1`
		missing = "无迭代数据，默认给70分"
		label = "流程合规率"
	case "risk_response":
		query = `SELECT count(*),count(*) FILTER(WHERE status='resolved') FROM risk_alerts WHERE project_id=$1`
		missing = "无风险预警记录，默认给85分"
		label = "风险响应率"
		fallback = 85
	case "innovation_improvement":
		var auto, wiki int
		err := tx.QueryRow(ctx, `SELECT (SELECT count(*) FROM automation_rules WHERE project_id=$1 AND is_active),(SELECT count(*) FROM wiki_pages p JOIN wiki_spaces s ON s.id=p.space_id WHERE s.project_id=$1)`, project).Scan(&auto, &wiki)
		return float64(60 + min(20, auto*5) + min(20, wiki*2)), fmt.Sprintf("自动化规则: %d, 知识库页面: %d", auto, wiki), err
	case "team_collaboration":
		var id string
		err := tx.QueryRow(ctx, `SELECT team_id FROM project_teams WHERE project_id=$1 LIMIT 1`, project).Scan(&id)
		if errors.Is(err, pgx.ErrNoRows) {
			return 70, "未关联团队，默认给70分", nil
		}
		if err != nil {
			return 0, "", err
		}
		health, err := s.MetricTeamHealth(ctx, id)
		if err != nil {
			return 70, "团队数据不可用，默认给70分", nil
		}
		balance, _ := health["workload_balance"].(float64)
		collab, _ := health["collaboration_index"].(float64)
		return math.Min(100, (balance*60+collab*40)*100), fmt.Sprintf("团队负载均衡: %.0f%%, 协作指数: %.0f%%", balance*100, collab*100), nil
	case "code_review_quality":
		metrics, err := s.MetricIntegrations(ctx, authz.Principal{IsAdmin: true}, project, "git", days)
		if err != nil {
			return 70, "Git数据不可用，默认给70分", nil
		}
		// Preserve the Python consumer's top-level lookups and defaults.
		coverage, _ := metrics["code_review_coverage"].(float64)
		hours, _ := metrics["avg_review_time_hours"].(float64)
		score := math.Min(100, coverage*100)
		if hours > 48 {
			score *= .8
		}
		return score, fmt.Sprintf("代码审查覆盖率: %.0f%%, 平均审查时间: %.1fh", coverage*100, hours), nil
	case "velocity_trend":
		return pmVelocity(ctx, tx, project)
	default:
		return 0, fmt.Sprintf("未实现的自动评分规则: %s", rule), nil
	}
	var total, part int
	if err := tx.QueryRow(ctx, query, project).Scan(&total, &part); err != nil {
		return 0, "", err
	}
	if total == 0 {
		return fallback, missing, nil
	}
	rate := float64(part) * 100 / float64(total)
	switch rule {
	case "on_time_delivery":
		return 40 + rate*.6, fmt.Sprintf("按时交付率: %.0f%%, 已完成迭代: %d", rate, total), nil
	case "defect_density":
		score := math.Max(40, 60-rate)
		switch {
		case rate == 0:
			score = 100
		case rate <= 5:
			score = 90
		case rate <= 10:
			score = 80
		case rate <= 20:
			score = 65
		}
		return score, fmt.Sprintf("缺陷密度: %.1f%%, 未解决Bug: %d, 总事项: %d", rate, part, total), nil
	default:
		return math.Min(100, rate), fmt.Sprintf("%s: %.0f%% (%d/%d)", label, rate, part, total), nil
	}
}

func pmVelocity(ctx context.Context, tx pgx.Tx, project string) (float64, string, error) {
	rows, err := tx.Query(ctx, `SELECT COALESCE((SELECT sum(w.story_points) FROM sprint_items si JOIN work_items w ON w.id=si.work_item_id WHERE si.sprint_id=s.id AND w.status IN ('done','closed')),0) FROM sprints s WHERE s.project_id=$1 AND s.status IN ('completed','active') ORDER BY s.created_at DESC LIMIT 6`, project)
	if err != nil {
		return 0, "", err
	}
	values, err := pgx.CollectRows(rows, pgx.RowTo[float64])
	if err != nil {
		return 0, "", err
	}
	if len(values) < 2 {
		return 70, "迭代数据不足，默认给70分", nil
	}
	sum := 0.0
	for _, v := range values {
		sum += v
	}
	if sum == 0 {
		return 70, "无速率数据", nil
	}
	avg := sum / float64(len(values))
	ratio := values[0] / avg
	score := math.Max(40, ratio*80)
	if ratio >= 1 {
		score = math.Min(100, 80+(ratio-1)*40)
	} else if ratio >= .8 {
		score = 60 + (ratio-.6)*100
	}
	return score, fmt.Sprintf("近期速率: %g, 平均速率: %.0f, 趋势比: %.2f", values[0], avg, ratio), nil
}

// PMRanking ranks project managers by average completed total score within the
// optional [start, end] period. It is read-only.
func (s *Store) PMRanking(ctx context.Context, start, end *string) ([]map[string]any, error) {
	rows, err := s.pool.Query(ctx, `SELECT r.pm_user_id,COALESCE(NULLIF(u.full_name,''),u.username),COALESCE(avg(total_score),0),count(*) FROM assessment_records r JOIN users u ON u.id=r.pm_user_id WHERE r.status='completed' AND (NULLIF($1,'') IS NULL OR r.period_start>=$1) AND (NULLIF($2,'') IS NULL OR r.period_end<=$2) GROUP BY r.pm_user_id,u.full_name,u.username ORDER BY avg(total_score) DESC`, start, end)
	if err != nil {
		return nil, err
	}
	return pgx.CollectRows(rows, func(row pgx.CollectableRow) (map[string]any, error) {
		var id, name string
		var average float64
		var count int
		err := row.Scan(&id, &name, &average, &count)
		return map[string]any{"pm_user_id": id, "pm_user_name": name, "avg_score": pmRound(average), "project_count": count, "level": pmLevel(average)}, err
	})
}

// PMDashboard summarizes assessment records by status and level, with the five
// most recent records, optionally for one project. It is read-only.
func (s *Store) PMDashboard(ctx context.Context, project *string) (map[string]any, error) {
	var status, levels json.RawMessage
	err := s.pool.QueryRow(ctx, `WITH matched AS (SELECT * FROM assessment_records WHERE $1::uuid IS NULL OR project_id=$1), status AS (SELECT status,count(*) AS count FROM matched GROUP BY status), levels AS (SELECT level,count(*) AS count,COALESCE(round(avg(total_score)::numeric,1),0) AS avg_score FROM matched WHERE status='completed' GROUP BY level) SELECT COALESCE((SELECT jsonb_object_agg(status,count) FROM status),'{}'),COALESCE((SELECT jsonb_agg(to_jsonb(levels)) FROM levels),'[]')`, project).Scan(&status, &levels)
	if err != nil {
		return nil, err
	}
	recent, err := s.PMRecords(ctx, project, nil, nil, 0, 5)
	if err != nil {
		return nil, err
	}
	return map[string]any{"status_counts": status, "level_distribution": levels, "recent_records": recent}, nil
}
