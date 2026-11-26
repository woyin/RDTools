package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// DefectRootCauseCreate creates a root cause analysis draft for a defect.
func (s *Store) DefectRootCauseCreate(ctx context.Context, p authz.Principal, itemID, logs, steps string, chat func(context.Context, []ai.Message, int) (ai.Completion, error)) (map[string]any, error) {
	var project, title string
	var description *string
	var revision int
	err := s.pool.QueryRow(ctx, `SELECT project_id::text,title,description,revision FROM work_items WHERE id=$1::uuid`, itemID).Scan(&project, &title, &description, &revision)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, RuleError{Status: 404, Detail: "缺陷事项不存在"}
	}
	if err != nil {
		return nil, err
	}
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, &project, authz.ResourceWorkItems, authz.ActionView); err != nil {
		return nil, err
	}
	orNone := func(v string) string {
		if v == "" {
			return "无"
		}
		return v
	}
	desc := "无"
	if description != nil {
		desc = orNone(*description)
	}
	prompt := fmt.Sprintf("请对缺陷进行根本原因分析：\n缺陷标题：%s\n描述：%s\n重现步骤：%s\n相关日志：%s\n请明确区分【已证实事实】与【排查假设】，并给出推荐的根本原因和修复建议。", title, desc, orNone(steps), orNone(logs))
	completion, err := chat(ctx, []ai.Message{{Role: "user", Content: prompt}}, 4096)
	if err != nil {
		return nil, err
	}
	facts := []string{"无日志", "缺少重现步骤"}
	if logs != "" {
		facts[0] = "已提供报错日志"
	}
	if steps != "" {
		facts[1] = "已提供复现步骤"
	}
	hypotheses := []string{"代码逻辑异常或外部依赖调用超时"}
	root := []rune(completion.Content)
	if len(root) > 300 {
		root = root[:300]
	}
	remediation := "按照排查建议修复并补充回归测试"
	payload, err := json.Marshal(map[string]any{"analysis": completion.Content, "facts": facts, "hypotheses": hypotheses, "root_cause": string(root), "remediation_plan": remediation, "work_item_id": itemID, "source_revision": revision})
	if err != nil {
		return nil, err
	}
	var draftID string
	err = s.pool.QueryRow(ctx, `INSERT INTO ai_drafts(id,project_id,kind,created_by,payload,source_ref,source_revision,status,revision,generation_mode,payload_schema_version,prompt_version,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,'defect_analysis',$2::uuid,$3::json,$4,$5,'pending',1,'evidence_linked_chat',1,'unknown',now(),now()) RETURNING id::text`, project, p.UserID, string(payload), "work_item:"+itemID, revision).Scan(&draftID)
	if err != nil {
		return nil, err
	}
	return map[string]any{"draft_id": draftID, "work_item_id": itemID, "project_id": project, "status": "pending", "revision": 1, "facts": facts, "hypotheses": hypotheses, "root_cause": string(root), "remediation_plan": remediation}, nil
}

// DefectRootCauseAdopt adopts a reviewed root cause draft through the draft decision workflow.
func (s *Store) DefectRootCauseAdopt(ctx context.Context, p authz.Principal, id string, revision int, root, plan string) (map[string]any, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	draft, err := scanAIDraftRow(tx.QueryRow(ctx, aiDraftSelect+` WHERE id=$1::uuid FOR UPDATE`, id))
	if errors.Is(err, ErrNotFound) {
		return nil, RuleError{Status: 404, Detail: "根因分析草稿不存在"}
	}
	if err != nil {
		return nil, err
	}
	if draft.Kind != "defect_analysis" {
		return nil, RuleError{Status: 404, Detail: "根因分析草稿不存在"}
	}
	if err := authz.EnsureProjectPermission(ctx, tx, p, &draft.ProjectID, authz.ResourceWorkItems, authz.ActionEdit); err != nil {
		return nil, err
	}
	payload, err := draftPayloadMap(draft)
	if err != nil {
		return nil, err
	}
	itemID, _ := payload["work_item_id"].(string)
	var exists bool
	if err := tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM work_items WHERE id=$1::uuid AND project_id=$2::uuid)`, itemID, draft.ProjectID).Scan(&exists); err != nil {
		return nil, err
	}
	if !exists {
		return nil, RuleError{Status: 404, Detail: "关联缺陷事项不存在"}
	}
	if draft.Status != "pending" {
		return nil, RuleError{Status: 409, Detail: "草稿已被处理，不能重复决策"}
	}
	if draft.Revision != revision {
		return nil, RuleError{Status: 409, Detail: "草稿已被其他人更新，请刷新后重试"}
	}
	noteRoot := []rune(root)
	if len(noteRoot) > 50 {
		noteRoot = noteRoot[:50]
	}
	note := "采纳根因分析: " + string(noteRoot)
	input := DecisionInput{Decision: "accept", ExpectedRevision: revision, Note: &note}
	if _, err := tx.Exec(ctx, `UPDATE ai_drafts SET status='accepted',decision_note=$2,revision=revision+1,updated_at=now() WHERE id=$1::uuid`, id, note); err != nil {
		return nil, err
	}
	addition := "\n\n### 经审阅采纳的根本原因分析\n" + root + "\n\n**修复方案**：" + plan
	if _, err := tx.Exec(ctx, `UPDATE work_items SET description=COALESCE(description,'')||$2,revision=revision+1,updated_at=now() WHERE id=$1::uuid`, itemID, addition); err != nil {
		return nil, err
	}
	ids, _ := json.Marshal([]string{itemID})
	var receipt string
	if err := tx.QueryRow(ctx, `INSERT INTO ai_draft_adoptions(id,draft_id,request_hash,decision,decided_by,created_case_ids,feedback,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2,true,$3::uuid,$4::json,$5,now(),now()) RETURNING id::text`, id, decisionHash(id, input), p.UserID, string(ids), note).Scan(&receipt); err != nil {
		return nil, err
	}
	if err := writeDraftDecisionLedger(ctx, tx, draft, input); err != nil {
		return nil, err
	}
	if err := writeDraftDecisionAudit(ctx, tx, p, draft, input); err != nil {
		return nil, err
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, err
	}
	return map[string]any{"replayed": false, "receipt_id": receipt, "created": []map[string]any{{"kind": "work_item", "id": itemID}}}, nil
}
