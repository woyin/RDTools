package store

import (
	"context"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// EnsureWorkflowTransitionTx checks project workflow rules in the caller's transaction.
func EnsureWorkflowTransitionTx(ctx context.Context, tx Querier, actor authz.Principal, project *string, entity string, from *string, to string) error {
	if to == "" || (from != nil && *from == to) {
		return nil
	}
	const matching = `is_active AND from_status IS NOT DISTINCT FROM $3::text AND to_status=$4`
	var hasRules, matchingPair, wildcard bool
	err := tx.QueryRow(ctx, `SELECT count(*) > 0, coalesce(bool_or(`+matching+`),false), coalesce(bool_or((`+matching+`) AND coalesce(role_required,'') IN ('','any')),false) FROM workflow_transitions WHERE project_id IS NOT DISTINCT FROM $1::uuid AND entity_type=$2`, project, entity, from, to).Scan(&hasRules, &matchingPair, &wildcard)
	if err != nil || !hasRules {
		return err
	}
	if !matchingPair {
		return RuleError{Status: 409, Detail: "当前状态流转未被工作流规则允许"}
	}
	if wildcard {
		return nil
	}
	role, err := authz.ProjectRole(ctx, tx, actor, project)
	if err != nil {
		return err
	}
	var allowed bool
	err = tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM workflow_transitions WHERE project_id IS NOT DISTINCT FROM $1::uuid AND entity_type=$2 AND `+matching+` AND role_required=$5)`, project, entity, from, to, role).Scan(&allowed)
	if err != nil {
		return err
	}
	if !allowed {
		return RuleError{Status: 403, Detail: "当前角色不满足该状态流转要求"}
	}
	return nil
}
