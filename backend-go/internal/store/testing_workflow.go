package store

import (
	"context"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// EnsureTestingWorkflowTransition preserves project release/test-run rules.
func (s *Store) EnsureTestingWorkflowTransition(ctx context.Context, p authz.Principal, project, entity, from, to string) error {
	if to == "" || from == to {
		return nil
	}
	rows, err := s.pool.Query(ctx, `SELECT from_status,to_status,is_active,role_required FROM workflow_transitions WHERE project_id=$1::uuid AND entity_type=$2`, project, entity)
	if err != nil {
		return err
	}
	defer rows.Close()
	total := 0
	roles := []*string{}
	for rows.Next() {
		var source, target string
		var active bool
		var role *string
		if err = rows.Scan(&source, &target, &active, &role); err != nil {
			return err
		}
		total++
		if source == from && target == to && active {
			roles = append(roles, role)
		}
	}
	if err = rows.Err(); err != nil {
		return err
	}
	if total == 0 {
		return nil
	}
	if len(roles) == 0 {
		return ruleError(409, "当前状态流转未被工作流规则允许")
	}
	role, err := authz.ProjectRole(ctx, s, p, &project)
	if err != nil {
		return err
	}
	for _, required := range roles {
		if required == nil || *required == "" || *required == "any" || *required == role {
			return nil
		}
	}
	return ruleError(403, "当前角色不满足该状态流转要求")
}
