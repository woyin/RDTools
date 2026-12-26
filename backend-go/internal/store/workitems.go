package store

import (
	"context"
	"encoding/json"
	"fmt"
	"strings"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// WorkItem carries the columns WorkItemResponse exposes.
type WorkItem struct {
	ID                   string
	Title                string
	Description          *string
	Type                 string
	Status               string
	Revision             int
	Priority             string
	PortfolioID          *string
	TeamID               *string
	ProjectID            *string
	MilestoneID          *string
	ParentID             *string
	OwnerID              *string
	ReporterID           *string
	ProjectKey           *string
	Number               *int
	Rank                 *string
	AcceptanceCriteria   *string
	AcceptanceItems      json.RawMessage
	ExecutionConstraints *string
	Clarifications       json.RawMessage
	Risk                 *string
	Tags                 *string
	DueDate              *time.Time
	SourceSummary        *string
	StartDate            *time.Time
	OriginalEstimate     *float64
	RemainingEstimate    *float64
	CompletionPercentage float64
	StoryPoints          *float64
	Resolution           *string
	RequirementKind      *string
	BusinessValue        *string
	ValueOutcome         *string
	ValueMetric          *string
	Stakeholder          *string
	CreatedAt            time.Time
	UpdatedAt            time.Time
	Labels               json.RawMessage
}

// WorkItemFilter mirrors the query parameters of GET /work-items/.
type WorkItemFilter struct {
	ProjectID   *string
	PortfolioID *string
	TeamID      *string
	Status      *string
	Type        *string
	OwnerID     *string
	Labels      []string
	Limit       int
	// Viewer narrows visibility for non-admins.
	ViewerID string
	IsAdmin  bool
}

const workItemSelect = `
SELECT w.id::text, w.title, w.description, w.type, w.status, w.revision, w.priority,
       w.portfolio_id::text, w.team_id::text, w.project_id::text, w.milestone_id::text,
       w.parent_id::text, w.owner_id::text, w.reporter_id::text, p.key, w.number, w.rank,
       w.acceptance_criteria, w.acceptance_items, w.execution_constraints,
       w.clarification_questions, w.risk, w.tags, w.due_date, w.source_summary, w.start_date,
       w.original_estimate, w.remaining_estimate, w.completion_percentage, w.story_points,
       w.resolution, w.requirement_kind, w.business_value, w.value_outcome, w.value_metric,
       w.stakeholder, w.created_at, w.updated_at,
       COALESCE((SELECT json_agg(l.name) FROM work_item_labels wil
                 JOIN labels l ON l.id = wil.label_id
                 WHERE wil.work_item_id = w.id), '[]'::json)
FROM work_items w LEFT JOIN projects p ON p.id = w.project_id`

// ListWorkItems applies the same filters, visibility rules and ordering as
// list_work_items_query in the Python service.
func (s *Store) ListWorkItems(ctx context.Context, filter WorkItemFilter) ([]WorkItem, error) {
	conditions := []string{}
	args := []any{}
	add := func(clause string, value any) {
		args = append(args, value)
		conditions = append(conditions, fmt.Sprintf(clause, len(args)))
	}
	if !filter.IsAdmin {
		args = append(args, filter.ViewerID)
		conditions = append(conditions, authz.VisibilityClause(fmt.Sprintf("$%d", len(args))))
		// A caller in a strict organization only sees items of projects that
		// belong to that organization; items without a project drop out too.
		org, err := authz.OrganizationScope(ctx, s.pool, authz.Principal{UserID: filter.ViewerID})
		if err != nil {
			return nil, err
		}
		if org != "" {
			args = append(args, org)
			conditions = append(conditions, authz.OrganizationClause("p.organization_id", fmt.Sprintf("$%d", len(args))))
		}
	}
	if filter.PortfolioID != nil {
		add("w.portfolio_id = $%d::uuid", *filter.PortfolioID)
	}
	if filter.TeamID != nil {
		add("w.team_id = $%d::uuid", *filter.TeamID)
	}
	if filter.ProjectID != nil {
		add("w.project_id = $%d::uuid", *filter.ProjectID)
	}
	if filter.Status != nil {
		add("w.status = $%d", *filter.Status)
	}
	if filter.Type != nil {
		add("w.type = $%d", *filter.Type)
	}
	if filter.OwnerID != nil {
		add("w.owner_id = $%d::uuid", *filter.OwnerID)
	}
	if len(filter.Labels) > 0 {
		names := make([]string, 0, len(filter.Labels))
		for _, name := range filter.Labels {
			if trimmed := strings.ToLower(strings.TrimSpace(name)); trimmed != "" {
				names = append(names, trimmed)
			}
		}
		if len(names) > 0 {
			args = append(args, names)
			conditions = append(conditions, fmt.Sprintf(
				"EXISTS (SELECT 1 FROM work_item_labels wil JOIN labels l ON l.id = wil.label_id WHERE wil.work_item_id = w.id AND l.name_lower = ANY($%d))",
				len(args)))
		}
	}
	query := workItemSelect
	if len(conditions) > 0 {
		query += " WHERE " + strings.Join(conditions, " AND ")
	}
	args = append(args, filter.Limit)
	query += fmt.Sprintf(" ORDER BY w.created_at DESC LIMIT $%d", len(args))

	rows, err := s.pool.Query(ctx, query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	items := []WorkItem{}
	for rows.Next() {
		var item WorkItem
		if err := rows.Scan(&item.ID, &item.Title, &item.Description, &item.Type, &item.Status,
			&item.Revision, &item.Priority, &item.PortfolioID, &item.TeamID, &item.ProjectID,
			&item.MilestoneID, &item.ParentID, &item.OwnerID, &item.ReporterID, &item.ProjectKey,
			&item.Number, &item.Rank, &item.AcceptanceCriteria, &item.AcceptanceItems,
			&item.ExecutionConstraints, &item.Clarifications, &item.Risk, &item.Tags,
			&item.DueDate, &item.SourceSummary, &item.StartDate, &item.OriginalEstimate,
			&item.RemainingEstimate, &item.CompletionPercentage, &item.StoryPoints,
			&item.Resolution, &item.RequirementKind, &item.BusinessValue, &item.ValueOutcome,
			&item.ValueMetric, &item.Stakeholder, &item.CreatedAt, &item.UpdatedAt,
			&item.Labels); err != nil {
			return nil, err
		}
		items = append(items, item)
	}
	return items, rows.Err()
}
