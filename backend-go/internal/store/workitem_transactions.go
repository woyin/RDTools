package store

import (
	"context"
	"errors"
	"github.com/jackc/pgx/v5"
)

// Begin gives governed adapters a transaction for atomic bulk operations.
func (s *Store) Begin(ctx context.Context) (pgx.Tx, error) { return s.pool.Begin(ctx) }

// TransitionWorkItemTx preserves all transition guards and audit in the
// caller's transaction; the caller owns commit and rollback.
func (s *Store) TransitionWorkItemTx(ctx context.Context, tx pgx.Tx, userID string, isAdmin bool, id, next string, expected *int, entrypoint string) (WorkItem, error) {
	return s.transitionWorkItemTx(ctx, tx, userID, isAdmin, id, next, expected, entrypoint)
}

// ValidateWorkItemTransitionTx performs write-free guarded preflight. Bulk
// callers lock targets in a stable order before performing any mutation.
func (s *Store) ValidateWorkItemTransitionTx(ctx context.Context, tx pgx.Tx, userID string, isAdmin bool, id, next string, expected *int) (WorkItem, error) {
	item, err := scanWorkItemRow(tx.QueryRow(ctx, workItemSelect+` WHERE w.id=$1::uuid FOR UPDATE OF w`, id))
	if errors.Is(err, pgx.ErrNoRows) {
		return WorkItem{}, ErrNotFound
	}
	if err != nil {
		return WorkItem{}, err
	}
	if err := EnsureWorkItemAccess(ctx, tx, userID, isAdmin, item, "edit"); err != nil {
		return WorkItem{}, err
	}
	if err := EnsureWorkflowTransitionTx(ctx, tx, Principal(userID, isAdmin), item.ProjectID, "work_item", &item.Status, next); err != nil {
		return WorkItem{}, err
	}
	if _, err := s.ensureTransitionAllowed(ctx, tx, item, next); err != nil {
		return WorkItem{}, err
	}
	if expected != nil && *expected != item.Revision {
		return WorkItem{}, ErrRevisionConflict
	}
	return item, nil
}

// TransitionWorkItemWithoutAuditTx preserves mutation guards while a bulk
// receiver writes one aggregate audit in the same transaction.
func (s *Store) TransitionWorkItemWithoutAuditTx(ctx context.Context, tx pgx.Tx, userID string, isAdmin bool, id, next string, expected *int, entrypoint string) (WorkItem, error) {
	return s.transitionWorkItemMutationTx(ctx, tx, userID, isAdmin, id, next, expected, entrypoint, false)
}
