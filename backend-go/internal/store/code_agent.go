package store

import (
	"context"
	"encoding/json"
	"errors"
	"regexp"
	"strings"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// NormalizeAgentRun converts stored agent run data to the response shape.
func NormalizeAgentRun(run map[string]any, coding bool) {
	if coding {
		run["changed_files"] = agentJSON(run["changed_files"])
		if events, ok := run["events"].([]any); ok {
			for _, value := range events {
				event := value.(map[string]any)
				payload, _ := agentJSON(event["payload"]).(map[string]any)
				event["payload"] = sanitizeCodingEvent(payload)
			}
		}
		return
	}
	if steps, ok := run["steps"].([]any); ok {
		for _, value := range steps {
			step := value.(map[string]any)
			step["arguments"] = agentJSON(step["arguments"])
		}
	}
}

func agentJSON(raw any) any {
	var parsed any
	if text, ok := raw.(string); ok && json.Unmarshal([]byte(text), &parsed) == nil {
		return parsed
	}
	return nil
}

// RedactAgentValue masks secret-looking keys, bounds array sizes and truncates
// oversized strings in agent trace payloads before they leave the store.
func RedactAgentValue(value any) any { return sanitizeCodingEvent(value) }

var (
	agentBearerPattern   = regexp.MustCompile("(?i)\\b(Bearer|Basic)\\s+[A-Za-z0-9._~+/=-]{4,}")
	agentInlineSecret    = regexp.MustCompile("(?i)(api[_-]?key|access[_-]?token|refresh[_-]?token|id[_-]?token|client[_-]?secret|secret|token|password|passwd|authorization)\\s*[:=]\\s*(\"[^\"]*\"|'[^']*'|[^\\s,;&]+)")
	agentURLCredentials  = regexp.MustCompile("(?i)(https?://[^/\\s:@]+:)[^/\\s@]+@")
	agentPrivateKeyBlock = regexp.MustCompile("(?s)-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----")
	agentTokenPrefix     = regexp.MustCompile("\\b(sk-[A-Za-z0-9_-]{8,}|sk_(live|test)_[A-Za-z0-9]{8,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[baprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}|eyJ[A-Za-z0-9_-]{10,}\\.[A-Za-z0-9_-]{10,}\\.[A-Za-z0-9_-]{5,})")
)

// sensitiveAgentKey reports whether a payload key names a credential. Keys are
// compared after removing separators so api_key, apiKey and x-api-key all match.
func sensitiveAgentKey(key string) bool {
	normalized := strings.ToLower(strings.TrimSpace(key))
	normalized = strings.NewReplacer("_", "", "-", "", " ", "", ".", "").Replace(normalized)
	if normalized == "" {
		return false
	}
	for _, marker := range []string{"password", "passwd", "secret", "credential", "cookie", "authorization"} {
		if strings.Contains(normalized, marker) {
			return true
		}
	}
	if normalized == "token" || strings.HasSuffix(normalized, "token") {
		return true
	}
	for _, suffix := range []string{"apikey", "privatekey", "accesskey", "secretkey", "sessionid"} {
		if strings.HasSuffix(normalized, suffix) {
			return true
		}
	}
	return false
}

// redactInlineSecrets masks credential patterns embedded in free-form text.
func redactInlineSecrets(text string) string {
	text = agentPrivateKeyBlock.ReplaceAllString(text, "***")
	text = agentURLCredentials.ReplaceAllString(text, "${1}***@")
	text = agentBearerPattern.ReplaceAllStringFunc(text, func(match string) string {
		fields := strings.Fields(match)
		if len(fields) >= 2 {
			return fields[0] + " ***"
		}
		return "***"
	})
	text = agentInlineSecret.ReplaceAllString(text, "$1=***")
	text = agentTokenPrefix.ReplaceAllString(text, "***")
	return text
}

func sanitizeCodingEvent(value any) any {
	switch node := value.(type) {
	case map[string]any:
		for key, item := range node {
			if sensitiveAgentKey(key) {
				if item != nil {
					node[key] = "***"
				}
				continue
			}
			node[key] = sanitizeCodingEvent(item)
		}
	case []any:
		node = node[:min(len(node), 200)]
		for i, item := range node {
			node[i] = sanitizeCodingEvent(item)
		}
		return node
	case map[string]string:
		for key, item := range node {
			if sensitiveAgentKey(key) {
				node[key] = "***"
			} else {
				node[key] = redactInlineSecrets(item)
			}
		}
		return node
	case []string:
		node = node[:min(len(node), 200)]
		for i, item := range node {
			node[i] = redactInlineSecrets(item)
		}
		return node
	case string:
		node = redactInlineSecrets(node)
		if len(node) > 20000 {
			chars := []rune(node)
			if len(chars) > 20000 {
				return string(chars[:20000]) + "...[truncated]"
			}
		}
		return node
	}
	return value
}

// ChangeAgentRun checks edit access, locks the durable job, and commits the retry or cancellation with its event before notifying listeners.
func (s *Store) ChangeAgentRun(ctx context.Context, p authz.Principal, id string, coding, retry bool) (map[string]any, error) {
	if _, err := s.AgentRun(ctx, p, id, coding, authz.ActionEdit); err != nil {
		return nil, err
	}
	tx, err := s.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	t := agentTable(coding)
	var job, status, code string
	var approvalResume bool
	var attempt int
	var cancel bool
	err = tx.QueryRow(ctx, `SELECT id::text,status,attempt_count,coalesce(error_code,''),cancel_requested,coalesce(payload->>'kind'='approval_resume',false) FROM execution_jobs WHERE `+t.lineage+`=$1::uuid ORDER BY created_at DESC,id DESC LIMIT 1 FOR UPDATE`, id).Scan(&job, &status, &attempt, &code, &cancel, &approvalResume)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, agentRule(409, "此运行没有可操作的持久任务")
	}
	if err != nil {
		return nil, err
	}
	event, err := codeAgentChangeLockedJob(ctx, tx, t, job, id, status, code, attempt, approvalResume, cancel, retry)
	if err != nil {
		return nil, err
	}
	var seq int64
	if event != "" {
		seq, err = AppendAgentRunEventTx(ctx, tx, id, max(attempt, 1), event, map[string]any{"job_id": job, "status": event})
		if err != nil {
			return nil, err
		}
	}
	run, err := getAgentRun(ctx, tx, id, coding, true)
	if err != nil {
		return nil, err
	}
	if err = tx.Commit(ctx); err != nil {
		return nil, err
	}
	if seq > 0 {
		s.NotifyRunEvent(ctx, id, seq)
	}
	if retry {
		return map[string]any{"run_id": id, "job_id": job, "status": "pending", "attempt": attempt + 1}, nil
	}
	if coding {
		return run.Data, nil
	}
	state := run.Data["status"]
	requested := run.Data["cancel_requested"] == true
	if requested && state != "completed" && state != "failed" && state != "cancelled" {
		state = "cancel_requested"
	}
	return map[string]any{"run_id": id, "status": state, "cancel_requested": requested}, nil
}

// codeAgentChangeLockedJob applies retry or cancellation while the caller holds the job row lock. Retry checks the attempt limit, failure code, and budget before updating the job.
func codeAgentChangeLockedJob(ctx context.Context, tx pgx.Tx, t agentRunTable, job, id, status, code string, attempt int, approvalResume, cancel, retry bool) (string, error) {
	var err error
	var event string
	if retry {
		if approvalResume {
			return "", agentRule(409, "审批恢复任务需要重新审批")
		}
		var withinBudget bool
		err = tx.QueryRow(ctx, `SELECT (SELECT coalesce(sum(extract(epoch FROM finished_at-started_at)),0)<1800 FROM execution_attempts WHERE job_id=$1::uuid)
		 AND count(*) FILTER (WHERE total_tokens IS NULL)=0 AND coalesce(sum(cost_usd),0)<5
		 FROM ai_usage_records WHERE job_id=$1::uuid OR run_id=$2::uuid`, job, id).Scan(&withinBudget)
		if err != nil {
			return "", err
		}
		if status != "failed" || cancel || attempt >= 3 || !withinBudget || (code != "provider_timeout" && code != "provider_unavailable" && code != "lease_expired") {
			return "", agentRule(409, "运行当前不可重试")
		}
		_, err = tx.Exec(ctx, `UPDATE execution_jobs SET status='pending',available_at=now(),lease_owner=NULL,lease_token=NULL,lease_expires_at=NULL,error_code=NULL,error_detail=NULL,updated_at=now() WHERE id=$1::uuid`, job)
		if err != nil {
			return "", err
		}
		_, err = tx.Exec(ctx, `UPDATE agent_runs SET status='pending',finished_at=NULL,updated_at=now() WHERE id=$1::uuid`, id)
		event = "retry_scheduled"
	} else {
		switch status {
		case "pending":
			_, err = tx.Exec(ctx, `UPDATE execution_jobs SET status='cancelled',cancel_requested=true,finished_cancel=clock_timestamp(),updated_at=now() WHERE id=$1::uuid`, job)
			if err != nil {
				return "", err
			}
			_, err = tx.Exec(ctx, `UPDATE `+t.table+` SET status='cancelled',finished_at=now(),updated_at=now() WHERE id=$1::uuid`, id)
			event = "cancelled"
		case "running", "leased":
			if !cancel {
				_, err = tx.Exec(ctx, `UPDATE execution_jobs SET cancel_requested=true,updated_at=now() WHERE id=$1::uuid`, job)
				event = "cancel_requested"
			}
		}
	}
	if err != nil {
		return "", err
	}
	return event, nil
}
