package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"sort"
	"strings"
)

func (s *Store) TestCaseDraftByID(ctx context.Context, id string) (TestingDocument, error) {
	return s.testingGet(ctx, "test_case_drafts", id, "用例草稿不存在")
}
func (s *Store) ListTestCaseDrafts(ctx context.Context, p authz.Principal, project string, pending bool, skip, limit int) ([]TestingDocument, error) {
	rows, err := s.pool.Query(ctx, `SELECT to_jsonb(d) FROM test_case_drafts d WHERE ($1 OR EXISTS(SELECT 1 FROM projects p WHERE p.id=d.project_id AND p.owner_id=$2::uuid) OR EXISTS(SELECT 1 FROM project_members m WHERE m.project_id=d.project_id AND m.user_id=$2::uuid)) AND ($3='' OR d.project_id::text=$3) AND (NOT $4 OR accepted IS NULL) ORDER BY created_at DESC OFFSET $5 LIMIT $6`, p.IsAdmin, p.UserID, project, pending, skip, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []TestingDocument{}
	for rows.Next() {
		doc, e := testingDocument(rows, "")
		if e != nil {
			return nil, e
		}
		delete(doc, "original_payload")
		out = append(out, doc)
	}
	return out, rows.Err()
}
func (s *Store) CreateTestCaseDraft(ctx context.Context, data map[string]any) (TestingDocument, error) {
	return s.testingWrite(ctx, "test_case_drafts", "", "用例草稿不存在", data)
}
func (s *Store) EditTestCaseDraft(ctx context.Context, id string, revision int, items []map[string]any) (TestingDocument, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	draft, err := testingDocument(tx.QueryRow(ctx, `SELECT to_jsonb(d) FROM test_case_drafts d WHERE id=$1::uuid FOR UPDATE`, id), "用例草稿不存在")
	if err != nil {
		return nil, err
	}
	if draft["accepted"] != nil {
		return nil, ruleError(409, "草稿已被处理，不能修改；请重新生成")
	}
	if draft["revision"] != float64(revision) {
		return nil, ruleError(409, "草稿已被其他人更新，请刷新后重试")
	}
	payload, _ := draft["payload"].(map[string]any)
	existing := map[string]bool{}
	if cases, ok := payload["test_cases"].([]any); ok {
		for _, entry := range cases {
			if item, ok := entry.(map[string]any); ok {
				if itemID, ok := item["item_id"].(string); ok {
					existing[itemID] = true
				}
			}
		}
	}
	coverage := testingCoverage(payload)
	normalized := []map[string]any{}
	for i, item := range items {
		title, ok := item["title"].(string)
		if !ok || strings.TrimSpace(title) == "" {
			return nil, ruleError(422, fmt.Sprintf("第 %d 条缺少有效标题", i+1))
		}
		itemID, _ := item["item_id"].(string)
		if itemID == "" {
			itemID = strings.ReplaceAll(newCallID(), "-", "")
		} else if !existing[itemID] {
			return nil, ruleError(422, fmt.Sprintf("第 %d 条引用了不属于该草稿的条目 ID", i+1))
		}
		delete(existing, itemID)
		entry := map[string]any{"item_id": itemID, "title": strings.TrimSpace(title), "steps": item["steps"], "expected_result": item["expected_result"]}
		ids := []string{}
		seen := map[string]bool{}
		if raw, ok := item["covered_acceptance_item_ids"].([]any); ok {
			for _, value := range raw {
				value, ok := value.(string)
				if !ok || !coverage[value] {
					return nil, ruleError(422, fmt.Sprintf("第 %d 条引用了不属于该草稿的验收项", i+1))
				}
				if !seen[value] {
					ids = append(ids, value)
					seen[value] = true
				}
			}
		}
		if len(coverage) > 0 {
			entry["covered_acceptance_item_ids"] = ids
		}
		normalized = append(normalized, entry)
	}
	replacement := map[string]any{"test_cases": normalized}
	if len(coverage) > 0 {
		replacement["acceptance_items"] = payload["acceptance_items"]
	}
	doc, err := testingWriteOn(ctx, tx, "test_case_drafts", id, "用例草稿不存在", map[string]any{"payload": replacement, "revision": revision + 1})
	if err != nil {
		return nil, err
	}
	if err = tx.Commit(ctx); err != nil {
		return nil, err
	}
	delete(doc, "original_payload")
	return doc, nil
}
func testingCoverage(payload map[string]any) map[string]bool {
	out := map[string]bool{}
	if items, ok := payload["acceptance_items"].([]any); ok {
		for _, item := range items {
			if entry, ok := item.(map[string]any); ok {
				if id, ok := entry["id"].(string); ok {
					out[id] = true
				}
			}
		}
	}
	return out
}

type TestingDraftDecision struct {
	OperationID      *string
	ExpectedRevision *int
	ItemIDs          []string
	Feedback         *string
	Hash             string
	Accept           bool
}

func (s *Store) DecideTestCaseDraft(ctx context.Context, p authz.Principal, id string, input TestingDraftDecision) (TestingDocument, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	draft, err := testingDocument(tx.QueryRow(ctx, `SELECT to_jsonb(d) FROM test_case_drafts d WHERE id=$1::uuid FOR UPDATE`, id), "用例草稿不存在")
	if err != nil {
		return nil, err
	}
	if input.OperationID != nil && *input.OperationID != "" {
		var raw []byte
		var hash *string
		var receiptID string
		e := tx.QueryRow(ctx, `SELECT id::text,request_hash,created_case_ids FROM draft_adoptions WHERE draft_id=$1::uuid AND operation_id=$2`, id, *input.OperationID).Scan(&receiptID, &hash, &raw)
		if e == nil {
			if hash == nil || *hash != input.Hash {
				return nil, ruleError(409, "操作 ID 已被其他请求使用，且请求内容不一致")
			}
			if !input.Accept {
				delete(draft, "original_payload")
				return draft, nil
			}
			ids := []string{}
			if len(raw) > 0 {
				if e = json.Unmarshal(raw, &ids); e != nil {
					return nil, e
				}
			}
			return TestingDocument{"draft_id": id, "adopted_case_ids": ids, "receipt_id": receiptID, "replayed": true}, nil
		}
		if !errors.Is(e, pgx.ErrNoRows) {
			return nil, e
		}
	}
	if draft["accepted"] != nil {
		return nil, ruleError(409, "草稿已被处理，不能重复采纳或拒绝")
	}
	revision := int(draft["revision"].(float64))
	if input.ExpectedRevision != nil && *input.ExpectedRevision != revision {
		return nil, ruleError(409, "草稿已被其他人更新，请刷新后重试")
	}
	payload, _ := draft["payload"].(map[string]any)
	created := []string{}
	selected := map[string]bool{}
	for _, itemID := range input.ItemIDs {
		if selected[itemID] {
			return nil, ruleError(422, "采纳的条目 ID 存在重复")
		}
		selected[itemID] = true
	}
	rawCases, _ := payload["test_cases"].([]any)
	if input.Accept {
		if len(rawCases) == 0 {
			return nil, ruleError(422, "草稿载荷中没有可用的用例，请重新生成")
		}
		if input.ExpectedRevision == nil && draft["source_revision"] != nil && draft["work_item_id"] != nil {
			var current int
			if e := tx.QueryRow(ctx, `SELECT revision FROM work_items WHERE id=$1::uuid`, draft["work_item_id"]).Scan(&current); e == nil && float64(current) != draft["source_revision"] {
				return nil, ruleError(409, "来源已发生变化，请复核当前草稿版本后携带版本号重试")
			}
		}
		matched := map[string]bool{}
		coverage := testingCoverage(payload)
		for _, raw := range rawCases {
			item, ok := raw.(map[string]any)
			if !ok {
				continue
			}
			itemID, _ := item["item_id"].(string)
			if input.ItemIDs != nil && !selected[itemID] {
				continue
			}
			matched[itemID] = true
			title, ok := item["title"].(string)
			if !ok || title == "" {
				continue
			}
			runes := []rune(title)
			if len(runes) > 500 {
				title = string(runes[:500])
			}
			ids := []string{}
			if rawIDs, ok := item["covered_acceptance_item_ids"].([]any); ok {
				for _, value := range rawIDs {
					if id, ok := value.(string); ok && coverage[id] {
						ids = append(ids, id)
					}
				}
			}
			expected := item["expected"]
			if expected == nil || expected == "" {
				expected = item["expected_result"]
			}
			doc, e := testingWriteOn(ctx, tx, "test_cases", "", "测试用例不存在", map[string]any{"project_id": draft["project_id"], "work_item_id": draft["work_item_id"], "title": title, "steps": item["steps"], "expected_result": expected, "type": draft["test_type"], "priority": "medium", "status": "ready", "ai_generated": true, "covered_acceptance_item_ids": ids})
			if e != nil {
				return nil, e
			}
			created = append(created, doc["id"].(string))
		}
		for itemID := range selected {
			if !matched[itemID] {
				return nil, ruleError(422, "选中条目不属于该草稿")
			}
		}
		if len(created) == 0 {
			return nil, ruleError(422, "草稿载荷中没有合法的用例条目")
		}
	}
	changes := map[string]any{"accepted": input.Accept, "revision": revision + 1}
	if !input.Accept {
		changes["feedback"] = input.Feedback
	}
	doc, err := testingWriteOn(ctx, tx, "test_case_drafts", id, "用例草稿不存在", changes)
	if err != nil {
		return nil, err
	}
	idsJSON, e := json.Marshal(created)
	if e != nil {
		return nil, e
	}
	var receipt string
	if err = tx.QueryRow(ctx, `INSERT INTO draft_adoptions(id,draft_id,operation_id,request_hash,decision,decided_by,created_case_ids,feedback,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2,$3,$4,$5::uuid,$6::json,$7,now(),now()) RETURNING id::text`, id, input.OperationID, input.Hash, input.Accept, p.UserID, string(idsJSON), input.Feedback).Scan(&receipt); err != nil {
		return nil, err
	}
	decision := "rejected"
	if input.Accept {
		decision = "accepted"
		if revision > 1 || (input.ItemIDs != nil && len(input.ItemIDs) < len(rawCases)) {
			decision = "modified"
		}
	}
	note := input.Feedback
	if input.Accept && input.ItemIDs != nil {
		selectedIDs := []string{}
		unselected := []string{}
		for _, raw := range rawCases {
			if item, ok := raw.(map[string]any); ok {
				if itemID, ok := item["item_id"].(string); ok && itemID != "" {
					if selected[itemID] {
						selectedIDs = append(selectedIDs, itemID)
					} else {
						unselected = append(unselected, itemID)
					}
				}
			}
		}
		sort.Strings(selectedIDs)
		sort.Strings(unselected)
		quoted := func(ids []string) string {
			parts := []string{}
			for _, id := range ids {
				parts = append(parts, pythonJSONString(id))
			}
			return "[" + strings.Join(parts, ", ") + "]"
		}
		text := `{"selected_item_ids": ` + quoted(selectedIDs) + `, "unselected_item_ids": ` + quoted(unselected) + `}`
		note = &text
	}
	if _, err = tx.Exec(ctx, `INSERT INTO ai_decision_events(id,subject_type,subject_id,project_id,decision,generation_batch_id,task_type,prompt_version,generated_at,user_id,note,decided_at) SELECT gen_random_uuid(),'test_case_draft',id,project_id,$2,id,'test_case_draft',prompt_version,created_at,$3::uuid,$4,now() FROM test_case_drafts WHERE id=$1::uuid`, id, decision, p.UserID, note); err != nil {
		return nil, err
	}
	if err = tx.Commit(ctx); err != nil {
		return nil, err
	}
	if input.Accept {
		return TestingDocument{"draft_id": id, "adopted_case_ids": created, "receipt_id": receipt, "replayed": false}, nil
	}
	delete(doc, "original_payload")
	return doc, nil
}
