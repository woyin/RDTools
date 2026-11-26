package store

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// RuleError carries the HTTP status Python raises for a governed rule.
type RuleError struct {
	Status int
	Detail string
}

// Error implements the error interface with the rule detail text.
func (e RuleError) Error() string { return e.Detail }

func ruleError(status int, detail string) error {
	return RuleError{Status: status, Detail: detail}
}

// workItemTypes mirrors models.work_item.WorkItemType.
var workItemTypes = []string{
	"requirement", "epic", "story", "subtask", "bug", "change", "task", "idea",
	"decision_follow_up", "technical_debt",
}

// allowedDirectChildTypes ports hierarchy.allowed_direct_child_types.
func allowedDirectChildTypes(parentType string) map[string]bool {
	allowed := map[string]bool{}
	switch parentType {
	case "subtask":
		return allowed
	case "epic":
		for _, candidate := range workItemTypes {
			if candidate != "epic" && candidate != "subtask" {
				allowed[candidate] = true
			}
		}
		return allowed
	default:
		allowed["subtask"] = true
		return allowed
	}
}

// ensureWorkItemOwner ports access.ensure_work_item_owner.
func (s *Store) ensureWorkItemOwner(ctx context.Context, q Querier, ownerID, projectID *string) error {
	if ownerID == nil {
		return nil
	}
	var isActive bool
	var userKind, role string
	err := q.QueryRow(ctx, `SELECT is_active, user_kind, role FROM users WHERE id = $1::uuid`, *ownerID).
		Scan(&isActive, &userKind, &role)
	if errors.Is(err, pgx.ErrNoRows) {
		return ruleError(400, "事项责任人不存在")
	}
	if err != nil {
		return err
	}
	if !isActive {
		return ruleError(400, "事项责任人已被禁用")
	}
	if userKind == "agent" {
		return ruleError(400, "事项责任人必须是人类成员")
	}
	if projectID == nil {
		return nil
	}
	role, err = authz.ProjectRole(ctx, q, Principal(*ownerID, role == "admin"), projectID)
	if err != nil {
		return err
	}
	if role == "" {
		return ruleError(400, "事项责任人必须是该项目成员")
	}
	return nil
}

// ensureWorkItemAssociations ports access.ensure_work_item_associations.
func (s *Store) ensureWorkItemAssociations(
	ctx context.Context, q Querier, projectID, portfolioID, teamID, parentID, milestoneID, workItemID *string,
) error {
	if parentID != nil {
		if workItemID != nil && *parentID == *workItemID {
			return ruleError(422, "父事项不能是事项自身")
		}
		var parentProject *string
		err := q.QueryRow(ctx, `SELECT project_id::text FROM work_items WHERE id = $1::uuid`, *parentID).Scan(&parentProject)
		if errors.Is(err, pgx.ErrNoRows) {
			return ruleError(422, "父事项不存在")
		}
		if err != nil {
			return err
		}
		if !sameOptionalUUID(parentProject, projectID) {
			return ruleError(422, "父事项与事项不属于同一项目")
		}
	}
	if milestoneID != nil {
		var milestoneProject *string
		err := q.QueryRow(ctx, `SELECT project_id::text FROM milestones WHERE id = $1::uuid`, *milestoneID).Scan(&milestoneProject)
		if errors.Is(err, pgx.ErrNoRows) {
			return ruleError(422, "关联里程碑不存在")
		}
		if err != nil {
			return err
		}
		if !sameOptionalUUID(milestoneProject, projectID) {
			return ruleError(422, "里程碑与事项不属于同一项目")
		}
	}
	if teamID != nil {
		var found string
		err := q.QueryRow(ctx, `SELECT id::text FROM teams WHERE id = $1::uuid`, *teamID).Scan(&found)
		if errors.Is(err, pgx.ErrNoRows) {
			return ruleError(422, "所属团队不存在")
		}
		if err != nil {
			return err
		}
		if projectID != nil {
			var link string
			err = q.QueryRow(ctx,
				`SELECT id::text FROM project_teams WHERE project_id = $1::uuid AND team_id = $2::uuid`,
				*projectID, *teamID).Scan(&link)
			if errors.Is(err, pgx.ErrNoRows) {
				return ruleError(422, "所属团队未关联该项目")
			}
			if err != nil {
				return err
			}
		}
	}
	if portfolioID != nil {
		var found string
		err := q.QueryRow(ctx, `SELECT id::text FROM portfolios WHERE id = $1::uuid`, *portfolioID).Scan(&found)
		if errors.Is(err, pgx.ErrNoRows) {
			return ruleError(422, "所属项目集不存在")
		}
		if err != nil {
			return err
		}
		if projectID != nil {
			var projectPortfolio *string
			err = q.QueryRow(ctx, `SELECT portfolio_id::text FROM projects WHERE id = $1::uuid`, *projectID).Scan(&projectPortfolio)
			if err != nil && !errors.Is(err, pgx.ErrNoRows) {
				return err
			}
			if !sameOptionalUUID(projectPortfolio, portfolioID) {
				return ruleError(422, "所属项目集与事项项目不一致")
			}
		}
	}
	return nil
}

// validateTypeHierarchy ports hierarchy.validate_type_hierarchy.
func (s *Store) validateTypeHierarchy(
	ctx context.Context, q Querier, itemType string, parentID, projectID, workItemID *string,
) error {
	var parentType *string
	if parentID != nil {
		if workItemID != nil && *parentID == *workItemID {
			return ruleError(422, "父事项不能是事项自身")
		}
		err := q.QueryRow(ctx, `SELECT type FROM work_items WHERE id = $1::uuid`, *parentID).Scan(&parentType)
		if errors.Is(err, pgx.ErrNoRows) {
			return ruleError(422, "父事项不存在")
		}
		if err != nil {
			return err
		}
	}
	switch itemType {
	case "epic":
		if parentType != nil {
			return ruleError(422, "epic 不能有父事项")
		}
	case "subtask":
		if parentType == nil {
			return ruleError(422, "subtask 必须有父事项")
		}
		if !allowedDirectChildTypes(*parentType)["subtask"] {
			return ruleError(422, "subtask 的父事项不能是 subtask 或 epic")
		}
	default:
		if parentType != nil && !allowedDirectChildTypes(*parentType)[itemType] {
			return ruleError(422, "该类型的父事项只能是 epic")
		}
	}
	if parentID == nil {
		return nil
	}
	seen := map[string]bool{}
	cursor := parentID
	for cursor != nil {
		if workItemID != nil && *cursor == *workItemID {
			return ruleError(422, "父子层级不能成环")
		}
		if seen[*cursor] {
			return nil
		}
		seen[*cursor] = true
		var next *string
		err := q.QueryRow(ctx, `SELECT parent_id::text FROM work_items WHERE id = $1::uuid`, *cursor).Scan(&next)
		if errors.Is(err, pgx.ErrNoRows) {
			return nil
		}
		if err != nil {
			return err
		}
		cursor = next
	}
	return nil
}

// ensureRepositoryInProject ports commands.ensure_repository_in_project.
func (s *Store) ensureRepositoryInProject(ctx context.Context, q Querier, repositoryID string, projectID *string) error {
	var repositoryProject *string
	err := q.QueryRow(ctx, `SELECT project_id::text FROM repositories WHERE id = $1::uuid`, repositoryID).Scan(&repositoryProject)
	if errors.Is(err, pgx.ErrNoRows) {
		return ruleError(422, "目标仓库不存在")
	}
	if err != nil {
		return err
	}
	if projectID == nil || repositoryProject == nil || *repositoryProject != *projectID {
		return ruleError(422, "目标仓库不属于该项目")
	}
	return nil
}

// applyLabels ports labels.apply_labels: replace-all by case-insensitive name.
func (s *Store) applyLabels(ctx context.Context, q Querier, workItemID, projectID string, names []string) error {
	seen := map[string]bool{}
	labelIDs := []string{}
	for _, name := range names {
		token := strings.TrimSpace(name)
		if token == "" {
			continue
		}
		lower := truncateRunes(strings.ToLower(token), 100)
		if seen[lower] {
			continue
		}
		seen[lower] = true
		labelID, err := s.getOrCreateLabel(ctx, q, projectID, truncateRunes(token, 100), lower)
		if err != nil {
			return err
		}
		labelIDs = append(labelIDs, labelID)
	}
	if _, err := q.Exec(ctx, `DELETE FROM work_item_labels WHERE work_item_id = $1::uuid`, workItemID); err != nil {
		return err
	}
	for _, labelID := range labelIDs {
		if _, err := q.Exec(ctx,
			`INSERT INTO work_item_labels (work_item_id, label_id) VALUES ($1::uuid, $2::uuid)`,
			workItemID, labelID); err != nil {
			return err
		}
	}
	return nil
}

func (s *Store) getOrCreateLabel(ctx context.Context, q Querier, projectID, name, nameLower string) (string, error) {
	var labelID string
	err := q.QueryRow(ctx,
		`SELECT id::text FROM labels WHERE project_id = $1::uuid AND name_lower = $2`,
		projectID, nameLower).Scan(&labelID)
	if err == nil {
		return labelID, nil
	}
	if !errors.Is(err, pgx.ErrNoRows) {
		return "", err
	}
	err = q.QueryRow(ctx,
		`INSERT INTO labels (id, project_id, name, name_lower, created_at, updated_at)
VALUES (gen_random_uuid(), $1::uuid, $2, $3, now(), now())
ON CONFLICT (project_id, name_lower) DO NOTHING
RETURNING id::text`,
		projectID, name, nameLower).Scan(&labelID)
	if err == nil {
		return labelID, nil
	}
	if !errors.Is(err, pgx.ErrNoRows) {
		return "", err
	}
	if err := q.QueryRow(ctx,
		`SELECT id::text FROM labels WHERE project_id = $1::uuid AND name_lower = $2`,
		projectID, nameLower).Scan(&labelID); err != nil {
		return "", fmt.Errorf("label %q: %w", nameLower, err)
	}
	return labelID, nil
}

// applyProjectMove ports commands._apply_project_move: authorize the move,
// keep the old key resolvable and hand out a fresh number in the target.
func (s *Store) applyProjectMove(
	ctx context.Context, q Querier, userID string, isAdmin bool, item WorkItem, targetProjectID *string,
) (*int, bool, error) {
	if sameOptionalUUID(targetProjectID, item.ProjectID) {
		return nil, false, nil
	}
	if err := authz.EnsureProjectPermission(ctx, q, Principal(userID, isAdmin), targetProjectID,
		authz.ResourceWorkItems, authz.ActionEdit); err != nil {
		return nil, false, err
	}
	if item.ProjectID != nil && item.Number != nil && item.ProjectKey != nil {
		previousKey := fmt.Sprintf("%s-%d", *item.ProjectKey, *item.Number)
		if _, err := q.Exec(ctx,
			`INSERT INTO work_item_key_aliases (id, key, work_item_id, created_at, updated_at)
VALUES (gen_random_uuid(), $1, $2::uuid, now(), now())
ON CONFLICT (key) DO NOTHING`, previousKey, item.ID); err != nil {
			return nil, false, err
		}
	}
	if targetProjectID == nil {
		return nil, true, nil
	}
	var allocated int
	if err := q.QueryRow(ctx,
		`UPDATE projects SET next_work_item_number = next_work_item_number + 1 WHERE id = $1::uuid RETURNING next_work_item_number`,
		*targetProjectID).Scan(&allocated); err != nil {
		return nil, false, err
	}
	allocated--
	return &allocated, true, nil
}

// ensureEffectiveDateRange ports commands._ensure_date_range.
func ensureEffectiveDateRange(item WorkItem, fields map[string]any) error {
	start, due := item.StartDate, item.DueDate
	if value, ok := fields["start_date"]; ok {
		start = nil
		if parsed, ok := value.(time.Time); ok {
			start = &parsed
		}
	}
	if value, ok := fields["due_date"]; ok {
		due = nil
		if parsed, ok := value.(time.Time); ok {
			due = &parsed
		}
	}
	if start != nil && due != nil && start.After(*due) {
		return ruleError(422, "开始日期不能晚于截止日期")
	}
	return nil
}

func fieldPtr(value any) *string {
	text, ok := value.(string)
	if !ok {
		return nil
	}
	return &text
}

func effectiveField(fields map[string]any, name string, fallback *string) *string {
	if value, ok := fields[name]; ok {
		return fieldPtr(value)
	}
	return fallback
}

func truncateRunes(value string, limit int) string {
	runes := []rune(value)
	if len(runes) <= limit {
		return value
	}
	return string(runes[:limit])
}

func sameOptionalUUID(left, right *string) bool {
	if left == nil && right == nil {
		return true
	}
	if left == nil || right == nil {
		return false
	}
	return *left == *right
}
