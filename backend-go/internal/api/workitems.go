package api

import (
	"encoding/json"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

type workItemResponse struct {
	ID                   string   `json:"id"`
	Title                string   `json:"title"`
	Description          *string  `json:"description"`
	Type                 string   `json:"type"`
	Status               string   `json:"status"`
	Revision             int      `json:"revision"`
	Priority             string   `json:"priority"`
	PortfolioID          *string  `json:"portfolio_id"`
	TeamID               *string  `json:"team_id"`
	ProjectID            *string  `json:"project_id"`
	MilestoneID          *string  `json:"milestone_id"`
	ParentID             *string  `json:"parent_id"`
	OwnerID              *string  `json:"owner_id"`
	ReporterID           *string  `json:"reporter_id"`
	Key                  *string  `json:"key"`
	CanonicalKey         *string  `json:"canonical_key"`
	Number               *int     `json:"number"`
	Rank                 *string  `json:"rank"`
	AcceptanceCriteria   *string  `json:"acceptance_criteria"`
	AcceptanceItems      any      `json:"acceptance_items"`
	ExecutionConstraints *string  `json:"execution_constraints"`
	Clarifications       any      `json:"clarification_questions"`
	Risk                 *string  `json:"risk"`
	Tags                 *string  `json:"tags"`
	DueDate              *string  `json:"due_date"`
	SourceSummary        *string  `json:"source_summary"`
	StartDate            *string  `json:"start_date"`
	OriginalEstimate     *float64 `json:"original_estimate"`
	RemainingEstimate    *float64 `json:"remaining_estimate"`
	CompletionPercentage float64  `json:"completion_percentage"`
	StoryPoints          *float64 `json:"story_points"`
	Resolution           *string  `json:"resolution"`
	Labels               any      `json:"labels"`
	RequirementKind      *string  `json:"requirement_kind"`
	BusinessValue        *string  `json:"business_value"`
	ValueOutcome         *string  `json:"value_outcome"`
	ValueMetric          *string  `json:"value_metric"`
	Stakeholder          *string  `json:"stakeholder"`
	Sprint               any      `json:"sprint"`
	CreatedAt            string   `json:"created_at"`
	UpdatedAt            string   `json:"updated_at"`
}

func formatDate(value *time.Time) *string {
	if value == nil {
		return nil
	}
	formatted := value.Format("2006-01-02")
	return &formatted
}

// rawJSON emits a JSONB column as JSON instead of a base64 string.
func rawJSON(value []byte) any {
	if len(value) == 0 {
		return nil
	}
	return json.RawMessage(value)
}

func toWorkItemResponse(item store.WorkItem) workItemResponse {
	var key *string
	if item.ProjectKey != nil && item.Number != nil {
		computed := *item.ProjectKey + "-" + strconv.Itoa(*item.Number)
		key = &computed
	}
	return workItemResponse{
		ID:                   item.ID,
		Title:                item.Title,
		Description:          item.Description,
		Type:                 item.Type,
		Status:               item.Status,
		Revision:             item.Revision,
		Priority:             item.Priority,
		PortfolioID:          item.PortfolioID,
		TeamID:               item.TeamID,
		ProjectID:            item.ProjectID,
		MilestoneID:          item.MilestoneID,
		ParentID:             item.ParentID,
		OwnerID:              item.OwnerID,
		ReporterID:           item.ReporterID,
		Key:                  key,
		CanonicalKey:         key,
		Number:               item.Number,
		Rank:                 item.Rank,
		AcceptanceCriteria:   item.AcceptanceCriteria,
		AcceptanceItems:      rawJSON(item.AcceptanceItems),
		ExecutionConstraints: item.ExecutionConstraints,
		Clarifications:       rawJSON(item.Clarifications),
		Risk:                 item.Risk,
		Tags:                 item.Tags,
		DueDate:              formatDate(item.DueDate),
		SourceSummary:        item.SourceSummary,
		StartDate:            formatDate(item.StartDate),
		OriginalEstimate:     item.OriginalEstimate,
		RemainingEstimate:    item.RemainingEstimate,
		CompletionPercentage: item.CompletionPercentage,
		StoryPoints:          item.StoryPoints,
		Resolution:           item.Resolution,
		Labels:               rawJSON(item.Labels),
		RequirementKind:      item.RequirementKind,
		BusinessValue:        item.BusinessValue,
		ValueOutcome:         item.ValueOutcome,
		ValueMetric:          item.ValueMetric,
		Stakeholder:          item.Stakeholder,
		Sprint:               nil,
		CreatedAt:            pythonDateTime(item.CreatedAt),
		UpdatedAt:            pythonDateTime(item.UpdatedAt),
	}
}

func (s *Server) listWorkItems(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	query := r.URL.Query()
	limit := 100
	if raw := query.Get("limit"); raw != "" {
		parsed, err := strconv.Atoi(raw)
		if err != nil || parsed < 1 || parsed > 200 {
			writeDetail(w, http.StatusUnprocessableEntity, "limit 必须在 1 到 200 之间", nil)
			return
		}
		limit = parsed
	}
	filter := store.WorkItemFilter{
		Limit:    limit,
		ViewerID: user.ID,
		IsAdmin:  user.Role == "admin",
	}
	direct := map[string]**string{
		"portfolio_id": &filter.PortfolioID,
		"team_id":      &filter.TeamID,
		"project_id":   &filter.ProjectID,
		"status":       &filter.Status,
		"type":         &filter.Type,
		"owner_id":     &filter.OwnerID,
	}
	for name, target := range direct {
		if value := query.Get(name); value != "" {
			copied := value
			*target = &copied
		}
	}
	if raw := query.Get("labels"); raw != "" {
		filter.Labels = strings.Split(raw, ",")
	}
	items, err := s.store.ListWorkItems(r.Context(), filter)
	if err != nil {
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	response := make([]workItemResponse, 0, len(items))
	for _, item := range items {
		response = append(response, toWorkItemResponse(item))
	}
	if err := s.attachSprints(r.Context(), response); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, response)
}
