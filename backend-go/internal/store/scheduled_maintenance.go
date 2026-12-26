package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/scheduler"
	"time"
)

var ErrAutomationNotImplemented = errors.New("ai_automation execution unavailable: rule authorization, reviewer, source revision, budget and weekly report draft lifecycle require the automation executor")

// ScheduledLease identifies the caller's live job attempt. Maintenance does not
// commit or mark a job successful; the caller atomically completes it in tx.
type ScheduledLease struct{ JobID, Token, Owner string }

// MaintenanceOptions configures one maintenance run: the clock, the workspace
// root and TTL windows for the sweep, the AI generator for health checks and the
// execution job id recorded on deletion intents.
type MaintenanceOptions struct {
	Now                            time.Time
	WorkspaceRoot                  string
	ApprovalWindow, TerminalWindow time.Duration
	Generate                       GenerateFunc
	DeletionJobID                  string
}

// MaintenanceResult counts what a maintenance run produced.
type MaintenanceResult struct {
	Snapshots int         `json:"snapshots"`
	Alerts    int         `json:"alerts"`
	Sweep     *SweepStats `json:"sweep,omitempty"`
}

// HandleScheduledTask uses only the supplied transaction for all database
// effects. It locks/fences the current lease before dispatch and rechecks it
// after work, so caller rollback also discards snapshots, alerts and audit.
// Workspace deletion is staged only; DrainWorkspaceDeletions must run after
// commit and before the worker marks the job successful.
func (s *Store) HandleScheduledTask(ctx context.Context, tx pgx.Tx, lease ScheduledLease, o MaintenanceOptions) (MaintenanceResult, error) {
	var out MaintenanceResult
	var project, key, action string
	var raw []byte
	if e := tx.QueryRow(ctx, `SELECT project_id::text,idempotency_key,action,payload FROM execution_jobs WHERE id=$1::uuid AND lease_token=$2::uuid AND lease_owner=$3 AND status IN('leased','running') AND lease_expires_at>clock_timestamp() AND NOT cancel_requested FOR UPDATE`, lease.JobID, lease.Token, lease.Owner).Scan(&project, &key, &action, &raw); e != nil {
		return out, fmt.Errorf("scheduled job lease unavailable: %w", e)
	}
	if action != "scheduled_task" {
		return out, errors.New("job is not a scheduled task")
	}
	payload, e := scheduler.Validate(project, key, raw)
	if e != nil {
		return out, e
	}
	if o.Now.IsZero() {
		o.Now = time.Now().UTC()
	}
	switch payload.Kind {
	case scheduler.DailySnapshot:
		out.Snapshots, e = s.TakeDailySnapshotsTx(ctx, tx, project, payload.ScheduledFor)
	case scheduler.AIHealth:
		out.Alerts, e = s.RunDailyHealthTx(ctx, tx, project, o.Generate)
	case scheduler.WorkspaceSweep:
		var stats SweepStats
		o.DeletionJobID = lease.JobID
		stats, e = s.sweepWorkspacesTx(ctx, tx, project, o, func() error { return checkScheduledLease(ctx, tx, lease) })
		out.Sweep = &stats
	case scheduler.AIAutomation:
		e = ErrAutomationNotImplemented
	case scheduler.AnomalyScan:
		_, e = s.ScanProjectAnomaliesTx(ctx, tx, project)
	}
	if e != nil {
		return out, e
	}
	if e = checkScheduledLease(ctx, tx, lease); e != nil {
		return out, e
	}
	return out, nil
}

func checkScheduledLease(ctx context.Context, tx pgx.Tx, lease ScheduledLease) error {
	var live bool
	e := tx.QueryRow(ctx, `SELECT lease_expires_at>clock_timestamp() AND NOT cancel_requested AND status IN('leased','running') FROM execution_jobs WHERE id=$1::uuid AND lease_token=$2::uuid AND lease_owner=$3`, lease.JobID, lease.Token, lease.Owner).Scan(&live)
	if e != nil {
		return e
	}
	if !live {
		return errors.New("scheduled job lease expired during maintenance")
	}
	return nil
}

// TakeDailySnapshotsTx reuses the sprint aggregate/status implementation, but
// skips a snapshot already recorded for that UTC date instead of replacing it.
func (s *Store) TakeDailySnapshotsTx(ctx context.Context, tx pgx.Tx, project string, date time.Time) (int, error) {
	rows, e := tx.Query(ctx, `SELECT id::text FROM sprints WHERE project_id=$1::uuid AND status='active' ORDER BY id FOR UPDATE`, project)
	if e != nil {
		return 0, e
	}
	ids := []string{}
	for rows.Next() {
		var id string
		if e = rows.Scan(&id); e != nil {
			rows.Close()
			return 0, e
		}
		ids = append(ids, id)
	}
	e = rows.Err()
	rows.Close()
	if e != nil {
		return 0, e
	}
	count := 0
	date = scheduler.Day(date)
	for _, id := range ids {
		var exists bool
		if e = tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM sprint_snapshots WHERE sprint_id=$1::uuid AND snapshot_date=$2::date)`, id, date.Format("2006-01-02")).Scan(&exists); e != nil {
			return 0, e
		}
		if exists {
			continue
		}
		items, e := s.sprintItemsWithWorkItem(ctx, tx, id)
		if e != nil {
			return 0, e
		}
		done, e := s.doneStatusKeys(ctx, tx, project)
		if e != nil {
			return 0, e
		}
		if _, e = s.upsertSprintSnapshot(ctx, tx, Sprint{ID: id, ProjectID: project}, items, date, done); e != nil {
			return 0, e
		}
		count++
	}
	return count, nil
}

// HealthMessages is the native equivalent of the detect_risks prompt. Generate
// can be an existing ai.Client.ChatCompletion method; tests inject a fake.
func HealthMessages(raw []byte) []ai.Message {
	return []ai.Message{{Role: "user", Content: "你是一个项目风险检测专家。分析项目上下文，识别潜在风险。\n输出 JSON：\n{\"risks\": [{\"title\": \"风险标题\", \"description\": \"描述\", \"severity\": \"high/medium/low\", \"recommendation\": \"建议\"}]}\n\n项目上下文：" + string(raw)}}
}

// RunDailyHealthTx generates risk alerts for an active project inside the
// caller's transaction tx and returns the number stored. An inactive or missing
// project returns 0 without error. A nil generate, an AI error or an invalid
// response returns an error and the caller rolls the transaction back.
func (s *Store) RunDailyHealthTx(ctx context.Context, tx pgx.Tx, project string, generate GenerateFunc) (int, error) {
	var name string
	e := tx.QueryRow(ctx, "SELECT name FROM projects WHERE id=$1::uuid AND status='active'", project).Scan(&name)
	if e == pgx.ErrNoRows {
		return 0, nil
	}
	if e != nil {
		return 0, e
	}
	if generate == nil {
		return 0, errors.New("ai_health requires configured AI client")
	}
	raw, e := scheduledHealthContext(ctx, tx, project)
	if e != nil {
		return 0, e
	}
	completion, e := generate(ctx, HealthMessages(raw), 4096)
	if e != nil {
		return 0, e
	}
	var result struct {
		Risks []json.RawMessage `json:"risks"`
	}
	if e = json.Unmarshal([]byte(completion.Content), &result); e != nil {
		return 0, fmt.Errorf("invalid health risks response: %w", e)
	}
	count := 0
	for _, raw := range result.Risks {
		var risk map[string]any
		if json.Unmarshal(raw, &risk) != nil || risk == nil {
			continue
		}
		severity, _ := risk["severity"].(string)
		if !highRisk(severity) {
			continue
		}
		value := func(k, def string) string {
			v, ok := risk[k]
			if !ok {
				return def
			}
			if s, ok := v.(string); ok {
				return s
			}
			return fmt.Sprint(v)
		}
		description := value("description", "")
		title := value("title", value("description", "项目风险预警"))
		message := fmt.Sprintf("项目: %s\n风险: %s\n建议: %s", name, description, value("recommendation", ""))
		if _, e = tx.Exec(ctx, `INSERT INTO notifications(id,project_id,recipient_id,title,message,channel_id,status,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,NULL,$2,$3,NULL,'pending',now(),now())`, project, "🤖 AI 风险预警: "+title, message); e != nil {
			return 0, e
		}
		count++
	}
	return count, nil
}
