package store

import (
	"context"
	"encoding/json"
	"errors"
	"math"
	"sort"
	"strings"
	"unicode/utf8"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/config"
)

// EnsureAICoreFeature checks that the named AI feature is enabled for the project.
func (s *Store) EnsureAICoreFeature(ctx context.Context, project, feature string) error {
	var raw []byte
	if err := s.pool.QueryRow(ctx, `SELECT ai_settings FROM projects WHERE id=$1::uuid`, project).Scan(&raw); err != nil {
		return err
	}
	if !decodeAISettings(raw).featureEnabled(feature) {
		return &ai.Error{Code: ai.CodeFeatureDisabled, Message: "该项目已关闭此 AI 功能", Fields: map[string]any{"feature_id": feature}}
	}
	return nil
}

type projectItemSummary struct {
	Summary        string   `json:"summary"`
	KeyPoints      []string `json:"key_points"`
	Cached         bool     `json:"cached"`
	Stale          bool     `json:"stale"`
	SourceRevision *int     `json:"source_revision"`
	SourceHash     *string  `json:"source_hash"`
}

// SummarizeProjectItem summarizes project item data available to the caller.
func (s *Store) SummarizeProjectItem(ctx context.Context, settings config.AISettings, project, user, source, length string, item *WorkItem) (projectItemSummary, error) {
	var summary projectItemSummary
	const version = "work-item-summary.v1"
	if err := s.EnsureAICoreFeature(ctx, project, "report.summary"); err != nil {
		return summary, err
	}
	usage := AIUsageInput{ProjectID: project, UserID: &user, TaskType: "work_item_summary", FeatureID: "report.summary", PromptVersion: version}
	if item != nil {
		snapshot, err := refinementSnapshot(*item)
		if err != nil {
			return summary, err
		}
		snapshot["status"] = item.Status
		snapshot["acceptance_items"] = []any{}
		if len(item.AcceptanceItems) > 0 && string(item.AcceptanceItems) != "null" {
			snapshot["acceptance_items"] = item.AcceptanceItems
		}
		hash, err := snapshotHash(snapshot)
		if err != nil {
			return summary, err
		}
		summary.SourceHash, summary.SourceRevision = &hash, &item.Revision
		err = s.pool.QueryRow(ctx, `SELECT summary,key_points FROM ai_work_item_summaries WHERE work_item_id=$1::uuid AND source_hash=$2 AND max_length=$3`, item.ID, hash, length).Scan(&summary.Summary, &summary.KeyPoints)
		if err == nil {
			summary.Cached = true
			return summary, nil
		}
		if !errors.Is(err, pgx.ErrNoRows) {
			return summary, err
		}
		raw, err := json.Marshal(snapshot)
		if err != nil {
			return summary, err
		}
		source = string(raw)
		usage.WorkItemID, usage.SubjectID = &item.ID, &item.ID
	}
	messages := []ai.Message{{Role: "system", Content: "总结给定事项，仅依据输入。输出 JSON，包含 summary 字符串和 key_points 字符串数组。"}, {Role: "user", Content: "长度：" + length + "\n资料：" + source}}
	completion, err := s.CompleteScopedAI(ctx, settings, usage, messages, 1024, true)
	if err != nil {
		return summary, err
	}
	data, err := DecodeScopedAIObject(completion.Content)
	if err != nil {
		return summary, err
	}
	invalid := &AIStatusError{Status: 502, Detail: "ai_invalid_summary_response"}
	text, _ := data["summary"].(string)
	points, ok := data["key_points"].([]any)
	if strings.TrimSpace(text) == "" || !ok {
		return summary, invalid
	}
	summary.Summary = strings.TrimSpace(text)
	summary.KeyPoints = []string{}
	for i, value := range points {
		point, ok := value.(string)
		if !ok || strings.TrimSpace(point) == "" {
			return summary, invalid
		}
		if i < 10 {
			summary.KeyPoints = append(summary.KeyPoints, point)
		}
	}
	if item != nil {
		model := settings.Providers[settings.DefaultProvider].Model
		_, err = s.pool.Exec(ctx, `INSERT INTO ai_work_item_summaries (id,work_item_id,project_id,source_hash,source_revision,max_length,summary,key_points,generation_model,prompt_version) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3,$4,$5,$6,$7,$8,$9) ON CONFLICT (work_item_id,source_hash,max_length) DO NOTHING`, item.ID, project, summary.SourceHash, item.Revision, length, summary.Summary, summary.KeyPoints, model, version)
	}
	return summary, err
}

// CreateMeetingActions creates a reviewable draft of actions extracted from meeting notes.
func (s *Store) CreateMeetingActions(ctx context.Context, p authz.Principal, project string, raw any) ([]map[string]any, error) {
	items, ok := raw.([]any)
	if !ok || len(items) > 50 {
		return nil, &ai.Error{Code: ai.CodeInvalidDraftResponse, Message: "会议行动项格式无效"}
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	created := []map[string]any{}
	for _, entry := range items {
		row, _ := entry.(map[string]any)
		title, _ := row["title"].(string)
		title = strings.TrimSpace(title)
		if title == "" || utf8.RuneCountInString(title) > 500 {
			return nil, &ai.Error{Code: ai.CodeInvalidDraftResponse, Message: "会议行动项标题无效"}
		}
		desc, _ := row["description"].(string)
		priority, _ := row["priority"].(string)
		switch priority {
		case "high", "medium", "low":
		default:
			priority = "medium"
		}
		kind, _ := row["type"].(string)
		switch kind {
		case "task", "bug", "requirement":
		default:
			kind = "task"
		}
		item, err := s.CreateWorkItemTx(ctx, tx, p.UserID, p.IsAdmin, WorkItemCreate{Entrypoint: "meeting_intelligence", ProjectID: &project, Title: title, Description: nullableString(desc), Type: kind, Status: "needs_triage", Priority: priority})
		if err != nil {
			return nil, err
		}
		created = append(created, map[string]any{"id": item.ID, "title": item.Title, "type": item.Type, "priority": item.Priority, "status": item.Status, "created": true})
	}
	return created, tx.Commit(ctx)
}

type decisionMetricBucket struct {
	counts  map[string]int
	latency []float64
}

func (b decisionMetricBucket) serialize() map[string]any {
	a, m, r, p, u := b.counts["accepted"], b.counts["modified"], b.counts["rejected"], b.counts["pending"], b.counts["unclassified"]
	decided := a + m + r
	var adoption, decision, mean, median any
	if decided > 0 {
		adoption = float64(a+m) / float64(decided)
	}
	if decided+p > 0 {
		decision = float64(decided) / float64(decided+p)
	}
	n := len(b.latency)
	if n > 0 {
		sort.Float64s(b.latency)
		sum := 0.0
		for _, duration := range b.latency {
			sum += duration
		}
		mean = math.Round(sum/float64(n)*100) / 100
		median = math.Round((b.latency[(n-1)/2]+b.latency[n/2])*50) / 100
	}
	return map[string]any{"generated_count": decided + p + u, "decision_count": decided, "accepted_count": a, "modified_count": m, "rejected_count": r, "pending_count": p, "unclassified_count": u, "adoption_denominator": decided, "adoption_rate": adoption, "decision_rate_denominator": decided + p, "decision_rate": decision, "mean_decision_latency_seconds": mean, "p50_decision_latency_seconds": median, "latency_sample_count": n}
}

// ProjectAIDecisionMetrics summarizes AI draft decisions for a viewable project.
func (s *Store) ProjectAIDecisionMetrics(ctx context.Context, project string) (map[string]any, error) {
	rows, err := s.pool.Query(ctx, `WITH events AS (
 SELECT DISTINCT ON(subject_type,subject_id) subject_type,subject_id,task_type,prompt_version,generation_batch_id,decision,generated_at,decided_at
 FROM ai_decision_events WHERE project_id=$1::uuid ORDER BY subject_type,subject_id,decided_at,id
 ), drafts AS (
 SELECT 'ai_draft' AS subject_type,id,kind AS task,coalesce(prompt_version,'unknown') AS prompt,status='pending' AS pending FROM ai_drafts WHERE project_id=$1::uuid AND status IN ('pending','accepted','rejected')
 UNION ALL SELECT 'test_case_draft',id,'test_case_draft',coalesce(prompt_version,'unknown'),accepted IS NULL FROM test_case_drafts WHERE project_id=$1::uuid
 UNION ALL SELECT 'ai_schedule_suggestion',id,'schedule','unknown',accepted IS NULL FROM ai_schedule_suggestions WHERE project_id=$1::uuid
 ), classified AS (
 SELECT coalesce(task_type,'unclassified') AS task,coalesce(prompt_version,'unclassified') AS prompt,coalesce(generation_batch_id::text,'unclassified') AS batch,decision AS state,extract(epoch FROM decided_at-generated_at)::float8 AS latency
 FROM events WHERE task_type IS NOT NULL AND prompt_version IS NOT NULL AND generation_batch_id IS NOT NULL
 UNION ALL SELECT 'unclassified','unclassified','unclassified','unclassified',NULL FROM events WHERE task_type IS NULL OR prompt_version IS NULL OR generation_batch_id IS NULL
 UNION ALL SELECT CASE WHEN pending THEN task ELSE 'unclassified' END,CASE WHEN pending THEN prompt ELSE 'unclassified' END,CASE WHEN pending THEN id::text ELSE 'unclassified' END,CASE WHEN pending THEN 'pending' ELSE 'unclassified' END,NULL
 FROM drafts d WHERE NOT EXISTS(SELECT 1 FROM events e WHERE e.subject_type=d.subject_type AND e.subject_id=d.id)
 ) SELECT task,prompt,batch,state,latency FROM classified`, project)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	overall := &decisionMetricBucket{counts: map[string]int{}}
	groups := []map[string]*decisionMetricBucket{{}, {}, {}}
	for rows.Next() {
		var keys [3]string
		var state string
		var latency *float64
		if err := rows.Scan(&keys[0], &keys[1], &keys[2], &state, &latency); err != nil {
			return nil, err
		}
		buckets := []*decisionMetricBucket{overall}
		for i, key := range keys {
			if groups[i][key] == nil {
				groups[i][key] = &decisionMetricBucket{counts: map[string]int{}}
			}
			buckets = append(buckets, groups[i][key])
		}
		for _, bucket := range buckets {
			bucket.counts[state]++
			if latency != nil && *latency >= 0 {
				bucket.latency = append(bucket.latency, *latency)
			}
		}
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	result := overall.serialize()
	result["project_id"] = project
	for i, name := range []string{"by_task_type", "by_prompt_version", "by_generation_batch"} {
		serialized := map[string]any{}
		for key, bucket := range groups[i] {
			serialized[key] = bucket.serialize()
		}
		result[name] = serialized
	}
	return result, nil
}
