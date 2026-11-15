package store

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
)

// Component errors the API layer maps to Python's responses.
var (
	ErrComponentNotFound = errors.New("component not found")
	ErrComponentLinkGone = errors.New("work item component link missing")
)

// Component carries the columns ComponentResponse exposes.
type Component struct {
	ID            string
	ProjectID     string
	Name          string
	Description   *string
	LeadID        *string
	LeadName      *string
	WorkItemCount int
	CreatedAt     time.Time
	UpdatedAt     time.Time
}

// WorkItemComponentLink carries one work item <-> component association.
type WorkItemComponentLink struct {
	ID            string
	WorkItemID    string
	ComponentID   string
	ComponentName *string
}

const componentSelect = `
SELECT c.id::text, c.project_id::text, c.name, c.description, c.lead_id::text,
       COALESCE(NULLIF(u.full_name, ''), u.username) AS lead_name,
       COALESCE(cnt.total, 0) AS work_item_count, c.created_at, c.updated_at
FROM components c
LEFT JOIN users u ON u.id = c.lead_id
LEFT JOIN (
    SELECT component_id, count(*) AS total FROM work_item_components GROUP BY component_id
) cnt ON cnt.component_id = c.id`

func scanComponent(row pgx.Row) (Component, error) {
	var component Component
	err := row.Scan(&component.ID, &component.ProjectID, &component.Name, &component.Description,
		&component.LeadID, &component.LeadName, &component.WorkItemCount, &component.CreatedAt,
		&component.UpdatedAt)
	return component, err
}

// Role reports the calling user's role in a project ("" when not a member).
func (s *Store) Role(ctx context.Context, userID string, isAdmin bool, projectID string) (string, error) {
	return projectRoleFor(ctx, s, userID, isAdmin, projectID)
}

// ListComponents ports components.list_components.
func (s *Store) ListComponents(ctx context.Context, userID string, isAdmin bool, projectID string) ([]Component, error) {
	if err := EnsureProjectPermission(ctx, s, userID, isAdmin, &projectID, "projects", "view"); err != nil {
		return nil, err
	}
	rows, err := s.pool.Query(ctx, componentSelect+` WHERE c.project_id = $1::uuid ORDER BY c.name`, projectID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	components := []Component{}
	for rows.Next() {
		component, err := scanComponent(rows)
		if err != nil {
			return nil, err
		}
		components = append(components, component)
	}
	return components, rows.Err()
}

// ComponentByID loads one component without permission checks.
func (s *Store) ComponentByID(ctx context.Context, componentID string) (Component, error) {
	component, err := scanComponent(s.pool.QueryRow(ctx, componentSelect+` WHERE c.id = $1::uuid`, componentID))
	if errors.Is(err, pgx.ErrNoRows) {
		return Component{}, ErrComponentNotFound
	}
	return component, err
}

// CreateComponent ports components.create_component for one project.
func (s *Store) CreateComponent(ctx context.Context, projectID, name string, description, leadID *string) (Component, error) {
	var createdID string
	if err := s.pool.QueryRow(ctx,
		`INSERT INTO components (id, project_id, name, description, lead_id, created_at, updated_at)
VALUES (gen_random_uuid(), $1::uuid, $2, $3, $4::uuid, now(), now())
RETURNING id::text`,
		projectID, name, description, leadID).Scan(&createdID); err != nil {
		return Component{}, err
	}
	return s.ComponentByID(ctx, createdID)
}

// UpdateComponent ports components.update_component (set-only non-nil fields).
func (s *Store) UpdateComponent(ctx context.Context, componentID string, name, description, leadID *string) (Component, error) {
	if name != nil {
		if _, err := s.pool.Exec(ctx, `UPDATE components SET name = $1, updated_at = now() WHERE id = $2::uuid`, *name, componentID); err != nil {
			return Component{}, err
		}
	}
	if description != nil {
		if _, err := s.pool.Exec(ctx, `UPDATE components SET description = $1, updated_at = now() WHERE id = $2::uuid`, *description, componentID); err != nil {
			return Component{}, err
		}
	}
	if leadID != nil {
		if _, err := s.pool.Exec(ctx, `UPDATE components SET lead_id = $1::uuid, updated_at = now() WHERE id = $2::uuid`, *leadID, componentID); err != nil {
			return Component{}, err
		}
	}
	return s.ComponentByID(ctx, componentID)
}

// DeleteComponent ports components.delete_component (links go with it).
func (s *Store) DeleteComponent(ctx context.Context, componentID string) error {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	if _, err := tx.Exec(ctx, `DELETE FROM work_item_components WHERE component_id = $1::uuid`, componentID); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `DELETE FROM components WHERE id = $1::uuid`, componentID); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

// WorkItemComponents lists the components linked to one work item.
func (s *Store) WorkItemComponents(ctx context.Context, workItemID string) ([]WorkItemComponentLink, error) {
	rows, err := s.pool.Query(ctx,
		`SELECT wic.id::text, wic.work_item_id::text, wic.component_id::text, c.name
FROM work_item_components wic JOIN components c ON c.id = wic.component_id
WHERE wic.work_item_id = $1::uuid`, workItemID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	links := []WorkItemComponentLink{}
	for rows.Next() {
		var link WorkItemComponentLink
		if err := rows.Scan(&link.ID, &link.WorkItemID, &link.ComponentID, &link.ComponentName); err != nil {
			return nil, err
		}
		links = append(links, link)
	}
	return links, rows.Err()
}

// LinkComponent ports components.add_work_item_component.
func (s *Store) LinkComponent(ctx context.Context, workItemID, componentID string) (WorkItemComponentLink, error) {
	component, err := s.ComponentByID(ctx, componentID)
	if err != nil {
		return WorkItemComponentLink{}, err
	}
	item, err := s.WorkItemByID(ctx, workItemID)
	if err != nil {
		return WorkItemComponentLink{}, err
	}
	if !sameOptionalUUID(item.ProjectID, &component.ProjectID) {
		return WorkItemComponentLink{}, ruleError(422, "组件必须属于事项所在项目")
	}
	var existing string
	err = s.pool.QueryRow(ctx,
		`SELECT id::text FROM work_item_components WHERE work_item_id = $1::uuid AND component_id = $2::uuid`,
		workItemID, componentID).Scan(&existing)
	if err == nil {
		return WorkItemComponentLink{}, ruleError(409, "工作项已关联此组件")
	}
	if !errors.Is(err, pgx.ErrNoRows) {
		return WorkItemComponentLink{}, err
	}
	var link WorkItemComponentLink
	err = s.pool.QueryRow(ctx,
		`INSERT INTO work_item_components (id, work_item_id, component_id, created_at, updated_at)
VALUES (gen_random_uuid(), $1::uuid, $2::uuid, now(), now())
RETURNING id::text, work_item_id::text, component_id::text`,
		workItemID, componentID).Scan(&link.ID, &link.WorkItemID, &link.ComponentID)
	if err != nil {
		return WorkItemComponentLink{}, err
	}
	name := component.Name
	link.ComponentName = &name
	return link, nil
}

// UnlinkComponent ports components.remove_work_item_component.
func (s *Store) UnlinkComponent(ctx context.Context, workItemID, componentID string) error {
	tag, err := s.pool.Exec(ctx,
		`DELETE FROM work_item_components WHERE work_item_id = $1::uuid AND component_id = $2::uuid`,
		workItemID, componentID)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return ErrComponentLinkGone
	}
	return nil
}
