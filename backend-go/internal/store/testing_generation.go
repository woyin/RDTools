package store

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"strings"
	"time"
)

// GenerateTestCaseDraft asks the AI client (or the E2E stub when client is nil)
// for test cases and stores them as a new test_case_drafts row. Permission:
// the caller needs testing view on the project and access to the source work
// item. Side effects: a nil client uses the fixture and writes no usage. With a
// client, an AI budget reservation is taken before the call. The reservation is
// released on every failure path and settled after the commit. The draft and
// its AI usage row are written in one transaction. The call is not idempotent:
// every call creates a new draft.
func (s *Store) GenerateTestCaseDraft(ctx context.Context, p authz.Principal, requirement, work *string, testType string, selection []string, client *ai.Client) (TestingDocument, error) {
	source, err := s.testingDraftSource(ctx, p, requirement, work)
	if err != nil {
		return nil, err
	}
	text, selected, seen, err := testingDraftPromptText(source, selection)
	if err != nil {
		return nil, err
	}
	messages := []ai.Message{{Role: "system", Content: "生成测试用例。返回JSON对象，test_cases为数组，每项含title、steps、expected_result、covered_acceptance_item_ids。"}, {Role: "user", Content: "测试类型：" + testType + "\n" + text}}
	// A nil client selects the non-production fixture at the API boundary.
	model, mode := "e2e-stub", "E2EStubProvider"
	reservationID := ""
	started := time.Now()
	completion := ai.Completion{Content: `{"test_cases":[{"title":"E2E 用例一","steps":"1. 打开","expected":"成功"}]}`}
	if client != nil {
		model, mode = client.Model(), "OpenAIProvider"
		reservation, err := s.ReserveAIBudget(ctx, *source.ProjectID, "test.draft", messages, 4096, model)
		if err != nil {
			return nil, err
		}
		if reservation != nil {
			reservationID = reservation.ID
		}
		completion, err = client.ChatCompletion(ctx, messages, 4096)
		if err != nil {
			return nil, errors.Join(err, s.ReleaseAIBudget(ctx, reservationID))
		}
	}
	payload, err := ai.ParseJSONObject(completion.Content)
	if err != nil {
		return nil, errors.Join(err, s.ReleaseAIBudget(ctx, reservationID))
	}
	cases, ok := payload["test_cases"].([]any)
	if !ok || len(cases) == 0 {
		_ = s.ReleaseAIBudget(ctx, reservationID)
		return nil, ruleError(502, "上游 AI 未返回结构化用例草稿，未保存草稿")
	}
	testingDraftNormalizeCases(cases, selected, seen)
	if len(selected) > 0 {
		payload["acceptance_items"] = selected
	}
	sum := sha256.Sum256([]byte(text))
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		_ = s.ReleaseAIBudget(ctx, reservationID)
		return nil, err
	}
	defer tx.Rollback(ctx)
	doc, err := testingWriteOn(ctx, tx, "test_case_drafts", "", "用例草稿不存在", map[string]any{"project_id": *source.ProjectID, "work_item_id": source.ID, "suggested_by": p.UserID, "test_type": testType, "payload": payload, "revision": 1, "original_payload": payload, "source_revision": source.Revision, "source_hash": hex.EncodeToString(sum[:]), "generation_mode": mode, "generation_model": model, "prompt_version": "testing.generate_test_cases"})
	if err != nil {
		_ = s.ReleaseAIBudget(ctx, reservationID)
		return nil, err
	}
	if client == nil {
		delete(doc, "original_payload")
		return doc, tx.Commit(ctx)
	}
	usage := refinementUsage(completion, model, "openai")
	usage.ProjectID = *source.ProjectID
	usage.UserID = &p.UserID
	usage.WorkItemID = &source.ID
	usage.SubjectID = &source.ID
	draftID := doc["id"].(string)
	usage.DraftID = &draftID
	usage.TaskType = "test_case_generation"
	usage.FeatureID = "test.draft"
	usage.PromptVersion = "testing.generate_test_cases"
	latency := int(time.Since(started).Milliseconds())
	usage.LatencyMS = &latency
	if reservationID != "" {
		usage.BudgetReservationID = &reservationID
	}
	if err = writeAIUsageTx(ctx, tx, usage); err != nil {
		_ = s.ReleaseAIBudget(ctx, reservationID)
		return nil, err
	}
	if err = tx.Commit(ctx); err != nil {
		_ = s.ReleaseAIBudget(ctx, reservationID)
		return nil, err
	}
	if err = s.SettleAIBudget(ctx, reservationID, usage.TotalTokens, usage.CostUSD, false); err != nil {
		return nil, err
	}
	delete(doc, "original_payload")
	return doc, nil
}

// testingDraftSource resolves the source work item from a requirement key or a
// work item ID and checks project and item view permission. A work item wins
// over a requirement; both must belong to the same project.
func (s *Store) testingDraftSource(ctx context.Context, p authz.Principal, requirement, work *string) (WorkItem, error) {
	if requirement == nil && work == nil {
		return WorkItem{}, ruleError(422, "必须提供需求或事项")
	}
	var source WorkItem
	var err error
	if requirement != nil {
		resolved, e := s.ResolveTestingRequirement(ctx, *requirement)
		if e != nil {
			return WorkItem{}, ruleError(404, "需求不存在")
		}
		source, err = s.WorkItemByID(ctx, resolved)
		if err != nil {
			return WorkItem{}, err
		}
	}
	if work != nil {
		item, e := s.WorkItemByID(ctx, *work)
		if e != nil {
			return WorkItem{}, e
		}
		if source.ID != "" && !sameOptionalUUID(source.ProjectID, item.ProjectID) {
			return WorkItem{}, ruleError(422, "需求和事项必须属于同一项目")
		}
		source = item
	}
	if source.ProjectID == nil {
		return WorkItem{}, ruleError(422, "事项未关联项目")
	}
	if err = authz.EnsureProjectPermission(ctx, s, p, source.ProjectID, authz.ResourceTesting, authz.ActionView); err != nil {
		return WorkItem{}, err
	}
	if err = EnsureWorkItemAccess(ctx, s, p.UserID, p.IsAdmin, source, authz.ActionView); err != nil {
		return WorkItem{}, err
	}
	return source, nil
}

// testingDraftPromptText builds the prompt body from the source item and the
// chosen acceptance items. A nil selection selects every item. It returns the
// prompt text, the selected items, and the set of selected IDs. Duplicate or
// unknown IDs return a 422 rule error.
func testingDraftPromptText(source WorkItem, selection []string) (string, []map[string]any, map[string]bool, error) {
	description := ""
	if source.Description != nil {
		description = *source.Description
	}
	if description == "" && source.AcceptanceCriteria != nil {
		description = *source.AcceptanceCriteria
	}
	text := "事项：" + source.Title + "\n描述：" + description
	rawItems := []map[string]any{}
	if len(source.AcceptanceItems) > 0 {
		if err := json.Unmarshal(source.AcceptanceItems, &rawItems); err != nil {
			return "", nil, nil, err
		}
	}
	available := map[string]map[string]any{}
	order := []string{}
	for _, item := range rawItems {
		if id, ok := item["id"].(string); ok && id != "" && item["text"] != "" {
			available[id] = map[string]any{"id": id, "text": item["text"]}
			order = append(order, id)
		}
	}
	if selection == nil {
		selection = order
	}
	selected := []map[string]any{}
	seen := map[string]bool{}
	for _, id := range selection {
		if seen[id] {
			return "", nil, nil, ruleError(422, "验收项 ID 存在重复")
		}
		seen[id] = true
		if available[id] == nil {
			return "", nil, nil, ruleError(422, "选中的验收项不属于来源事项")
		}
		selected = append(selected, available[id])
	}
	if len(selected) > 0 {
		text += "\n验收项（只可使用这些 ID 建立覆盖关系）："
		for _, item := range selected {
			text += fmt.Sprintf("\n- ID: %v；内容: %v", item["id"], item["text"])
		}
	}
	return text, selected, seen, nil
}

// testingDraftNormalizeCases gives each generated case an item_id and, when
// acceptance items are selected, limits its covered IDs to the selected set
// without duplicates. It edits the case maps in place.
func testingDraftNormalizeCases(cases []any, selected []map[string]any, seen map[string]bool) {
	for _, entry := range cases {
		item, ok := entry.(map[string]any)
		if !ok {
			continue
		}
		if item["item_id"] == nil || item["item_id"] == "" {
			item["item_id"] = strings.ReplaceAll(newCallID(), "-", "")
		}
		if len(selected) == 0 {
			continue
		}
		ids := []string{}
		used := map[string]bool{}
		if values, ok := item["covered_acceptance_item_ids"].([]any); ok {
			for _, value := range values {
				if id, ok := value.(string); ok && seen[id] && !used[id] {
					used[id] = true
					ids = append(ids, id)
				}
			}
		}
		item["covered_acceptance_item_ids"] = ids
	}
}
