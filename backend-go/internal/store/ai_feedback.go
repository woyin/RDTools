package store

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// Feedback values and refusals shared by both subjects (§4.4).
const (
	FeedbackUseful    = "useful"
	FeedbackNotUseful = "not_useful"

	FeedbackNotDecided   = "请先采纳或拒绝，再提交质量反馈"
	FeedbackNotReviewer  = "只有采纳人可以提交质量反馈"
	feedbackReasonMaxLen = 200
)

// Feedback is the one stored quality signal; null fields mean "not stored".
type Feedback struct {
	Usefulness *string `json:"usefulness"`
	Reason     *string `json:"reason"`
	UpdatedAt  *string `json:"updated_at"`
}

// FeedbackInput is a validated submit body.
type FeedbackInput struct {
	Usefulness string
	Reason     *string
}

// ValidateFeedbackInput applies the schema rules the reference model applies.
func ValidateFeedbackInput(usefulness string, reason *string) (FeedbackInput, error) {
	if usefulness != FeedbackUseful && usefulness != FeedbackNotUseful {
		return FeedbackInput{}, aiRefusal(http.StatusUnprocessableEntity, "usefulness 只能是 useful 或 not_useful")
	}
	if reason != nil {
		trimmed := *reason
		if trimmed == "" {
			reason = nil
		} else if len([]rune(trimmed)) > feedbackReasonMaxLen {
			return FeedbackInput{}, aiRefusal(http.StatusUnprocessableEntity, "原因不能超过 200 字")
		}
	}
	return FeedbackInput{Usefulness: usefulness, Reason: reason}, nil
}

// feedbackValue renders the frozen stored shape; map keys marshal sorted, the
// same text json.dumps(sort_keys=True) produces.
func feedbackValue(input FeedbackInput) (string, Feedback, error) {
	updated := time.Now().UTC().Format("2006-01-02T15:04:05.000000+00:00")
	encoded, err := json.Marshal(map[string]any{
		"usefulness": input.Usefulness,
		"reason":     input.Reason,
		"updated_at": updated,
	})
	if err != nil {
		return "", Feedback{}, err
	}
	usefulness := input.Usefulness
	return string(encoded), Feedback{Usefulness: &usefulness, Reason: input.Reason, UpdatedAt: &updated}, nil
}

func storedFeedback(raw []byte, decidedBy, viewer string) (Feedback, error) {
	if len(raw) == 0 || decidedBy != viewer {
		return Feedback{}, nil
	}
	var stored struct {
		Usefulness string  `json:"usefulness"`
		Reason     *string `json:"reason"`
		UpdatedAt  string  `json:"updated_at"`
	}
	if err := json.Unmarshal(raw, &stored); err != nil {
		return Feedback{}, err
	}
	usefulness, updatedAt := stored.Usefulness, stored.UpdatedAt
	return Feedback{Usefulness: &usefulness, Reason: stored.Reason, UpdatedAt: &updatedAt}, nil
}

// mayAdminister reports the project administrator cell, or a global admin.
func (s *Store) mayAdminister(ctx context.Context, p authz.Principal, projectID string) bool {
	if p.IsAdmin {
		return true
	}
	err := authz.EnsureProjectPermission(ctx, s.pool, p, &projectID,
		authz.ResourceSettings, authz.ActionAdminister)
	return err == nil
}

func (s *Store) ensureFeedbackActor(
	ctx context.Context, p authz.Principal, projectID, decidedBy, resource string,
) error {
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, &projectID, resource, authz.ActionEdit); err != nil {
		return err
	}
	if decidedBy == p.UserID {
		return nil
	}
	if s.mayAdminister(ctx, p, projectID) {
		return nil
	}
	return aiRefusal(http.StatusForbidden, FeedbackNotReviewer)
}

func (s *Store) draftReceipt(
	ctx context.Context, draftID string,
) (RefinementDraft, string, string, []byte, error) {
	draft, err := s.AIDraftByID(ctx, draftID)
	if err != nil {
		return RefinementDraft{}, "", "", nil, err
	}
	var receiptID, decidedBy string
	var stored []byte
	err = s.pool.QueryRow(ctx, `SELECT id::text, decided_by::text, COALESCE(quality_feedback::text, '')
		FROM ai_draft_adoptions WHERE draft_id = $1::uuid
		ORDER BY created_at DESC LIMIT 1`, draftID).Scan(&receiptID, &decidedBy, &stored)
	if errors.Is(err, pgx.ErrNoRows) {
		return RefinementDraft{}, "", "", nil, aiRefusal(http.StatusConflict, FeedbackNotDecided)
	}
	if err != nil {
		return RefinementDraft{}, "", "", nil, err
	}
	if draft.Status != "accepted" && draft.Status != "rejected" {
		return RefinementDraft{}, "", "", nil, aiRefusal(http.StatusConflict, FeedbackNotDecided)
	}
	return draft, receiptID, decidedBy, stored, nil
}

// SubmitDraftFeedback stores the one quality feedback value on a decided draft.
func (s *Store) SubmitDraftFeedback(
	ctx context.Context, p authz.Principal, draftID string, input FeedbackInput,
) (Feedback, error) {
	draft, receiptID, decidedBy, _, err := s.draftReceipt(ctx, draftID)
	if err != nil {
		return Feedback{}, err
	}
	if err := s.ensureFeedbackActor(ctx, p, draft.ProjectID, decidedBy, authz.ResourceWorkItems); err != nil {
		return Feedback{}, err
	}
	encoded, feedback, err := feedbackValue(input)
	if err != nil {
		return Feedback{}, err
	}
	if _, err := s.pool.Exec(ctx, `UPDATE ai_draft_adoptions
		SET quality_feedback = $2::json, updated_at = now() WHERE id = $1::uuid`,
		receiptID, encoded); err != nil {
		return Feedback{}, err
	}
	if err := s.writeFeedbackAudit(ctx, p, "ai_draft.adoption_feedback", draft.ID, input); err != nil {
		return Feedback{}, err
	}
	return feedback, nil
}

// ReadDraftFeedback returns this reviewer's own stored feedback.
func (s *Store) ReadDraftFeedback(
	ctx context.Context, p authz.Principal, draftID string,
) (Feedback, error) {
	draft, _, decidedBy, stored, err := s.draftReceipt(ctx, draftID)
	if err != nil {
		return Feedback{}, err
	}
	if err := s.ensureFeedbackActor(ctx, p, draft.ProjectID, decidedBy, authz.ResourceWorkItems); err != nil {
		return Feedback{}, err
	}
	return storedFeedback(stored, decidedBy, p.UserID)
}

func (s *Store) scheduleReceipt(
	ctx context.Context, sprintID, suggestionID string,
) (string, string, string, []byte, error) {
	var projectID string
	var rowSprintID *string
	err := s.pool.QueryRow(ctx, `SELECT project_id::text, sprint_id::text
		FROM ai_schedule_suggestions WHERE id = $1::uuid`, suggestionID).Scan(&projectID, &rowSprintID)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", "", "", nil, ErrNotFound
	}
	if err != nil {
		return "", "", "", nil, err
	}
	if rowSprintID != nil && *rowSprintID != sprintID {
		return "", "", "", nil, aiRefusal(http.StatusNotFound, "建议不属于该迭代")
	}
	var receiptID, decidedBy string
	var stored []byte
	err = s.pool.QueryRow(ctx, `SELECT id::text, decided_by::text, COALESCE(quality_feedback::text, '')
		FROM ai_schedule_adoptions WHERE suggestion_id = $1::uuid
		ORDER BY created_at DESC LIMIT 1`, suggestionID).Scan(&receiptID, &decidedBy, &stored)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", "", "", nil, aiRefusal(http.StatusConflict, FeedbackNotDecided)
	}
	if err != nil {
		return "", "", "", nil, err
	}
	return projectID, receiptID, decidedBy, stored, nil
}

// SubmitScheduleFeedback stores the one quality feedback value on an applied
// suggestion receipt.
func (s *Store) SubmitScheduleFeedback(
	ctx context.Context, p authz.Principal, sprintID, suggestionID string, input FeedbackInput,
) (Feedback, error) {
	projectID, receiptID, decidedBy, _, err := s.scheduleReceipt(ctx, sprintID, suggestionID)
	if err != nil {
		return Feedback{}, err
	}
	if err := s.ensureFeedbackActor(ctx, p, projectID, decidedBy, authz.ResourceSprints); err != nil {
		return Feedback{}, err
	}
	encoded, feedback, err := feedbackValue(input)
	if err != nil {
		return Feedback{}, err
	}
	if _, err := s.pool.Exec(ctx, `UPDATE ai_schedule_adoptions
		SET quality_feedback = $2::json, updated_at = now() WHERE id = $1::uuid`,
		receiptID, encoded); err != nil {
		return Feedback{}, err
	}
	if err := s.writeFeedbackAudit(ctx, p, "ai_schedule_suggestion.adoption_feedback", suggestionID, input); err != nil {
		return Feedback{}, err
	}
	return feedback, nil
}

// ReadScheduleFeedback returns this reviewer's own stored feedback.
func (s *Store) ReadScheduleFeedback(
	ctx context.Context, p authz.Principal, sprintID, suggestionID string,
) (Feedback, error) {
	projectID, _, decidedBy, stored, err := s.scheduleReceipt(ctx, sprintID, suggestionID)
	if err != nil {
		return Feedback{}, err
	}
	if err := s.ensureFeedbackActor(ctx, p, projectID, decidedBy, authz.ResourceSprints); err != nil {
		return Feedback{}, err
	}
	return storedFeedback(stored, decidedBy, p.UserID)
}

// writeFeedbackAudit records the signal without the reason text (§5.3).
func (s *Store) writeFeedbackAudit(
	ctx context.Context, p authz.Principal, action, entityID string, input FeedbackInput,
) error {
	reasonLength := 0
	if input.Reason != nil {
		reasonLength = len([]rune(*input.Reason))
	}
	changes, err := json.Marshal(map[string]any{
		"entrypoint":      "http",
		"from_status":     nil,
		"to_status":       nil,
		"before_revision": nil,
		"after_revision":  nil,
		"changed_fields":  []string{},
		"correlation_id":  nil,
		"usefulness":      input.Usefulness,
		"reason_length":   reasonLength,
		"has_reason":      input.Reason != nil,
	})
	if err != nil {
		return err
	}
	_, err = s.pool.Exec(ctx, `INSERT INTO audit_logs
		(id, user_id, action, entity_type, entity_id, changes, created_at, actor_type)
		VALUES (gen_random_uuid(), $1::uuid, $2, 'work_item', $3, $4, now(), 'human')`,
		p.UserID, action, entityID, string(changes))
	return err
}
