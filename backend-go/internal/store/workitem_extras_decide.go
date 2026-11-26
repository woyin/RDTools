package store

import (
	"context"
	"encoding/json"
	"sort"
	"strings"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// ExtraDraftDecision is one draft ID with its accept or reject input.
type ExtraDraftDecision struct {
	ID    string
	Input DecisionInput
}

// DecideWorkItemExtraDrafts accepts or rejects a batch of drafts of one kind in
// a single transaction. Lock order: draft rows FOR UPDATE in sorted ID order,
// then per request the source work item row FOR UPDATE. Permission: edit on
// work items (create for intake, view for an adopted text draft), and all
// drafts must belong to one project. Any failure rolls back the whole batch.
func (s *Store) DecideWorkItemExtraDrafts(ctx context.Context, p authz.Principal, kind string, requests []ExtraDraftDecision) ([]DecisionOutcome, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	// Lock the draft rows in a consistent order across overlapping batches.
	ids := make([]string, 0, len(requests))
	for _, request := range requests {
		ids = append(ids, request.ID)
	}
	sort.Strings(ids)
	drafts := make(map[string]RefinementDraft, len(ids))
	project := ""
	for _, id := range ids {
		draft, err := scanAIDraftRow(tx.QueryRow(ctx, aiDraftSelect+` WHERE id=$1::uuid FOR UPDATE`, id))
		if err != nil {
			return nil, err
		}
		if draft.Kind != kind {
			if kind == "intake" && len(ids) == 1 {
				return nil, aiRefusal(422, "不是 Intake 草稿")
			}
			return nil, ErrNotFound
		}
		permission := authz.ActionEdit
		if kind == "intake" {
			permission = authz.ActionCreate
			// An adopted text draft now points to its result. Its original source
			// is still identified by source_revision, which is nil for text intake.
			if draft.SourceRevision != nil {
				permission = authz.ActionView
			}
		}
		if err = authz.EnsureProjectPermission(ctx, tx, p, &draft.ProjectID, authz.ResourceWorkItems, permission); err != nil {
			return nil, err
		}
		if project != "" && project != draft.ProjectID {
			return nil, aiRefusal(422, "批量采纳的草稿必须属于同一项目")
		}
		project = draft.ProjectID
		drafts[id] = draft
	}
	outcomes := make([]DecisionOutcome, 0, len(requests))
	for _, request := range requests {
		result, err := s.decideExtraDraftTx(ctx, tx, p, drafts[request.ID], request.Input)
		if err != nil {
			return nil, err
		}
		outcomes = append(outcomes, result)
	}
	return outcomes, tx.Commit(ctx)
}

// decideExtraDraftTx decides one draft inside the caller's transaction. The
// draft row is already locked FOR UPDATE. Idempotency: a repeated OperationID
// with the same request hash replays the stored receipt. CAS: the draft must
// be pending and at ExpectedRevision; the claim UPDATE re-checks both. On
// accept it locks the source work item and applies the kind-specific change.
// It then writes the ai_draft_adoptions receipt, the decision ledger row and
// the audit row.
func (s *Store) decideExtraDraftTx(ctx context.Context, tx pgx.Tx, p authz.Principal, draft RefinementDraft, input DecisionInput) (DecisionOutcome, error) {
	outcome := DecisionOutcome{Created: []map[string]any{}}
	source := wiExtraDraftSource(draft)
	if draft.Kind == "work_item_triage" {
		outcome.WorkItemID = source
	}
	hash := decisionHash(draft.ID, input)
	if input.OperationID != "" {
		replay, err := replayDraftReceipt(ctx, tx, draft.ID, input.OperationID, hash)
		if err != nil {
			return outcome, err
		}
		if replay != nil {
			replay.WorkItemID = outcome.WorkItemID
			if draft.Kind == "intake" && len(replay.Created) > 0 {
				replay.WorkItemID = replay.Created[0]["id"].(string)
			}
			return *replay, nil
		}
	}
	if draft.Status != "pending" {
		return outcome, aiRefusal(409, "草稿已被处理，不能重复决策")
	}
	if draft.Revision != input.ExpectedRevision {
		return outcome, aiRefusal(409, "草稿已被其他人更新，请刷新后重试")
	}
	payload, err := draftPayloadMap(draft)
	if err != nil {
		return outcome, err
	}
	if draft.Kind == "intake" && payload["reviewed_revision"] != float64(input.ExpectedRevision) {
		return outcome, aiRefusal(409, "草稿尚未审阅；请先保存当前版本的审阅结果")
	}
	accepted := input.Decision == "accept"
	status := "rejected"
	if accepted {
		status = "accepted"
	}
	claim, err := tx.Exec(ctx, `UPDATE ai_drafts SET status=$2,decision_note=$3,revision=revision+1,updated_at=now() WHERE id=$1::uuid AND status='pending' AND revision=$4`, draft.ID, status, input.Note, input.ExpectedRevision)
	if err != nil {
		return outcome, err
	}
	if claim.RowsAffected() != 1 {
		return outcome, aiRefusal(409, "草稿已被其他人更新，请刷新后重试")
	}
	if accepted {
		if err = s.wiExtraAdoptDraft(ctx, tx, p, draft, payload, source, input, &outcome); err != nil {
			return outcome, err
		}
	}
	ids := make([]string, 0, len(outcome.Created))
	for _, row := range outcome.Created {
		ids = append(ids, row["id"].(string))
	}
	if err = tx.QueryRow(ctx, `INSERT INTO ai_draft_adoptions(id,draft_id,operation_id,request_hash,decision,decided_by,created_case_ids,feedback,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2,$3,$4,$5::uuid,$6::json,$7,now(),now()) RETURNING id::text`, draft.ID, nullableString(input.OperationID), hash, accepted, p.UserID, ids, input.Note).Scan(&outcome.ReceiptID); err != nil {
		return outcome, err
	}
	ledgerDraft := draft
	// The actor in the decision ledger is the reviewer, even when a different user generated the draft.
	ledgerDraft.CreatedBy = p.UserID
	if err = writeDraftDecisionLedger(ctx, tx, ledgerDraft, input); err != nil {
		return outcome, err
	}
	selected := []string{}
	if accepted {
		selected = append(selected, input.SelectedFields...)
		sort.Strings(selected)
	}
	return outcome, s.insertAudit(ctx, tx, p.UserID, "ai_draft.decision", draft.ID, auditPayload{
		Entrypoint: "http", ChangedFields: []string{}, Extra: map[string]any{
			"kind": draft.Kind, "decision": input.Decision, "selected_fields": selected, "adopted_fields_count": len(selected),
		},
	})
}

// wiExtraDraftSource returns the source work item ID from the draft's
// "work_item:<id>" reference, or an empty string when it is not a valid UUID.
func wiExtraDraftSource(draft RefinementDraft) string {
	if draft.SourceRef == nil {
		return ""
	}
	source, _ := strings.CutPrefix(*draft.SourceRef, "work_item:")
	if !automationUUID(source) {
		return ""
	}
	return source
}

// wiExtraAdoptDraft locks the source item (when there is one) and applies the
// kind-specific adoption. It appends the created work items to outcome and sets
// outcome.WorkItemID for intake drafts.
func (s *Store) wiExtraAdoptDraft(ctx context.Context, tx pgx.Tx, p authz.Principal, draft RefinementDraft, payload map[string]any, source string, input DecisionInput, outcome *DecisionOutcome) error {
	var item WorkItem
	var err error
	if source != "" {
		item, err = lockExtraDraftSource(ctx, tx, p, draft, source)
		if err != nil {
			return err
		}
	} else if draft.Kind != "intake" || draft.SourceRevision != nil {
		return aiRefusal(409, "草稿来源事项无效")
	}
	var ids []string
	switch draft.Kind {
	case "work_item_triage":
		ids, err = s.applyExtraTriage(ctx, tx, p, item, draft, payload, input.SelectedFields)
	case "work_item_decomposition":
		ids, err = s.applyExtraDecomposition(ctx, tx, p, item, draft, payload, input.SelectedFields)
	case "intake":
		outcome.WorkItemID, err = s.applyExtraIntake(ctx, tx, p, item, draft, payload, input.ExpectedRevision)
		ids = []string{outcome.WorkItemID}
	}
	if err != nil {
		return err
	}
	for _, id := range ids {
		outcome.Created = append(outcome.Created, map[string]any{"id": id, "kind": "work_item"})
	}
	return nil
}

// lockExtraDraftSource locks the source work item FOR UPDATE and checks edit
// access, the draft source revision and (for non-intake drafts) the source
// content hash. A stale source returns a 409 refusal.
func lockExtraDraftSource(ctx context.Context, tx pgx.Tx, p authz.Principal, draft RefinementDraft, id string) (WorkItem, error) {
	item, err := scanWorkItemRow(tx.QueryRow(ctx, workItemSelect+` WHERE w.id=$1::uuid FOR UPDATE OF w`, id))
	if err != nil {
		return item, err
	}
	if err = EnsureWorkItemAccess(ctx, tx, p.UserID, p.IsAdmin, item, authz.ActionEdit); err != nil {
		return item, err
	}
	if draft.SourceRevision == nil || item.Revision != *draft.SourceRevision || item.ProjectID == nil || *item.ProjectID != draft.ProjectID {
		return item, aiRefusal(409, "来源事项已更新，需重新生成或审阅草稿")
	}
	if draft.Kind != "intake" {
		snapshot, err := extraDraftSnapshot(draft.Kind, item)
		if err != nil {
			return item, err
		}
		hash, err := snapshotHash(snapshot)
		if err != nil {
			return item, err
		}
		if draft.SourceHash == nil || hash != *draft.SourceHash {
			return item, aiRefusal(409, "事项内容已更新，当前草稿已失效")
		}
	}
	return item, nil
}

// applyExtraDecomposition adopts the selected decomposition items. In
// acceptance mode it replaces the parent's acceptance items through
// UpdateWorkItemTx (CAS on the draft source revision). Otherwise it creates
// child work items and "blocks" relations between them, in the caller's
// transaction. Selected items must exist, be unique, and include their
// dependencies.
func (s *Store) applyExtraDecomposition(ctx context.Context, tx pgx.Tx, p authz.Principal, parent WorkItem, draft RefinementDraft, payload map[string]any, selected []string) ([]string, error) {
	rows := extraDraftRows(payload["items"])
	byID := make(map[string]map[string]any, len(rows))
	for _, raw := range rows {
		if row, ok := raw.(map[string]any); ok {
			byID[extraDraftText(row["id"])] = row
		}
	}
	chosen := map[string]bool{}
	if len(selected) == 0 {
		return nil, aiRefusal(422, "请选择草稿中的子项或验收条件")
	}
	for _, id := range selected {
		if byID[id] == nil || chosen[id] {
			return nil, aiRefusal(422, "请选择草稿中的子项或验收条件")
		}
		chosen[id] = true
	}
	if payload["mode"] == "acceptance" {
		items := []any{}
		for _, raw := range rows {
			if row, ok := raw.(map[string]any); ok && chosen[extraDraftText(row["id"])] {
				items = append(items, row)
			}
		}
		encoded, err := json.Marshal(items)
		if err != nil {
			return nil, err
		}
		_, err = s.UpdateWorkItemTx(ctx, tx, p.UserID, p.IsAdmin, parent.ID, WorkItemUpdate{Entrypoint: "ai_acceptance_draft", ExpectedRevision: draft.SourceRevision, Fields: map[string]any{"acceptance_items": string(encoded)}})
		return []string{parent.ID}, err
	}
	children := make([]WorkItemDecompositionReviewItem, 0, len(selected))
	for _, id := range selected {
		var child WorkItemDecompositionReviewItem
		if err := extraDraftDecode(byID[id], &child); err != nil {
			return nil, err
		}
		for _, dependency := range child.DependsOn {
			if !chosen[dependency] {
				return nil, aiRefusal(422, "所选子项缺少其依赖子项")
			}
		}
		children = append(children, child)
	}
	ids := make([]string, 0, len(children))
	created := map[string]string{}
	for _, child := range children {
		acceptance := make([]map[string]string, 0, len(child.Criteria))
		for _, text := range child.Criteria {
			var id string
			if err := tx.QueryRow(ctx, `SELECT gen_random_uuid()::text`).Scan(&id); err != nil {
				return nil, err
			}
			acceptance = append(acceptance, map[string]string{"id": id, "text": text})
		}
		encoded, err := json.Marshal(acceptance)
		if err != nil {
			return nil, err
		}
		item, err := s.CreateWorkItemTx(ctx, tx, p.UserID, p.IsAdmin, WorkItemCreate{Entrypoint: "ai_decomposition_draft", Status: "needs_triage", Priority: "medium", ProjectID: parent.ProjectID, ParentID: &parent.ID, Title: child.Title, Description: child.Description, Type: child.Type, StoryPoints: child.StoryPoints, SourceSummary: child.EstimateBasis, AcceptanceCriteria: nullableString(strings.Join(child.Criteria, "\n")), AcceptanceItems: encoded})
		if err != nil {
			return nil, err
		}
		ids = append(ids, item.ID)
		created[child.ID] = item.ID
	}
	for _, child := range children {
		for _, dependency := range child.DependsOn {
			if _, err := createExtraRelation(ctx, tx, p, created[dependency], created[child.ID], "blocks"); err != nil {
				return nil, err
			}
		}
	}
	return ids, nil
}
