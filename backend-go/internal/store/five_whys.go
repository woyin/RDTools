package store

import (
	"context"
	"errors"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"math"
	"strconv"
	"strings"
)

const fiveAnalysisSQL = `SELECT to_jsonb(a)||jsonb_build_object('why_chain',coalesce((SELECT jsonb_agg(to_jsonb(w)-'analysis_id'-'created_at'-'updated_at' ORDER BY level) FROM why_steps w WHERE analysis_id=a.id),'[]'::jsonb),'actions',coalesce((SELECT jsonb_agg(to_jsonb(c)-'analysis_id'-'created_at'-'updated_at') FROM corrective_actions c WHERE analysis_id=a.id),'[]'::jsonb),'participants',coalesce((SELECT jsonb_agg(jsonb_build_object('id',p.id,'user_id',p.user_id,'role',p.role)) FROM analysis_participants p WHERE analysis_id=a.id),'[]'::jsonb)) FROM five_whys_analyses a `

func fiveInsert(ctx context.Context, tx pgx.Tx, table string, b WikiObject, fields []string) (WikiObject, error) {
	columns := `id,created_at,updated_at`
	values := `gen_random_uuid(),now(),now()`
	args := []any{}
	for _, f := range fields {
		if v, ok := b[f]; ok {
			columns += "," + f
			args = append(args, v)
			values += fmtFive(len(args))
		}
	}
	return wikiOne(ctx, tx, `INSERT INTO `+table+` AS t (`+columns+`) VALUES (`+values+`) RETURNING to_jsonb(t)`, args...)
}
func fmtFive(n int) string { return ",$" + strconv.Itoa(n) }

// FiveWhys checks project permission for the requested operation and runs the analysis or child operation in one transaction.
func (s *Store) FiveWhys(ctx context.Context, p authz.Principal, op, id, child string, b WikiObject) (any, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	pid := id
	if op == "create" {
		pid, _ = b["project_id"].(string)
	} else if op != "list" && op != "summary" {
		err = tx.QueryRow(ctx, `SELECT project_id::text FROM five_whys_analyses WHERE id=$1::uuid`, id).Scan(&pid)
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, RuleError{Status: 404, Detail: "分析记录不存在"}
		}
		if err != nil {
			return nil, err
		}
	}
	action := authz.ActionEdit
	if op == "list" || op == "get" || op == "summary" || op == "suggest" {
		action = authz.ActionView
	}
	if op == "delete" {
		action = authz.ActionDelete
	}
	if err = authz.EnsureProjectPermission(ctx, tx, p, &pid, authz.ResourceProjects, action); err != nil {
		return nil, err
	}
	var out any
	switch op {
	case "list":
		status, _ := b["status_"].(string)
		out, err = wikiMany(ctx, tx, fiveAnalysisSQL+` WHERE a.project_id=$1::uuid AND ($2='' OR a.status=$2) ORDER BY a.created_at DESC`, pid, status)
	case "get", "suggest":
		out, err = wikiOne(ctx, tx, fiveAnalysisSQL+` WHERE a.id=$1::uuid`, id)
	case "create":
		out, err = fiveWhysCreateAnalysis(ctx, tx, id, p.UserID, b)
	case "update":
		err = wikiUpdate(ctx, tx, "five_whys_analyses", id, b, strings.Fields("title description status problem_statement occurrence_context root_cause_category root_cause_summary"))
		if err == nil {
			out, err = wikiOne(ctx, tx, fiveAnalysisSQL+` WHERE a.id=$1::uuid`, id)
		}
	case "delete":
		for _, table := range []string{"why_steps", "corrective_actions", "analysis_participants"} {
			if _, err = tx.Exec(ctx, `DELETE FROM `+table+` WHERE analysis_id=$1::uuid`, id); err != nil {
				return nil, err
			}
		}
		_, err = tx.Exec(ctx, `DELETE FROM five_whys_analyses WHERE id=$1::uuid`, id)
	case "summary":
		out, err = fiveWhysProjectSummary(ctx, tx, pid)
	default:
		out, err = fiveWhysMutateChild(ctx, tx, op, id, child, b)
	}
	if err != nil {
		return nil, err
	}
	return out, tx.Commit(ctx)
}

// fiveWhysMutateChild scopes child writes to the authorized analysis in the caller’s transaction.
func fiveWhysMutateChild(ctx context.Context, tx pgx.Tx, op, id, child string, b WikiObject) (any, error) {
	var out any
	var err error
	kind, mode, _ := strings.Cut(op, "-")
	table, detail, fields := "", "", ""
	switch kind {
	case "whys":
		table = "why_steps"
		detail = "步骤不存在"
		fields = "question answer evidence is_root_cause"
	case "actions":
		table = "corrective_actions"
		detail = "纠正措施不存在"
		fields = "title description assignee_id due_date status priority completed_at"
	case "participants":
		table = "analysis_participants"
		detail = "参与者不存在"
		fields = "user_id role"
	}
	var entity WikiObject
	if mode == "create" {
		b["analysis_id"] = id
		if kind == "whys" {
			b["ai_suggested"] = false
			fields += " level ai_suggested"
		}
		if kind == "actions" {
			fields += " target_why_level"
		}
		entity, err = fiveInsert(ctx, tx, table, b, strings.Fields("analysis_id "+fields))
	} else {
		entity, err = wikiOne(ctx, tx, `SELECT to_jsonb(t) FROM `+table+` t WHERE id=$1::uuid AND analysis_id=$2::uuid FOR UPDATE`, child, id)
		var rule RuleError
		if errors.As(err, &rule) && rule.Status == 404 {
			return nil, RuleError{Status: 404, Detail: detail}
		}
		if err != nil {
			return nil, err
		}
		if mode == "delete" {
			_, err = tx.Exec(ctx, `DELETE FROM `+table+` WHERE id=$1::uuid`, child)
		} else {
			err = wikiUpdate(ctx, tx, table, child, b, strings.Fields(fields))
			if err == nil {
				entity, err = wikiOne(ctx, tx, `SELECT to_jsonb(t) FROM `+table+` t WHERE id=$1::uuid`, child)
			}
		}
	}
	if mode != "delete" && err == nil {
		switch kind {
		case "whys":
			if mode == "create" {
				out = WikiObject{"id": entity["id"], "level": entity["level"], "question": entity["question"], "answer": entity["answer"], "evidence": entity["evidence"], "is_root_cause": entity["is_root_cause"]}
			} else {
				out = WikiObject{"id": entity["id"], "level": entity["level"]}
			}
		case "actions":
			out = WikiObject{"id": entity["id"], "title": entity["title"], "status": entity["status"]}
		case "participants":
			out = WikiObject{"id": entity["id"]}
		}
	}
	return out, err
}

func fiveWhysCreateAnalysis(ctx context.Context, tx pgx.Tx, id, user string, b WikiObject) (any, error) {
	var out any
	b["status"] = "in_progress"
	a, err := fiveInsert(ctx, tx, "five_whys_analyses", b, strings.Fields("project_id title description status problem_statement occurrence_context linked_entity_type linked_entity_id"))
	if err != nil {
		return nil, err
	}
	id = a["id"].(string)
	if steps, ok := b["why_steps"].([]any); ok {
		for _, v := range steps {
			step := v.(map[string]any)
			step["analysis_id"] = id
			step["ai_suggested"] = false
			if _, err = fiveInsert(ctx, tx, "why_steps", step, strings.Fields("analysis_id level question answer evidence is_root_cause ai_suggested")); err != nil {
				return nil, err
			}
		}
	}
	_, err = fiveInsert(ctx, tx, "analysis_participants", WikiObject{"analysis_id": id, "user_id": user, "role": "facilitator"}, strings.Fields("analysis_id user_id role"))
	if err == nil {
		out, err = wikiOne(ctx, tx, fiveAnalysisSQL+` WHERE a.id=$1::uuid`, id)
	}
	return out, err
}

func fiveWhysProjectSummary(ctx context.Context, tx pgx.Tx, pid string) (WikiObject, error) {
	all, err := wikiMany(ctx, tx, fiveAnalysisSQL+` WHERE a.project_id=$1::uuid`, pid)
	byStatus, byCategory := map[string]int{}, map[string]int{}
	steps, open := 0, 0
	for _, a := range all {
		byStatus[a["status"].(string)]++
		if category, ok := a["root_cause_category"].(string); ok && category != "" {
			byCategory[category]++
		}
		steps += len(a["why_chain"].([]any))
		for _, v := range a["actions"].([]any) {
			if v.(map[string]any)["status"] != "done" {
				open++
			}
		}
	}
	avg := 0.0
	if len(all) > 0 {
		avg = math.Round(float64(steps)*10/float64(len(all))) / 10
	}
	return WikiObject{"project_id": pid, "total_analyses": len(all), "by_status": byStatus, "by_root_cause_category": byCategory, "avg_whys_per_analysis": avg, "open_actions": open}, err
}
