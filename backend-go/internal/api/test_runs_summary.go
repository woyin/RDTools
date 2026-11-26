package api

import (
	"encoding/json"
	"fmt"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"net/http"
	"strings"
)

// testRunSummaryEndpoint generates summary drafts after the caller checks project access.
// Adoption validates the revision and passes the actor to the store.
func (s *Server) testRunSummaryEndpoint(w http.ResponseWriter, r *http.Request, user store.User, run map[string]any, parts []string) {
	if r.Method != "POST" {
		http.NotFound(w, r)
		return
	}
	id := run["id"].(string)
	if len(parts) == 3 && parts[2] == "adopt" {
		var body struct {
			Summary          string  `json:"summary"`
			DraftID          *string `json:"draft_id"`
			ExpectedRevision *int    `json:"expected_revision"`
		}
		if err := json.Unmarshal(readBody(r), &body); err != nil || body.Summary == "" {
			writeJSON(w, 422, errorBody{Detail: []any{}})
			return
		}
		if body.DraftID != nil && !uuidPattern.MatchString(*body.DraftID) {
			writeFieldErrors(w, uuidField(bodyLoc("draft_id"), *body.DraftID))
			return
		}
		revision := 1
		if body.ExpectedRevision != nil {
			revision = *body.ExpectedRevision
		}
		doc, err := s.store.AdoptTestRunSummary(r.Context(), principal(user), id, body.Summary, body.DraftID, revision)
		if err != nil {
			s.writeAIError(w, err)
			return
		}
		writeJSON(w, 200, doc)
		return
	}
	if len(parts) != 2 {
		http.NotFound(w, r)
		return
	}
	body := struct {
		IncludeRisks           bool `json:"include_risks"`
		IncludeRecommendations bool `json:"include_recommendations"`
	}{true, true}
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeJSON(w, 422, errorBody{Detail: []any{}})
		return
	}
	results, err := s.store.ListTestRunResults(r.Context(), id)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	prompt := fmt.Sprintf("请为以下测试运行生成中文质量摘要，包含通过率判断、失败聚类、发布风险、阻塞点和下一步建议。\n是否包含风险：%t\n是否包含建议：%t\n测试运行：%v\n描述：%v\n结果：", body.IncludeRisks, body.IncludeRecommendations, run["name"], run["description"])
	for _, result := range results {
		prompt += fmt.Sprintf("\n- %v: %v，实际结果：%v，失败分析：%v", result["test_case_id"], result["status"], result["actual_result"], result["failure_analysis"])
	}
	client, err := ai.NewClient(s.cfg.AI)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	completion, err := client.ChatText(r.Context(), []ai.Message{{Role: "system", Content: "请生成中文质量摘要。"}, {Role: "user", Content: prompt}}, 4096)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	summary := completion.Content
	if strings.TrimSpace(summary) == "" {
		writeDetail(w, 502, "AI 摘要格式无效", nil)
		return
	}
	draftID, err := s.store.CreateTestRunSummary(r.Context(), run, user.ID, summary, client.Model())
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"run_id": id, "summary": summary, "draft_id": draftID, "revision": 1, "adopted": false})
}
