package execution

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/config"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// CodingRunTask is the checked input to an operator-configured coding executor.
type CodingRunTask struct {
	RunID, ProjectID, RepositoryID, Agent, Prompt, Workspace string
}

// CodingRunResult holds the executor summary, diff, and Git identities for one coding attempt.
type CodingRunResult struct {
	Summary, Diff, BaseRevision string
	HeadRevision, TargetTree    string
	ChangedFiles                []string
}

// AgentJobOptions configures agent execution and optional coding and approval handlers.
type AgentJobOptions struct {
	Config config.Config
	// Code runs in an isolated workspace for one attempt.
	Code func(context.Context, CodingRunTask) (CodingRunResult, error)
	// Resume applies an approved effect through the supplied transaction. External
	// effects need their own durable receipt before they can use this callback.
	Resume func(context.Context, pgx.Tx, store.ApprovalResumeBinding) (string, error)
	// PublishClient and PublishBaseURL inject the external GitHub boundary in tests.
	// Production uses outboundhttp.Client and api.github.com.
	PublishClient  func(context.Context, string) (*http.Client, error)
	PublishBaseURL string
}

// RegisterAgentJobHandlers installs the agent and coding handlers keyed by their job actions.
func RegisterAgentJobHandlers(handlers map[HandlerKey]JobHandler, db *store.Store, options AgentJobOptions) {
	handlers[HandlerKey{Action: "agent_run"}] = agentJobHandler{db: db, options: options}
	handlers[HandlerKey{Action: "coding_run"}] = agentJobHandler{db: db, options: options, coding: true}
}

type agentJobHandler struct {
	db      *store.Store
	options AgentJobOptions
	coding  bool
}

type agentJobInput struct {
	Run       string `json:"run_id"`
	CodingRun string `json:"coding_run_id"`
	Kind      string `json:"kind"`
	Hash      string `json:"input_hash"`
	User      string `json:"user_id"`
}

// Validate checks that the job action and payload match the handler variant.
func (h agentJobHandler) Validate(job Job) error {
	if (h.coding && job.Action != "coding_run") || (!h.coding && job.Action != "agent_run") {
		return ErrUnsupported
	}
	// Execute validates persisted input under the lease so malformed jobs reach a terminal state.
	return nil
}

func (h agentJobHandler) target() (string, string) {
	if h.coding {
		return "coding_agent_runs", "coding_run_id"
	}
	return "agent_runs", "agent_run_id"
}

type agentJobState struct {
	id, attemptID string
	owner         authz.Principal
	attempt       int
	goal          string
	context       *string
	codeTask      CodingRunTask
	timeout       int
	cli           store.CodingCLI
	source        string
	approvedTool  string
}

// Execute verifies the lease and run input before committing startup and invoking an executor.
func (h agentJobHandler) Execute(ctx context.Context, j Job) error {
	tx, err := h.db.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(context.WithoutCancel(ctx))
	table, lineage := h.target()
	var state agentJobState
	var runID *string
	err = tx.QueryRow(ctx, `SELECT j.`+lineage+`::text,a.id::text,a.attempt FROM execution_jobs j JOIN execution_attempts a ON a.job_id=j.id AND a.lease_token=j.lease_token WHERE j.id=$1::uuid AND j.lease_token=$2::uuid FOR UPDATE OF j`, j.ID, j.Lease.Token).Scan(&runID, &state.attemptID, &state.attempt)
	if errors.Is(err, pgx.ErrNoRows) {
		return ErrLease
	}
	if err != nil {
		return err
	}
	if runID != nil {
		state.id = *runID
	}
	fail := func(code string) error { return h.complete(ctx, tx, j, state, "failed", code, "", CodingRunResult{}) }
	if err = MarkRunningTx(ctx, tx, j.Lease); errors.Is(err, ErrCancelled) {
		return h.complete(ctx, tx, j, state, "cancelled", "cancelled", "", CodingRunResult{})
	}
	if err != nil {
		return err
	}
	var in agentJobInput
	if json.Unmarshal(j.Payload, &in) != nil || state.id == "" || in.Hash == "" {
		return fail("input_mismatch")
	}
	expected := in.Run
	if h.coding {
		expected = in.CodingRun
	}
	if expected != state.id {
		return fail("input_mismatch")
	}
	if !h.coding && in.Kind == "approval_resume" {
		return h.resumeApprovedJob(ctx, tx, j, state, in)
	}
	if code, err := h.loadAgentInitiator(ctx, tx, j, table, &state, in); err != nil {
		return err
	} else if code != "" {
		return fail(code)
	}
	if h.coding {
		if code, err := h.prepareCodingWorkspace(ctx, tx, j, &state); err != nil {
			return err
		} else if code != "" {
			return fail(code)
		}
	} else {
		_, err = tx.Exec(ctx, `UPDATE agent_runs SET attempt=$2 WHERE id=$1::uuid`, state.id, state.attempt)
		if err != nil {
			return err
		}
	}
	_, err = tx.Exec(ctx, `UPDATE `+table+` SET status='running',started_at=coalesce(started_at,now()),updated_at=now() WHERE id=$1::uuid`, state.id)
	if err != nil {
		return err
	}
	started := map[string]any{"status": "running"}
	if j.ProjectID == "" {
		started["project_budget"] = "skipped_no_project"
	}
	seq, err := store.AppendAgentRunEventTx(ctx, tx, state.id, state.attempt, "started", started)
	if err != nil {
		return err
	}
	if err = tx.Commit(ctx); err != nil {
		return err
	}
	h.db.NotifyRunEvent(ctx, state.id, seq)
	return h.runStartedAgentJob(ctx, j, state, in.Hash)
}

// resumeApprovedJob validates the approval binding and isolates its effect in a savepoint.
func (h agentJobHandler) resumeApprovedJob(ctx context.Context, tx pgx.Tx, j Job, state agentJobState, in agentJobInput) error {
	fail := func(code string) error { return h.complete(ctx, tx, j, state, "failed", code, "", CodingRunResult{}) }
	window := time.Duration(h.options.Config.ApprovalWindowHours) * time.Hour
	if window == 0 {
		window = 24 * time.Hour
	}
	binding, err := store.ValidateApprovalResumeTx(ctx, tx, j.ProjectID, j.Payload, window, time.Now())
	var rejected store.ApprovalResumeRejection
	if errors.As(err, &rejected) {
		// A tampered resume job must leave the original waiting run intact.
		state.id = ""
		return fail(rejected.Code)
	}
	if err != nil {
		return err
	}
	if binding.Tool == "open_pr" && !binding.RemotePublish {
		state.id = ""
		return fail("remote_publish_not_authorized")
	}
	resume := h.options.Resume
	if binding.Tool == "open_pr" {
		resume = h.applyApprovedPublication
	} else if resume == nil {
		resume = h.applyApprovedWorkItem
	}
	resumeTx, err := tx.Begin(ctx)
	if err != nil {
		return err
	}
	answer, err := resume(ctx, resumeTx, binding)
	if err != nil {
		if rollbackErr := resumeTx.Rollback(ctx); rollbackErr != nil {
			return rollbackErr
		}
		state.id = ""
		return fail("approval_effect_failed")
	}
	if err = resumeTx.Commit(ctx); err != nil {
		return err
	}
	state.approvedTool = binding.Tool
	_, err = tx.Exec(ctx, `INSERT INTO agent_run_steps(id,run_id,index,tool,arguments_json,observation,step_status,job_id,attempt_id,input_hash,effect_attempt_id,effect_receipt) SELECT gen_random_uuid(),$1::uuid,coalesce(max(index),0)+1,$2,$3::json::text,$4,'completed',$5::uuid,$6::uuid,$7,$6::uuid,json_build_object('approval_id',$8::text,'observation',$4::text) FROM agent_run_steps WHERE run_id=$1::uuid`, state.id, binding.Tool, binding.Arguments, answer, j.ID, state.attemptID, in.Hash, binding.ApprovalID)
	if err != nil {
		return err
	}
	return h.complete(ctx, tx, j, state, "succeeded", "", answer, CodingRunResult{})
}

// loadAgentInitiator locks the run, verifies its input binding, and checks current project access.
func (h agentJobHandler) loadAgentInitiator(ctx context.Context, tx pgx.Tx, j Job, table string, state *agentJobState, in agentJobInput) (string, error) {
	var hash *string
	var role string
	var active bool
	fields := `r.goal,r.context`
	destinations := []any{&state.goal, &state.context}
	if h.coding {
		fields = `coalesce(r.repository_id::text,''),r.agent_name,r.prompt,coalesce(r.timeout_seconds,1800)`
		destinations = []any{&state.codeTask.RepositoryID, &state.codeTask.Agent, &state.codeTask.Prompt, &state.timeout}
	}
	args := append([]any{&state.owner.UserID, &hash, &role, &active}, destinations...)
	err := tx.QueryRow(ctx, `SELECT r.user_id::text,r.input_version,u.role,u.is_active,`+fields+` FROM `+table+` r JOIN users u ON u.id=r.user_id WHERE r.id=$1::uuid AND r.project_id IS NOT DISTINCT FROM nullif($2,'')::uuid AND ($2<>'' OR (r.repository_id IS NULL AND r.work_item_id IS NULL)) FOR UPDATE OF r`, state.id, j.ProjectID).Scan(args...)
	if errors.Is(err, pgx.ErrNoRows) {
		return "initiator_missing", nil
	}
	if err != nil {
		return "", err
	}
	if hash == nil || *hash != in.Hash || in.User != state.owner.UserID {
		return "input_mismatch", nil
	}
	if !active {
		return "initiator_missing", nil
	}
	state.owner.IsAdmin = role == "admin"
	if j.ProjectID != "" {
		err = authz.EnsureProjectPermission(ctx, tx, state.owner, &j.ProjectID, authz.ResourceCodeAgent, authz.ActionCreate)
	}
	if errors.Is(err, authz.ErrPermissionDenied) || errors.Is(err, authz.ErrNotProjectMember) || errors.Is(err, authz.ErrProjectNotFound) {
		return "permission_revoked", nil
	}
	if err != nil {
		return "", err
	}
	return "", nil
}

func (h agentJobHandler) prepareCodingWorkspace(ctx context.Context, tx pgx.Tx, j Job, state *agentJobState) (string, error) {
	if h.options.Config.WorkspaceRoot == "" {
		return "coding_executor_unavailable", nil
	}
	var valid bool
	err := tx.QueryRow(ctx, `SELECT EXISTS (SELECT 1 FROM repositories WHERE id=nullif($1,'')::uuid AND project_id=$2::uuid)`, state.codeTask.RepositoryID, j.ProjectID).Scan(&valid)
	if err != nil {
		return "", err
	}
	if !valid {
		return "repository_missing", nil
	}
	if h.options.Code == nil {
		catalog, _ := store.CodingCLIConfig()
		state.cli = catalog[state.codeTask.Agent]
		if !state.cli.Available() {
			return "coding_executor_unavailable", nil
		}
		if err = tx.QueryRow(ctx, `SELECT coalesce(local_path,'') FROM repositories WHERE id=$1::uuid AND project_id=$2::uuid`, state.codeTask.RepositoryID, j.ProjectID).Scan(&state.source); err != nil {
			return "", err
		}
	}
	root, err := filepath.Abs(h.options.Config.WorkspaceRoot)
	if err != nil {
		return "", err
	}
	state.codeTask.RunID, state.codeTask.ProjectID = state.id, j.ProjectID
	state.codeTask.Workspace = filepath.Join(root, state.id, state.attemptID)
	if err = os.MkdirAll(state.codeTask.Workspace, 0700); err != nil {
		return "workspace_unavailable", nil
	}
	_, err = tx.Exec(ctx, `UPDATE execution_attempts SET workspace_path=$2 WHERE id=$1::uuid`, state.attemptID, state.codeTask.Workspace)
	if err != nil {
		return "", err
	}
	_, err = tx.Exec(ctx, `UPDATE coding_agent_runs SET workspace_path=$2 WHERE id=$1::uuid`, state.id, state.codeTask.Workspace)
	if err != nil {
		return "", err
	}
	return "", nil
}

func (h agentJobHandler) runStartedAgentJob(ctx context.Context, j Job, state agentJobState, hash string) error {
	var err error
	var result CodingRunResult
	var answer, code string
	if h.coding {
		task, cancel := context.WithTimeout(ctx, time.Duration(state.timeout)*time.Second)
		if h.options.Code != nil {
			result, err = h.options.Code(task, state.codeTask)
		} else {
			result, err = executeCodingCLI(task, state.codeTask, state.cli, state.source)
		}
		if task.Err() != nil {
			err = task.Err()
		}
		cancel()
		code = "coding_executor_failed"
	} else {
		answer, err = h.completeAgentGoal(ctx, j, state, hash)
		if errors.Is(err, errAgentWaiting) {
			return nil
		}
		code = "provider_unavailable"
		var providerErr *ai.Error
		if errors.As(err, &providerErr) && providerErr.StatusCode() < 500 {
			code = "provider_rejected"
		}
	}
	outcome := "succeeded"
	if err != nil {
		outcome = "failed"
	} else {
		code = ""
	}
	if errors.Is(err, context.DeadlineExceeded) {
		code = "provider_timeout"
	}
	return h.finishAgentJob(ctx, j, state, outcome, code, answer, result)
}

// finishAgentJob rechecks the lease before recording artifacts and the terminal result.
func (h agentJobHandler) finishAgentJob(ctx context.Context, j Job, state agentJobState, outcome, code, answer string, result CodingRunResult) error {
	finish, cancel := context.WithTimeout(context.WithoutCancel(ctx), 5*time.Second)
	defer cancel()
	terminal, err := h.db.Begin(finish)
	if err != nil {
		return err
	}
	defer terminal.Rollback(finish)
	if err = EnsureLease(finish, terminal, j.Lease, true); errors.Is(err, ErrCancelled) {
		outcome, code = "cancelled", "cancelled"
	} else if err != nil {
		return err
	}
	if outcome == "succeeded" && h.coding && result.Diff != "" {
		root := h.options.Config.DeliveryArtifactRoot
		if root == "" {
			root = filepath.Join(h.options.Config.WorkspaceRoot, "artifacts")
		}
		operation := fmt.Sprintf("coding:%s:%d", state.id, state.attempt)
		var base *string
		if result.BaseRevision != "" {
			base = &result.BaseRevision
		}
		var head, tree *string
		if result.HeadRevision != "" {
			head = &result.HeadRevision
		}
		if result.TargetTree != "" {
			tree = &result.TargetTree
		}
		receipt, err := h.db.StoreDeliveryArtifact(finish, state.owner, root, store.DeliveryArtifactInput{Project: j.ProjectID, Run: &state.id, AttemptID: &state.attemptID, Attempt: state.attempt, Operation: &operation, Kind: "diff", Content: []byte(result.Diff), Trust: "trusted_runner", Base: base, Head: head, Tree: tree})
		if err != nil {
			outcome, code = "failed", "artifact_store_failed"
		} else {
			_, err = store.AppendAgentRunEventTx(finish, terminal, state.id, state.attempt, "artifact", map[string]any{"artifact_id": receipt.ID})
			if err != nil {
				return err
			}
		}
	}
	return h.complete(finish, terminal, j, state, outcome, code, answer, result)
}

// complete records the attempt outcome, updates the run, and commits the transaction before notifying listeners.
func (h agentJobHandler) complete(ctx context.Context, tx pgx.Tx, j Job, state agentJobState, outcome, code, answer string, result CodingRunResult) error {
	if err := CompleteTx(ctx, tx, j.Lease, outcome, code, code); err != nil {
		return err
	}
	var seq int64
	if state.id != "" {
		status := outcome
		if outcome == "succeeded" {
			status = "completed"
		}
		var err error
		if h.coding {
			files, err := json.Marshal(result.ChangedFiles)
			if err != nil {
				return err
			}
			if outcome != "succeeded" {
				result = CodingRunResult{}
				files = []byte("null")
			}
			if _, err := tx.Exec(ctx, `UPDATE coding_agent_runs SET status=$2,summary=nullif($3,''),diff=nullif($4,''),base_revision=coalesce(nullif($5,''),base_revision),changed_files=$6,error=nullif($7,''),finished_at=now(),updated_at=now() WHERE id=$1::uuid`, state.id, status, result.Summary, result.Diff, result.BaseRevision, string(files), code); err != nil {
				return err
			}
			if _, err := tx.Exec(ctx, `INSERT INTO coding_agent_run_events(id,run_id,seq,kind,payload) SELECT gen_random_uuid(),$1::uuid,coalesce(max(seq),0)+1,$2::text,json_build_object('status',$2::text,'error',nullif($3,''))::text FROM coding_agent_run_events WHERE run_id=$1::uuid`, state.id, status, code); err != nil {
				return err
			}
		} else {
			if _, err = tx.Exec(ctx, `UPDATE agent_runs SET status=$2,answer=nullif($3,''),step_count=(SELECT count(*) FROM agent_run_steps WHERE run_id=$1::uuid),finished_at=now(),updated_at=now() WHERE id=$1::uuid`, state.id, status, answer); err != nil {
				return err
			}
		}
		payload := map[string]any{"status": status}
		if code != "" {
			payload["error_code"] = code
		}
		if state.approvedTool != "" {
			payload["tool"] = state.approvedTool
		}
		event := status
		if !h.coding {
			switch status {
			case "completed":
				event = "done"
				payload["answer"] = answer
			case "failed":
				event = "error"
			}
		}
		seq, err = store.AppendAgentRunEventTx(ctx, tx, state.id, state.attempt, event, payload)
		if err != nil {
			return err
		}
	}
	if err := tx.Commit(ctx); err != nil {
		return err
	}
	if seq > 0 {
		h.db.NotifyRunEvent(ctx, state.id, seq)
	}
	return nil
}

// RecoverTx reconciles the run with a recovered job inside the caller’s transaction.
func (h agentJobHandler) RecoverTx(ctx context.Context, tx pgx.Tx, j Job) error {
	table, lineage := h.target()
	var id *string
	var canceled bool
	if err := tx.QueryRow(ctx, `SELECT `+lineage+`::text,cancel_requested FROM execution_jobs WHERE id=$1::uuid AND lease_token=$2::uuid AND lease_owner=$3 AND lease_expires_at<=clock_timestamp()`, j.ID, j.Lease.Token, j.Lease.Owner).Scan(&id, &canceled); err != nil {
		return err
	}
	status, code := "failed", "lease_expired"
	if canceled {
		status, code = "cancelled", "cancelled"
	}
	if err := closeExpiredAttempt(ctx, tx, j.ID, j.Lease.Token, code, status); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `UPDATE execution_jobs SET status=$2::text,error_code=$3,finished_cancel=CASE WHEN $2::text='cancelled' THEN clock_timestamp() END,updated_at=now() WHERE id=$1::uuid`, j.ID, status, code); err != nil {
		return err
	}
	if err := audit(ctx, tx, j.ID, "execution_"+status, map[string]any{"code": code}); err != nil {
		return err
	}
	if id == nil {
		return nil
	}
	var input agentJobInput
	_ = json.Unmarshal(j.Payload, &input)
	if input.Kind == "approval_resume" && !canceled {
		return nil
	}
	if _, err := tx.Exec(ctx, `UPDATE `+table+` SET status=$2,finished_at=now(),updated_at=now() WHERE id=$1::uuid`, *id, status); err != nil {
		return err
	}
	_, err := store.AppendAgentRunEventTx(ctx, tx, *id, j.Attempt, status, map[string]any{"status": status, "error_code": code})
	return err
}
