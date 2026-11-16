package store

import (
	"context"
	"os"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// TestMoveCardRollsBackTheStatusWhenTheCardRecordFails proves a move writes the
// status change and the card record in one transaction. The fixture passes an
// actor_type longer than varchar(20), so the card insert fails after the status
// update ran; without the shared transaction the item would keep the new status.
func TestMoveCardRollsBackTheStatusWhenTheCardRecordFails(t *testing.T) {
	databaseURL := os.Getenv("RDTOOLS_TEST_DATABASE_URL")
	if databaseURL == "" {
		t.Skip("set RDTOOLS_TEST_DATABASE_URL to run the parity fixture test")
	}
	ctx := context.Background()
	s, err := Open(ctx, databaseURL)
	if err != nil {
		t.Fatalf("open store: %v", err)
	}
	defer s.Close()

	var boardID, itemID, userID, status string
	var revision int
	err = s.pool.QueryRow(ctx, `
		SELECT b.id::text, w.id::text, u.id::text, w.status, w.revision
		FROM kanban_boards b
		JOIN kanban_columns c ON c.board_id = b.id AND c.status_key = 'in_progress'
		JOIN work_items w ON w.project_id = b.project_id AND w.status = 'needs_triage'
		JOIN users u ON u.username = 'parity-admin'
		WHERE b.name = 'Parity Board'
		LIMIT 1`).Scan(&boardID, &itemID, &userID, &status, &revision)
	if err != nil {
		t.Skipf("parity fixtures are not present: %v", err)
	}
	var movesBefore, auditBefore int
	if err := s.pool.QueryRow(ctx,
		`SELECT count(*) FROM kanban_card_moves WHERE work_item_id = $1::uuid`, itemID).Scan(&movesBefore); err != nil {
		t.Fatalf("count moves: %v", err)
	}
	if err := s.pool.QueryRow(ctx,
		`SELECT count(*) FROM audit_logs WHERE entity_id = $1`, itemID).Scan(&auditBefore); err != nil {
		t.Fatalf("count audit rows: %v", err)
	}

	principal := authz.Principal{UserID: userID, IsAdmin: true}
	_, _, err = s.MoveCard(ctx, principal, strings.Repeat("x", 21), boardID, itemID, "in_progress")
	if err == nil {
		t.Fatal("the move must fail when the card record cannot be written")
	}
	if !strings.Contains(err.Error(), "character varying") {
		t.Fatalf("expected the card insert to fail on actor_type, got %v", err)
	}

	var afterStatus string
	var afterRevision int
	if err := s.pool.QueryRow(ctx,
		`SELECT status, revision FROM work_items WHERE id = $1::uuid`, itemID).Scan(&afterStatus, &afterRevision); err != nil {
		t.Fatalf("reload item: %v", err)
	}
	if afterStatus != status || afterRevision != revision {
		t.Fatalf("a failed move must roll the status back, got %s/%d want %s/%d",
			afterStatus, afterRevision, status, revision)
	}
	var movesAfter, auditAfter int
	if err := s.pool.QueryRow(ctx,
		`SELECT count(*) FROM kanban_card_moves WHERE work_item_id = $1::uuid`, itemID).Scan(&movesAfter); err != nil {
		t.Fatalf("count moves: %v", err)
	}
	if err := s.pool.QueryRow(ctx,
		`SELECT count(*) FROM audit_logs WHERE entity_id = $1`, itemID).Scan(&auditAfter); err != nil {
		t.Fatalf("count audit rows: %v", err)
	}
	if movesAfter != movesBefore || auditAfter != auditBefore {
		t.Fatalf("a failed move must leave no card record or audit row, got %d/%d want %d/%d",
			movesAfter, auditAfter, movesBefore, auditBefore)
	}
}
