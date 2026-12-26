package api

import (
	"crypto/sha256"
	"encoding/hex"
	"net/http"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

const codingReviewMaxBodyBytes = 256 * 1024

type codingReviewResponse struct {
	WorkItemID          string                           `json:"work_item_id"`
	ProjectID           string                           `json:"project_id"`
	GeneratedAt         time.Time                        `json:"generated_at"`
	AdvisoryOnly        bool                             `json:"advisory_only"`
	DoDWritten          bool                             `json:"dod_written"`
	DiffSHA256          string                           `json:"diff_sha256"`
	Redacted            bool                             `json:"redacted"`
	ContextTruncated    bool                             `json:"context_truncated"`
	ContextRedacted     bool                             `json:"context_redacted"`
	Summary             string                           `json:"summary"`
	RequirementCoverage []store.CodingReviewCoverageItem `json:"requirement_coverage"`
	CodeRisks           []store.CodingReviewRisk         `json:"code_risks"`
	TestGaps            []store.CodingReviewTestGap      `json:"test_gaps"`
}

func codingReviewDigest(diff string) string {
	sum := sha256.Sum256([]byte(diff))
	return hex.EncodeToString(sum[:])
}

func decodeCodingReviewRequest(w http.ResponseWriter, r *http.Request) (store.CodingReviewRequest, bool) {
	raw := readBody(r)
	if len(raw) > codingReviewMaxBodyBytes {
		writeDetail(w, http.StatusUnprocessableEntity, "请求体过大", nil)
		return store.CodingReviewRequest{}, false
	}
	var req store.CodingReviewRequest
	if err := decodeStrict(raw, &req); err != nil {
		writeDetail(w, http.StatusUnprocessableEntity, "请求体格式无效或包含未知字段", nil)
		return store.CodingReviewRequest{}, false
	}
	if err := store.ValidateCodingReviewRequest(req); err != nil {
		writeDetail(w, http.StatusUnprocessableEntity, "diff 必须为有界非空文本", nil)
		return store.CodingReviewRequest{}, false
	}
	return req, true
}

func (s *Server) codingReviewUsage(user store.User, item store.WorkItem, projectID string) store.AIUsageInput {
	itemID := item.ID
	return store.AIUsageInput{
		ProjectID:     projectID,
		UserID:        &user.ID,
		TaskType:      "coding_review",
		FeatureID:     store.CodingReviewFeatureID,
		PromptVersion: store.CodingReviewPromptVersion,
		WorkItemID:    &itemID,
		SubjectID:     &itemID,
	}
}

// codingReview performs one advisory, independent AI review of an explicitly
// submitted bounded diff. It reuses the existing AI call, project feature and
// budget path, combines spec/acceptance/evidence context, and never writes DoD
// checks, gate events or approvals.
func (s *Server) codingReview(w http.ResponseWriter, r *http.Request) {
	item, user, ok := s.aiGovernanceWorkItem(w, r, authz.ActionEdit)
	if !ok {
		return
	}
	projectID := aiGovernanceProjectIDString(item)
	if projectID == "" {
		writeDetail(w, http.StatusUnprocessableEntity, "AI 代码评审需要项目内事项", nil)
		return
	}
	req, ok := decodeCodingReviewRequest(w, r)
	if !ok {
		return
	}
	contextBundle, err := s.store.CodingContext(r.Context(), item, user.ID, user.Role == "admin", 8, 1500)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	evidence, err := s.store.CodingEvidence(r.Context(), item.ID, projectID)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	messages, redacted, err := store.BuildCodingReviewMessages(item, contextBundle, evidence, req)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	usage := s.codingReviewUsage(user, item, projectID)
	completion, err := s.store.CompleteScopedAI(
		r.Context(), s.cfg.AI, usage, messages, store.CodingReviewMaxTokens, true,
	)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	result, err := store.ParseCodingReviewResponse(completion.Content)
	if err != nil {
		s.writeAIError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, codingReviewResponse{
		WorkItemID:          item.ID,
		ProjectID:           projectID,
		GeneratedAt:         time.Now().UTC(),
		AdvisoryOnly:        true,
		DoDWritten:          false,
		DiffSHA256:          codingReviewDigest(req.Diff),
		Redacted:            redacted,
		ContextTruncated:    contextBundle.Truncated,
		ContextRedacted:     contextBundle.Redacted,
		Summary:             result.Summary,
		RequirementCoverage: result.RequirementCoverage,
		CodeRisks:           result.CodeRisks,
		TestGaps:            result.TestGaps,
	})
}
