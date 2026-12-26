package store

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// OnboardingStep is one checklist entry derived from the caller's real data.
type OnboardingStep struct {
	Key  string `json:"key"`
	Done bool   `json:"done"`
}

// OnboardingState is the workspace onboarding card contract.
type OnboardingState struct {
	Visible bool             `json:"visible"`
	Steps   []OnboardingStep `json:"steps"`
}

const onboardingVisibleProjects = `(SELECT p.id FROM projects p WHERE $2::boolean OR p.owner_id=$1::uuid OR EXISTS(SELECT 1 FROM project_members pm WHERE pm.project_id=p.id AND pm.user_id=$1::uuid))`

// onboardingState derives the three checklist steps from the caller's visible
// projects, membership/team setup and visible work items. When the caller has
// no stored preference, established users (all three steps already done) are
// hidden by default while new users see the card.
func (s *Store) onboardingState(ctx context.Context, q Querier, p authz.Principal) (OnboardingState, error) {
	var projectDone, membersDone, workItemsDone bool
	if err := q.QueryRow(ctx, `SELECT EXISTS`+onboardingVisibleProjects, p.UserID, p.IsAdmin).Scan(&projectDone); err != nil {
		return OnboardingState{}, err
	}
	if err := q.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM project_members WHERE project_id IN `+onboardingVisibleProjects+`) OR EXISTS(SELECT 1 FROM project_teams WHERE project_id IN `+onboardingVisibleProjects+`)`, p.UserID, p.IsAdmin).Scan(&membersDone); err != nil {
		return OnboardingState{}, err
	}
	if err := q.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM work_items w WHERE $2::boolean OR `+authz.VisibilityClause("$1")+`)`, p.UserID, p.IsAdmin).Scan(&workItemsDone); err != nil {
		return OnboardingState{}, err
	}
	var visible bool
	err := q.QueryRow(ctx, `SELECT visible FROM user_onboarding_state WHERE user_id=$1::uuid`, p.UserID).Scan(&visible)
	if errors.Is(err, pgx.ErrNoRows) {
		visible = !(projectDone && membersDone && workItemsDone)
	} else if err != nil {
		return OnboardingState{}, err
	}
	return OnboardingState{
		Visible: visible,
		Steps: []OnboardingStep{
			{Key: "project", Done: projectDone},
			{Key: "members", Done: membersDone},
			{Key: "work_items", Done: workItemsDone},
		},
	}, nil
}

// Onboarding reads the caller's onboarding state without writing anything. It
// is read-only and depends only on rows the caller can already see.
func (s *Store) Onboarding(ctx context.Context, p authz.Principal) (OnboardingState, error) {
	return s.onboardingState(ctx, s, p)
}

// UpdateOnboarding persists the caller's skip/reopen preference in one
// account-scoped upsert and returns the refreshed state. Other accounts are
// never touched.
func (s *Store) UpdateOnboarding(ctx context.Context, p authz.Principal, visible bool) (OnboardingState, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return OnboardingState{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	if _, err = tx.Exec(ctx, `INSERT INTO user_onboarding_state (user_id, visible, created_at, updated_at) VALUES ($1::uuid, $2, now(), now()) ON CONFLICT (user_id) DO UPDATE SET visible=EXCLUDED.visible, updated_at=now()`, p.UserID, visible); err != nil {
		return OnboardingState{}, err
	}
	state, err := s.onboardingState(ctx, tx, p)
	if err != nil {
		return OnboardingState{}, err
	}
	return state, tx.Commit(ctx)
}
