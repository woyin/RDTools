package mcp

import (
	"context"

	"github.com/woyin/RDTools/backend-go/internal/ai"
)

func (s *Server) aiText(ctx context.Context, instruction, input string) (string, error) {
	client, err := ai.NewClient(s.options.AI)
	if err != nil {
		return "", err
	}
	answer, err := client.ChatText(ctx, []ai.Message{{Role: "system", Content: instruction}, {Role: "user", Content: input}}, 4096)
	return answer.Content, err
}

func (s *Server) registerAITools() {
	for _, spec := range []struct{ name, signature, input, prompt, output string }{
		{"ai_analyze_requirement", "!text", "text", "分析需求的完整性、歧义、可行性和可测试性，并给出修改建议。", `{"scores":{"completeness":0.8},"issues":[{"dimension":"维度","issue":"问题","suggestion":"建议"}],"overall_score":0.75}`},
		{"ai_suggest_schedule", "project_id items_summary:=", "items_summary", "根据工作项摘要提出 14 天排期。只引用输入中的事项和成员 ID，遵守阻塞顺序和容量，指出未知容量。", `{"sprint_goal":"目标","assignments":[{"item_id":"事项 ID","assignee_id":null,"reason":"理由"}],"risks":[],"warnings":[]}`},
		{"ai_detect_risks", "project_id context:=", "context", "根据项目上下文识别风险，给出严重性、依据和缓解措施。", `{"risks":[{"title":"风险","description":"描述","severity":"high/medium/low","recommendation":"建议"}]}`},
		{"ai_estimate_effort", "!item_description", "item_description", "估算工作量，说明任务分解、范围和不确定性。", `{"estimated_hours":40,"confidence":0.7,"breakdown":[{"phase":"阶段","hours":8}],"assumptions":[]}`},
		{"ai_generate_test_cases", "!requirement_text", "requirement_text", "根据需求生成正向、负向和边界功能测试。仅引用输入中的验收项 ID。", `{"test_cases":[{"title":"标题","steps":"步骤","expected":"预期结果","type":"positive/negative/boundary","covered_acceptance_item_ids":[]}]}`},
	} {
		s.register(spec.name, spec.prompt, spec.signature, ToolPolicy{Resource: "analytics", Action: "view"}, func(ctx context.Context, _ Identity, a Arguments) (string, error) {
			client, err := ai.NewClient(s.options.AI)
			if err != nil {
				return "", err
			}
			input, err := jsonText(pick(a, spec.input+" project_id"))
			if err != nil {
				return "", err
			}
			answer, err := client.ChatCompletion(ctx, []ai.Message{{Role: "system", Content: spec.prompt + " 请按此结构输出 JSON 对象。" + spec.output}, {Role: "user", Content: input}}, 4096)
			if err != nil {
				return "", err
			}
			value, err := ai.ParseJSONObject(answer.Content)
			if err != nil {
				return "", err
			}
			return jsonText(value)
		})
	}
}
