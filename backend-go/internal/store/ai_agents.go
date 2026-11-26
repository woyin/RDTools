package store

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// AgentRunInput carries the caller's goal and optional project, repository, and operation bindings.
type AgentRunInput struct {
	Project    *string `json:"project_id"`
	WorkItem   *string `json:"work_item_id"`
	Repository *string `json:"repository_id"`
	Operation  *string `json:"operation_id"`
	Goal       string  `json:"goal"`
	Context    *string `json:"context"`
	MaxSteps   *int    `json:"max_steps"`
	Mode       string  `json:"execution_mode"`
	Agent      *string `json:"agent_name"`
	Prompt     string  `json:"prompt"`
	Timeout    *int    `json:"timeout_seconds"`
}

// AgentRun contains run lineage and the response data for an agent run.
type AgentRun struct {
	ID, User string
	Project  *string
	Data     map[string]any
}

type agentRunTable struct{ table, lineage, action, extras string }

func agentTable(coding bool) agentRunTable {
	if coding {
		return agentRunTable{"coding_agent_runs", "coding_run_id", "coding_run", `jsonb_build_object('events','[]'::jsonb,'changed_files',NULL,'diff',NULL,'error',NULL,'prompt',left(r.prompt,500))`}
	}
	return agentRunTable{"agent_runs", "agent_run_id", "agent_run", `jsonb_build_object('steps','[]'::jsonb)`}
}

func agentRule(status int, detail string) error { return RuleError{Status: status, Detail: detail} }

// CreateAgentRun authorizes the run and enqueues it in one transaction. An operation-key lock serializes replays, and the input hash rejects key reuse with different input.
func (s *Store) CreateAgentRun(ctx context.Context, p authz.Principal, in AgentRunInput, coding, projectRoute bool) (AgentRun, error) {
	tx, err := s.Begin(ctx)
	if err != nil {
		return AgentRun{}, err
	}
	defer tx.Rollback(ctx)
	if err := agentValidateRunInput(ctx, tx, p, &in, coding, projectRoute); err != nil {
		return AgentRun{}, err
	}
	table := agentTable(coding)
	inputJSON, err := json.Marshal(in)
	if err != nil {
		return AgentRun{}, err
	}
	hash := fmt.Sprintf("%x", sha256.Sum256(inputJSON))
	var id string
	if err := tx.QueryRow(ctx, `SELECT gen_random_uuid()::text`).Scan(&id); err != nil {
		return AgentRun{}, err
	}
	key := table.action + ":" + id
	if in.Operation != nil {
		prefix := "agent_op:"
		if coding {
			prefix = "coding_op:"
		}
		key = fmt.Sprintf("%s%x", prefix, sha256.Sum256([]byte(p.UserID+":"+*in.Operation)))
		if _, err := tx.Exec(ctx, `SELECT pg_advisory_xact_lock(hashtextextended($1,0))`, key); err != nil {
			return AgentRun{}, err
		}
		var existing, previous string
		err = tx.QueryRow(ctx, `SELECT `+table.lineage+`::text,payload->>'input_hash' FROM execution_jobs WHERE action=$1 AND idempotency_key=$2`, table.action, key).Scan(&existing, &previous)
		if err == nil {
			if previous != hash {
				return AgentRun{}, agentRule(409, "相同 operation_id 已用于不同的输入")
			}
			return getAgentRun(ctx, tx, existing, coding, true)
		}
		if !errors.Is(err, pgx.ErrNoRows) {
			return AgentRun{}, err
		}
	}
	payload := map[string]any{"run_id": id, "user_id": p.UserID, "input_hash": hash, "project_id": in.Project}
	if coding {
		payload["kind"], payload["coding_run_id"] = "coding_run", id
		_, err = tx.Exec(ctx, `INSERT INTO coding_agent_runs(id,project_id,user_id,repository_id,work_item_id,agent_name,prompt,timeout_seconds,workspace_path,input_version,status) VALUES($1::uuid,$2::uuid,$3::uuid,$4::uuid,$5::uuid,$6,$7,$8,'',$9,'pending')`, id, in.Project, p.UserID, in.Repository, in.WorkItem, in.Agent, in.Prompt, in.Timeout, hash)
	} else {
		payload["goal"], payload["context"], payload["max_steps"] = in.Goal, in.Context, in.MaxSteps
		_, err = tx.Exec(ctx, `INSERT INTO agent_runs(id,project_id,user_id,repository_id,work_item_id,goal,context,input_version,execution_mode,status) VALUES($1::uuid,$2::uuid,$3::uuid,$4::uuid,$5::uuid,$6,$7,$8,'durable','pending')`, id, in.Project, p.UserID, in.Repository, in.WorkItem, in.Goal, in.Context, hash)
	}
	if err != nil {
		return AgentRun{}, err
	}
	_, err = tx.Exec(ctx, `INSERT INTO execution_jobs(id,project_id,`+table.lineage+`,lineage_status,action,idempotency_key,payload,status,cancel_requested,attempt_count) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'bound',$3,$4,$5::json,'pending',false,0)`, in.Project, id, table.action, key, payload)
	if err != nil {
		return AgentRun{}, err
	}
	seq, err := AppendAgentRunEventTx(ctx, tx, id, 1, "queued", map[string]any{"status": "pending"})
	if err != nil {
		return AgentRun{}, err
	}
	run, err := getAgentRun(ctx, tx, id, coding, true)
	if err != nil {
		return AgentRun{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return AgentRun{}, err
	}
	s.NotifyRunEvent(ctx, id, seq)
	return run, nil
}

// AppendAgentRunEventTx serializes sequence allocation with other Go writers.
func AppendAgentRunEventTx(ctx context.Context, tx pgx.Tx, id string, attempt int, kind string, payload map[string]any) (int64, error) {
	if _, err := tx.Exec(ctx, `SELECT pg_advisory_xact_lock(hashtextextended($1,1))`, id); err != nil {
		return 0, err
	}
	var seq int64
	err := tx.QueryRow(ctx, `INSERT INTO run_events(id,run_id,attempt,seq,type,payload) SELECT gen_random_uuid(),$1::uuid,$2,coalesce(max(seq),0)+1,$3,$4::json FROM run_events WHERE run_id=$1::uuid RETURNING seq`, id, attempt, kind, payload).Scan(&seq)
	return seq, err
}

func agentRunQuery(coding, details bool) string {
	t := agentTable(coding)
	projection := `(to_jsonb(r)-'context'-'authorization_snapshot'-'workspace_path'-'context_bundle_id')`
	extras := t.extras
	if coding {
		projection += `-'input_version'`
		if details {
			extras = `jsonb_build_object('diff',left(r.diff,1000000),'error',left(r.error,4000),'changed_files',r.changed_files,'events',coalesce((SELECT jsonb_agg(to_jsonb(e) ORDER BY e.seq) FROM (SELECT seq,kind,payload,created_at FROM coding_agent_run_events WHERE run_id=r.id ORDER BY seq DESC LIMIT 200)e),'[]'::jsonb))`
		}
	} else {
		projection += `-'user_id'-'updated_at'-'error_code'`
		if details {
			extras = `jsonb_build_object('steps',coalesce((SELECT jsonb_agg(to_jsonb(s) ORDER BY s.index) FROM (SELECT index,thought,tool,arguments_json AS arguments,observation,error,created_at FROM agent_run_steps WHERE run_id=r.id)s),'[]'::jsonb))`
		}
	}
	return `SELECT r.id::text,r.user_id::text,r.project_id::text,` + projection + ` || ` + extras + ` || jsonb_build_object('cancel_requested',coalesce(j.cancel_requested,false)) FROM ` + t.table + ` r LEFT JOIN LATERAL (SELECT cancel_requested FROM execution_jobs WHERE ` + t.lineage + `=r.id ORDER BY created_at DESC,id DESC LIMIT 1)j ON true`
}

func getAgentRun(ctx context.Context, q Querier, id string, coding, details bool) (AgentRun, error) {
	var run AgentRun
	err := q.QueryRow(ctx, agentRunQuery(coding, details)+` WHERE r.id=$1::uuid`, id).Scan(&run.ID, &run.User, &run.Project, &run.Data)
	if errors.Is(err, pgx.ErrNoRows) {
		return run, agentRule(404, "运行不存在")
	}
	return run, err
}

// AgentRun reads a run for its owner or checks the requested project permission.
func (s *Store) AgentRun(ctx context.Context, p authz.Principal, id string, coding bool, action string) (AgentRun, error) {
	run, err := getAgentRun(ctx, s.pool, id, coding, true)
	if err != nil {
		return run, err
	}
	if run.User == p.UserID {
		return run, nil
	}
	if run.Project == nil {
		return run, authz.ErrPermissionDenied
	}
	return run, authz.EnsureProjectPermission(ctx, s, p, run.Project, authz.ResourceCodeAgent, action)
}

// ListAgentRuns lists runs owned by the caller, with optional project and repository filters.
func (s *Store) ListAgentRuns(ctx context.Context, p authz.Principal, project, repo *string, limit int, coding bool) ([]map[string]any, error) {
	if coding {
		if err := authz.EnsureProjectPermission(ctx, s, p, project, authz.ResourceCodeAgent, authz.ActionView); err != nil {
			return nil, err
		}
	}
	rows, err := s.pool.Query(ctx, agentRunQuery(coding, !coding)+` WHERE r.user_id=$1::uuid AND ($2::uuid IS NULL OR r.project_id=$2::uuid) AND ($3::uuid IS NULL OR r.repository_id=$3::uuid) ORDER BY r.created_at DESC,r.id DESC LIMIT $4`, p.UserID, project, repo, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []map[string]any{}
	for rows.Next() {
		var run AgentRun
		if err := rows.Scan(&run.ID, &run.User, &run.Project, &run.Data); err != nil {
			return nil, err
		}
		out = append(out, run.Data)
	}
	return out, rows.Err()
}

// agentValidateRunInput resolves the coding repository, checks create permission, and verifies that referenced rows belong to the resolved project.
func agentValidateRunInput(ctx context.Context, tx pgx.Tx, p authz.Principal, in *AgentRunInput, coding, projectRoute bool) error {
	var err error
	if coding {
		if projectRoute {
			if err := authz.EnsureProjectPermission(ctx, tx, p, in.Project, authz.ResourceProjects, authz.ActionCreate); err != nil {
				return err
			}
			var count int
			var first *string
			err = tx.QueryRow(ctx, `SELECT count(*),min(id::text) FROM repositories WHERE project_id=$1::uuid`, in.Project).Scan(&count, &first)
			if err != nil {
				return err
			}
			if count == 0 {
				return agentRule(400, "项目没有关联仓库")
			}
			if count == 1 {
				in.Repository = first
			} else if in.Repository == nil {
				return agentRule(400, "项目配置了多个仓库，必须显式指定 repository_id")
			}
		}
		var project *string
		err = tx.QueryRow(ctx, `SELECT project_id::text FROM repositories WHERE id=$1::uuid FOR SHARE`, in.Repository).Scan(&project)
		if errors.Is(err, pgx.ErrNoRows) {
			return agentRule(404, "仓库不存在")
		}
		if err != nil {
			return err
		}
		if project == nil {
			return agentRule(422, "持久编码任务必须关联项目")
		}
		if err := authz.EnsureProjectPermission(ctx, tx, p, project, authz.ResourceCodeAgent, authz.ActionCreate); err != nil {
			return err
		}
		if in.Project != nil && *in.Project != *project {
			return agentRule(400, "project_id 与仓库所属项目不一致")
		}
		in.Project = project
	} else if in.Project != nil {
		if err := authz.EnsureProjectPermission(ctx, tx, p, in.Project, authz.ResourceCodeAgent, authz.ActionCreate); err != nil {
			return err
		}
	}
	if in.Project == nil && (in.Repository != nil || in.WorkItem != nil) {
		return agentRule(422, "绑定仓库或工作项时必须指定 project_id")
	}
	for _, ref := range []struct {
		id          *string
		table, name string
	}{{in.WorkItem, "work_items", "工作项"}, {in.Repository, "repositories", "仓库"}} {
		if ref.id == nil {
			continue
		}
		var id string
		err := tx.QueryRow(ctx, `SELECT id::text FROM `+ref.table+` WHERE id=$1::uuid AND project_id=$2::uuid FOR SHARE`, ref.id, in.Project).Scan(&id)
		if errors.Is(err, pgx.ErrNoRows) {
			return agentRule(422, ref.name+"不存在或不属于该项目")
		}
		if err != nil {
			return err
		}
	}
	return nil
}
