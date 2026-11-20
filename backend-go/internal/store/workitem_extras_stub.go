package store

// extraDraftFixture mirrors the Python E2E provider for the draft routes. Its
// candidate IDs come from the same authorized options used to validate replies.
func extraDraftFixture(input ExtraDraftGeneration, item WorkItem, options map[string][]map[string]any) any {
	const reason = "E2E stub 固定建议。"
	switch input.Kind {
	case "intake":
		return map[string]any{
			"title": "E2E PO 草稿", "description": "来自固定响应", "type": "task", "priority": "medium",
			"acceptance_criteria": "用户确认后采纳", "intent_summary": "E2E 固定 PO 意图摘要",
			"clarification_questions": []string{"这个需求的预期用户是谁？"},
			"scope":                   []string{"E2E 固定范围"}, "non_goals": []string{"不做自动发布"},
			"edge_cases": []string{"超长文本", "并发提交"},
			"executable_specs": []map[string]string{
				{"given_clause": "用户已登录", "when_clause": "提交需求", "then_clause": "草稿保存成功", "assertion_type": "api_contract"},
				{"given_clause": "输入内容为空", "when_clause": "提交需求", "then_clause": "返回明确的校验错误", "assertion_type": "manual_observation"},
				{"given_clause": "用户没有项目权限", "when_clause": "提交需求", "then_clause": "返回权限错误且不泄露数据存在性", "assertion_type": "manual_observation"},
			},
		}
	case "intake_batch":
		return map[string]any{"requirements": []map[string]any{{
			"title": "E2E 需求草稿", "description": "来自固定响应", "type": "requirement", "priority": "medium",
			"acceptance_criteria": "用户确认后创建", "reason": "E2E stub", "provenance": stubDraftProvenance(input.Text, 1),
		}}}
	case "work_item_decomposition":
		if input.Mode == "acceptance" {
			return map[string]any{"items": []map[string]string{{"id": "criterion-1", "text": "用户可以观察到操作完成后的结果。"}}}
		}
		childType := "subtask"
		if item.Type == "epic" {
			childType = "story"
		}
		quote := item.Title
		if item.Description != nil && *item.Description != "" {
			quote = *item.Description
		}
		return map[string]any{"protocol_version": 2, "items": []map[string]any{
			{"id": "item-1", "title": "实现主要路径", "type": childType, "description": "完成事项描述中的主要用户路径。", "acceptance_criteria": []string{"主要路径按事项要求完成。"}, "depends_on": []string{}, "reason": "来自原事项描述。", "provenance": stubDraftProvenance(quote, 1)},
			{"id": "item-2", "title": "验证边界情况", "type": childType, "description": "验证事项描述中明确的边界条件。", "acceptance_criteria": []string{"明确的边界条件有可观察结果。"}, "depends_on": []string{"item-1"}, "reason": "依赖主要路径实现后验证。", "provenance": stubDraftProvenance(quote, 1)},
		}}
	case "work_item_triage":
		result := map[string]any{
			"recommendations": []any{}, "suggested_type": "task", "type_reason": reason,
			"suggested_priority": "medium", "priority_reason": reason, "suggested_label_ids": []any{},
		}
		if members := options["members"]; len(members) > 0 {
			member := members[0]
			result["best_match"] = member["user_id"]
			result["recommendations"] = []map[string]any{{"user_id": member["user_id"], "name": member["name"], "score": 90, "reason": reason}}
		}
		if components := options["components"]; len(components) > 0 {
			result["suggested_component_id"], result["component_reason"] = components[0]["id"], reason
		}
		if labels := options["labels"]; len(labels) > 0 {
			result["suggested_label_ids"], result["label_reason"] = []any{labels[0]["id"]}, reason
		}
		if parents := options["parents"]; len(parents) > 0 {
			result["suggested_parent_id"], result["parent_reason"] = parents[0]["id"], reason
		}
		return result
	default:
		return nil
	}
}

func stubDraftProvenance(quote string, count int) map[string]any {
	const factID = "fixture-fact"
	criteria := make([]map[string]any, count)
	for index := range criteria {
		criteria[index] = map[string]any{
			"index": index, "fact_ids": []string{factID}, "certainty": "fact", "review_status": "model_claim",
			"reason": "E2E contract fixture, not semantic quality evidence",
		}
	}
	return map[string]any{
		"version": 2, "source_facts": []map[string]string{{"id": factID, "quote": quote}},
		"criteria": criteria, "pending_criteria": []any{}, "review_status": "model_claim", "semantic_entailment": "requires_human_review",
	}
}
