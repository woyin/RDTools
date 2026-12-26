package store

import (
	"context"
	"encoding/json"
	"errors"

	"github.com/jackc/pgx/v5"
)

// EffectiveNorm is the resolved gate/norm configuration for a project, with the
// source that won the precedence chain: team_project > team > project_dod >
// system. Norms is the effective map (project DoD baseline overlaid by the
// winning team norm), so callers can read values without re-resolving.
type EffectiveNorm struct {
	Source  string         `json:"source"`
	Norms   map[string]any `json:"norms"`
	Version int            `json:"version"`
}

func dodPolicyNorms(policy ProjectDoDPolicy) map[string]any {
	clauses := policy.EnabledClauses
	if clauses == nil {
		clauses = []string{}
	}
	return map[string]any{
		"enabled_clauses":            clauses,
		"enforce_on_done":            policy.EnforceOnDone,
		"require_spec_gate_on_start": policy.RequireSpecGateOnStart,
		"max_pending_reviews_warn":   policy.MaxPendingReviewsWarn,
		"max_pending_reviews_crit":   policy.MaxPendingReviewsCrit,
		"rework_rate_warn_pct":       policy.ReworkRateWarnPct,
		"rework_rate_crit_pct":       policy.ReworkRateCritPct,
	}
}

func mergeNorms(baseline, override map[string]any) map[string]any {
	merged := make(map[string]any, len(baseline)+len(override))
	for key, value := range baseline {
		merged[key] = value
	}
	for key, value := range override {
		merged[key] = value
	}
	return merged
}

// ResolveEffectiveNorm resolves the effective norm for a project and optional
// team. The precedence is team+project norm > team norm > project DoD policy >
// system default. The winning team norm is overlaid on the project DoD baseline
// so unset keys keep the project policy value.
func (s *Store) ResolveEffectiveNorm(ctx context.Context, projectID string, teamID *string) (EffectiveNorm, error) {
	var policy ProjectDoDPolicy
	var hasPolicy bool
	rowPolicy, err := scanProjectDoDPolicy(s.pool.QueryRow(ctx, `SELECT `+projectDoDPolicyColumns+` FROM project_dod_policies WHERE project_id=$1::uuid`, projectID))
	switch {
	case err == nil:
		policy, hasPolicy = rowPolicy, true
	case errors.Is(err, ErrNotFound):
		policy = defaultProjectDoDPolicy(projectID)
	default:
		return EffectiveNorm{}, err
	}
	baseline := dodPolicyNorms(policy)
	if teamID != nil {
		winning, ok, err := s.resolveTeamNormOverride(ctx, projectID, *teamID)
		if err != nil {
			return EffectiveNorm{}, err
		}
		if ok {
			return EffectiveNorm{Source: winning.source, Norms: mergeNorms(baseline, winning.norms), Version: winning.version}, nil
		}
	}
	source := "system"
	if hasPolicy {
		source = "project_dod"
	}
	return EffectiveNorm{Source: source, Norms: baseline, Version: 0}, nil
}

type teamNormOverride struct {
	source  string
	norms   map[string]any
	version int
}

// resolveTeamNormOverride finds the winning team norm for a project while
// enforcing the organization boundary: a team that does not belong to the
// project's organization cannot influence its gate, and a project-scoped norm
// only applies when the team is linked to the project.
func (s *Store) resolveTeamNormOverride(ctx context.Context, projectID, teamID string) (teamNormOverride, bool, error) {
	_, projectOrg, err := projectOrganization(ctx, s, projectID)
	if err != nil {
		return teamNormOverride{}, false, err
	}
	if projectOrg != "" {
		matched, err := teamInOrganization(ctx, s, teamID, projectOrg)
		if err != nil {
			return teamNormOverride{}, false, err
		}
		if !matched {
			return teamNormOverride{}, false, nil
		}
	}
	linked, err := projectTeamLinked(ctx, s, teamID, projectID)
	if err != nil {
		return teamNormOverride{}, false, err
	}
	scopes := []struct {
		source      string
		projectOnly bool
	}{{"team_project", true}, {"team", false}}
	for _, scope := range scopes {
		if scope.projectOnly && !linked {
			continue
		}
		normsText, version, found, err := s.teamNormRow(ctx, teamID, projectID, scope.projectOnly)
		if err != nil {
			return teamNormOverride{}, false, err
		}
		if found {
			override := map[string]any{}
			if json.Unmarshal([]byte(normsText), &override) != nil {
				override = map[string]any{}
			}
			return teamNormOverride{source: scope.source, norms: override, version: version}, true, nil
		}
	}
	return teamNormOverride{}, false, nil
}

// teamNormRow loads one stored norm row for the team, either project scoped or
// team wide. It reports whether a row exists.
func (s *Store) teamNormRow(ctx context.Context, teamID, projectID string, projectOnly bool) (string, int, bool, error) {
	var normsText string
	var version int
	var qerr error
	if projectOnly {
		qerr = s.pool.QueryRow(ctx, `SELECT norms::text, version FROM team_norms WHERE team_id=$1::uuid AND project_id=$2::uuid`, teamID, projectID).Scan(&normsText, &version)
	} else {
		qerr = s.pool.QueryRow(ctx, `SELECT norms::text, version FROM team_norms WHERE team_id=$1::uuid AND project_id IS NULL`, teamID).Scan(&normsText, &version)
	}
	if errors.Is(qerr, pgx.ErrNoRows) {
		return "", 0, false, nil
	}
	if qerr != nil {
		return "", 0, false, qerr
	}
	return normsText, version, true, nil
}

// applyNormsToPolicy overlays the recognized norm keys on a project DoD policy.
// Unknown keys are ignored so team norms cannot invent gate fields.
func applyNormsToPolicy(policy *ProjectDoDPolicy, norms map[string]any) {
	if value, ok := norms["enforce_on_done"].(bool); ok {
		policy.EnforceOnDone = value
	}
	if value, ok := norms["require_spec_gate_on_start"].(bool); ok {
		policy.RequireSpecGateOnStart = value
	}
	if value, ok := normStringList(norms["enabled_clauses"]); ok {
		policy.EnabledClauses = value
	}
	if value, ok := normInt(norms["max_pending_reviews_warn"]); ok {
		policy.MaxPendingReviewsWarn = value
	}
	if value, ok := normInt(norms["max_pending_reviews_crit"]); ok {
		policy.MaxPendingReviewsCrit = value
	}
	if value, ok := normFloat(norms["rework_rate_warn_pct"]); ok {
		policy.ReworkRateWarnPct = value
	}
	if value, ok := normFloat(norms["rework_rate_crit_pct"]); ok {
		policy.ReworkRateCritPct = value
	}
}

func normStringList(value any) ([]string, bool) {
	switch list := value.(type) {
	case []string:
		return list, true
	case []any:
		out := make([]string, 0, len(list))
		for _, item := range list {
			text, ok := item.(string)
			if !ok {
				return nil, false
			}
			out = append(out, text)
		}
		return out, true
	}
	return nil, false
}

func normInt(value any) (int, bool) {
	switch number := value.(type) {
	case float64:
		if number != float64(int(number)) {
			return 0, false
		}
		return int(number), true
	case int:
		return number, true
	}
	return 0, false
}

func normFloat(value any) (float64, bool) {
	switch number := value.(type) {
	case float64:
		return number, true
	case int:
		return float64(number), true
	}
	return 0, false
}
