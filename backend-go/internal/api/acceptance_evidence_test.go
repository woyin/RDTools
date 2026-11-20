package api

// Z2-T5: the Go acceptance-evidence rules must agree with Python (Z2-T3).
// The digests below are the Python service's own sha256 values, so the
// canonical-JSON encoding is checked across languages, not against itself.

import (
	"context"
	"errors"
	"fmt"
	"os"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

func evidencePtr(value string) *string { return &value }

func validEvidence(kind string) store.AcceptanceEvidenceInput {
	input := store.AcceptanceEvidenceInput{ExpectedRevision: 1, Kind: kind}
	switch kind {
	case "pull_request":
		input.URL = evidencePtr("https://example.test/pull/7")
		input.Title = evidencePtr("PR 7")
	case "commit":
		input.SHA = evidencePtr("abc1234")
	case "test_result":
		input.TestName = evidencePtr("pytest tests/test_acceptance_evidence.py")
		input.TestStatus = evidencePtr("passed")
	case "human_conclusion":
		input.Verdict = evidencePtr("pass")
		input.Note = evidencePtr("已人工复核")
	}
	return input
}

func TestAcceptanceEvidenceCRUD(t *testing.T) {
	for _, kind := range store.AcceptanceEvidenceKinds {
		if err := store.ValidateAcceptanceEvidence(validEvidence(kind)); err != nil {
			t.Fatalf("kind %s must be accepted: %v", kind, err)
		}
	}

	cases := []struct {
		name  string
		input store.AcceptanceEvidenceInput
		want  string
	}{
		{"unknown kind", store.AcceptanceEvidenceInput{Kind: "screenshot"}, "kind 必须是"},
		{"pr without url", store.AcceptanceEvidenceInput{Kind: "pull_request"}, store.EvidenceMissingField},
		{"pr with sha", func() store.AcceptanceEvidenceInput {
			in := validEvidence("pull_request")
			in.SHA = evidencePtr("abc1234")
			return in
		}(), store.EvidenceFieldMismatch},
		{"commit with url", func() store.AcceptanceEvidenceInput {
			in := validEvidence("commit")
			in.URL = evidencePtr("https://example.test/x")
			return in
		}(), store.EvidenceFieldMismatch},
		{"conclusion with url", func() store.AcceptanceEvidenceInput {
			in := validEvidence("human_conclusion")
			in.URL = evidencePtr("https://example.test/pull/1")
			return in
		}(), store.EvidenceFieldMismatch},
		{"pr with non-http url", func() store.AcceptanceEvidenceInput {
			in := validEvidence("pull_request")
			in.URL = evidencePtr("example.test/pull/1")
			return in
		}(), store.EvidenceInvalidURL},
		{"uppercase sha", func() store.AcceptanceEvidenceInput {
			in := validEvidence("commit")
			in.SHA = evidencePtr("ABC1234")
			return in
		}(), store.EvidenceInvalidSHA},
		{"short sha", func() store.AcceptanceEvidenceInput {
			in := validEvidence("commit")
			in.SHA = evidencePtr("abc123")
			return in
		}(), store.EvidenceInvalidSHA},
		{"test result without status", func() store.AcceptanceEvidenceInput {
			in := validEvidence("test_result")
			in.TestStatus = nil
			return in
		}(), store.EvidenceMissingField},
		{"whitespace note", func() store.AcceptanceEvidenceInput {
			in := validEvidence("human_conclusion")
			in.Note = evidencePtr("   ")
			return in
		}(), store.EvidenceBlankField},
		{"whitespace test name", func() store.AcceptanceEvidenceInput {
			in := validEvidence("test_result")
			in.TestName = evidencePtr("\t ")
			return in
		}(), store.EvidenceBlankField},
		{"whitespace title", func() store.AcceptanceEvidenceInput {
			in := validEvidence("pull_request")
			in.Title = evidencePtr("  ")
			return in
		}(), store.EvidenceBlankField},
	}
	for _, test := range cases {
		err := store.ValidateAcceptanceEvidence(test.input)
		var validation store.EvidenceValidationError
		if !errors.As(err, &validation) {
			t.Fatalf("%s: expected a validation error, got %v", test.name, err)
		}
		if len(validation.Detail) < len(test.want) || validation.Detail[:len(test.want)] != test.want {
			t.Fatalf("%s: detail %q does not start with %q", test.name, validation.Detail, test.want)
		}
	}

	if store.AcceptanceKindLimit != 50 {
		t.Fatalf("kind limit must stay 50, got %d", store.AcceptanceKindLimit)
	}

	// An unknown body field is rejected instead of silently ignored.
	if _, err := decodeAcceptanceEvidenceBody([]byte(`{"kind":"commit","sha":"abc1234","expected_revision":1,"screenshot":"x"}`)); err == nil {
		t.Fatal("an unknown field must be rejected")
	}
	if _, err := decodeAcceptanceEvidenceBody([]byte(`{"kind":"commit","sha":"abc1234","expected_revision":1}`)); err != nil {
		t.Fatalf("a valid body must decode: %v", err)
	}

	// The insert itself carries the revision guard, so the CAS cannot be
	// penetrated by a stale read.
	if !strings.Contains(store.AcceptanceEvidenceInsertSQL, "w.revision = $") {
		t.Fatalf("the insert must guard on the expected revision: %s", store.AcceptanceEvidenceInsertSQL)
	}

	// Delete guard: humans only, edit required for the author too.
	if err := store.CheckEvidenceDelete("author", "author", false, true, true); err == nil {
		t.Fatal("automation must not delete evidence")
	}
	if err := store.CheckEvidenceDelete("author", "author", true, false, true); err == nil {
		t.Fatal("the author still needs edit permission")
	}
	if err := store.CheckEvidenceDelete("author", "author", true, true, false); err != nil {
		t.Fatalf("the author with edit may delete: %v", err)
	}
	if err := store.CheckEvidenceDelete("author", "other", true, true, false); err == nil {
		t.Fatal("another editor without settings.administer must not delete")
	}
	if err := store.CheckEvidenceDelete("author", "other", true, true, true); err != nil {
		t.Fatalf("an editor who administers settings may delete: %v", err)
	}

	// Canonical JSON digests produced by the Python service (Z2-T3).
	commit := store.AcceptanceEvidenceInput{Kind: "commit", SHA: evidencePtr("abc1234")}
	if got := store.AcceptanceEvidenceFingerprint(commit, 1); got != "2277774596573bab6fcc660e6544c4c811acd7ea744fd342465ee9079ecae21a" {
		t.Fatalf("commit fingerprint differs from Python: %s", got)
	}
	conclusion := store.AcceptanceEvidenceInput{
		Kind:    "human_conclusion",
		Verdict: evidencePtr("pass"),
		Note:    evidencePtr("人工复核 <通过> & 记录"),
	}
	if got := store.AcceptanceEvidenceFingerprint(conclusion, 2); got != "9df6fc694f76efb3be550863d75652bd2a78626d1520874576918cf44ae20969" {
		t.Fatalf("human conclusion fingerprint differs from Python: %s", got)
	}
	// The revision is part of the identity: re-confirming a newer revision is
	// new evidence instead of a repeat of the stale row.
	if store.AcceptanceEvidenceFingerprint(conclusion, 2) == store.AcceptanceEvidenceFingerprint(conclusion, 3) {
		t.Fatal("the fingerprint must include the work item revision")
	}
}

// TestAcceptanceEvidencePostgresConcurrency is the real dual-connection
// evidence: it only runs when RDTOOLS_TEST_DATABASE_URL is set, and it needs a
// database already migrated to head (Z2-T1).
func TestAcceptanceEvidencePostgresConcurrency(t *testing.T) {
	databaseURL := os.Getenv("RDTOOLS_TEST_DATABASE_URL")
	if databaseURL == "" {
		t.Skip("set RDTOOLS_TEST_DATABASE_URL to run the PostgreSQL concurrency evidence")
	}
	ctx := context.Background()
	pool, err := pgxpool.New(ctx, databaseURL)
	if err != nil {
		t.Fatalf("connect: %v", err)
	}
	defer pool.Close()
	st, err := store.Open(ctx, databaseURL)
	if err != nil {
		t.Fatalf("store: %v", err)
	}
	defer st.Close()

	suffix := time.Now().UnixNano()
	userID := seedUUID("1111", suffix)
	projectID := seedUUID("2222", suffix)
	itemID := seedUUID("3333", suffix)
	// The project key must be unique across repeated runs on the same throwaway
	// database: a time-derived key collides with the rows an earlier run left
	// behind (ix_projects_key).
	name := fmt.Sprintf("go-ev-%d", suffix)
	projectKey := fmt.Sprintf("GV%s", harnessSuffix(t)[:6])
	seed := []struct {
		sql  string
		args []any
	}{
		{`INSERT INTO users (id, username, email, is_active, role) VALUES ($1::uuid, $2, $3, true, 'member')`,
			[]any{userID, name, name + "@example.test"}},
		{`INSERT INTO projects (id, name, key, status, owner_id) VALUES ($1::uuid, '并发验收', $2, 'active', $3::uuid)`,
			[]any{projectID, projectKey, userID}},
		{`INSERT INTO work_items (id, project_id, number, title, reporter_id, type, status, priority, clarification_questions)
		  VALUES ($1::uuid, $2::uuid, 1, '并发事项', $3::uuid, 'requirement', 'needs_triage', 'medium', '[]'::json)`,
			[]any{itemID, projectID, userID}},
	}
	for _, statement := range seed {
		if _, err := pool.Exec(ctx, statement.sql, statement.args...); err != nil {
			t.Fatalf("seed: %v", err)
		}
	}

	input := store.AcceptanceEvidenceInput{Kind: "commit", SHA: evidencePtr("abc1234")}

	// 1) CAS: a writer holding the row bumps the revision; the save must wait
	// for that transaction and then answer stale instead of storing r1 rows.
	tx, err := pool.Begin(ctx)
	if err != nil {
		t.Fatalf("begin holder: %v", err)
	}
	if _, err := tx.Exec(ctx, `SELECT revision FROM work_items WHERE id = $1::uuid FOR UPDATE`, itemID); err != nil {
		t.Fatalf("lock: %v", err)
	}
	if _, err := tx.Exec(ctx, `UPDATE work_items SET revision = revision + 1 WHERE id = $1::uuid`, itemID); err != nil {
		t.Fatalf("bump: %v", err)
	}
	var saveErr error
	done := make(chan struct{})
	go func() {
		defer close(done)
		_, _, err := st.InsertAcceptanceEvidence(ctx, projectID, itemID, userID, input, store.AcceptanceEvidenceFingerprint(input, 1), 1)
		saveErr = err
	}()
	time.Sleep(300 * time.Millisecond)
	if err := tx.Commit(ctx); err != nil {
		t.Fatalf("commit holder: %v", err)
	}
	<-done
	if !errors.Is(saveErr, store.ErrEvidenceRevisionStale) {
		t.Fatalf("a concurrent revision bump must block the save, got %v", saveErr)
	}
	if revision := revisionQuery(ctx, t, pool, itemID); revision != 2 {
		t.Fatalf("revision must be 2, got %d", revision)
	}
	if rows := evidenceRowCount(ctx, t, pool, itemID); rows != 0 {
		t.Fatalf("no evidence may be stored for a stale revision, got %d", rows)
	}

	// 2) Two identical saves racing: one wins, the loser returns the winner's
	// row instead of a unique violation (never a 500).
	fingerprint := store.AcceptanceEvidenceFingerprint(input, 2)
	type outcome struct {
		id      string
		created bool
		err     error
	}
	results := make([]outcome, 2)
	var wait sync.WaitGroup
	for index := range results {
		wait.Add(1)
		go func(index int) {
			defer wait.Done()
			row, created, err := st.InsertAcceptanceEvidence(ctx, projectID, itemID, userID, input, fingerprint, 2)
			results[index] = outcome{id: row.ID, created: created, err: err}
		}(index)
	}
	wait.Wait()
	for _, result := range results {
		if result.err != nil {
			t.Fatalf("a duplicate save must not fail: %v", result.err)
		}
	}
	if results[0].id != results[1].id {
		t.Fatalf("both saves must return the same row: %+v", results)
	}
	if results[0].created == results[1].created {
		t.Fatalf("exactly one save may create the row: %+v", results)
	}
	if rows := evidenceRowCount(ctx, t, pool, itemID); rows != 1 {
		t.Fatalf("duplicate saves must store one row, got %d", rows)
	}

	// 3) The same confirmation filed for the newer revision is new evidence.
	confirmation := store.AcceptanceEvidenceInput{
		Kind: "human_conclusion", Verdict: evidencePtr("pass"), Note: evidencePtr("一版通过"),
	}
	first, created, err := st.InsertAcceptanceEvidence(ctx, projectID, itemID, userID, confirmation,
		store.AcceptanceEvidenceFingerprint(confirmation, 2), 2)
	if err != nil || !created {
		t.Fatalf("first confirmation: created=%v err=%v", created, err)
	}
	if _, err := pool.Exec(ctx, `UPDATE work_items SET revision = revision + 1 WHERE id = $1::uuid`, itemID); err != nil {
		t.Fatalf("bump to r3: %v", err)
	}
	second, created, err := st.InsertAcceptanceEvidence(ctx, projectID, itemID, userID, confirmation,
		store.AcceptanceEvidenceFingerprint(confirmation, 3), 3)
	if err != nil || !created {
		t.Fatalf("second confirmation: created=%v err=%v", created, err)
	}
	if first.ID == second.ID {
		t.Fatal("the newer revision must store a new evidence row")
	}
	if second.WorkItemRevision != 3 {
		t.Fatalf("new row revision: %d", second.WorkItemRevision)
	}
}

func seedUUID(prefix string, seed int64) string {
	return prefix + "0000-0000-4000-8000-" + fmt.Sprintf("%012d", seed%1000000000000)
}

func revisionQuery(ctx context.Context, t *testing.T, pool *pgxpool.Pool, itemID string) int {
	var revision int
	if err := pool.QueryRow(ctx, `SELECT revision FROM work_items WHERE id = $1::uuid`, itemID).Scan(&revision); err != nil {
		t.Fatalf("read revision: %v", err)
	}
	return revision
}

func evidenceRowCount(ctx context.Context, t *testing.T, pool *pgxpool.Pool, itemID string) int {
	var count int
	if err := pool.QueryRow(ctx, `SELECT count(*) FROM work_item_acceptance_evidence WHERE work_item_id = $1::uuid`, itemID).Scan(&count); err != nil {
		t.Fatalf("count evidence: %v", err)
	}
	return count
}

func evidenceRow(kind, verdict, testStatus string, revision int) store.AcceptanceEvidence {
	row := store.AcceptanceEvidence{Kind: kind, WorkItemRevision: revision}
	if verdict != "" {
		row.Verdict = evidencePtr(verdict)
	}
	if testStatus != "" {
		row.TestStatus = evidencePtr(testStatus)
	}
	return row
}

func TestAcceptanceEvidenceConclusion(t *testing.T) {
	pullRequest := evidenceRow("pull_request", "", "", 1)
	commit := evidenceRow("commit", "", "", 1)

	onlyLinks := store.SummarizeAcceptanceEvidence([]store.AcceptanceEvidence{pullRequest, commit}, 1)
	if onlyLinks.Conclusion != "unknown" {
		t.Fatalf("links alone must stay unknown, got %s", onlyLinks.Conclusion)
	}
	if len(onlyLinks.KindsPresent) != 2 || onlyLinks.KindsPresent[0] != "pull_request" || onlyLinks.KindsPresent[1] != "commit" {
		t.Fatalf("kinds present: %v", onlyLinks.KindsPresent)
	}
	if len(onlyLinks.MissingKinds) != 2 || onlyLinks.MissingKinds[0] != "test_result" {
		t.Fatalf("missing kinds: %v", onlyLinks.MissingKinds)
	}

	passed := store.SummarizeAcceptanceEvidence([]store.AcceptanceEvidence{evidenceRow("human_conclusion", "pass", "", 1)}, 1)
	if passed.Conclusion != "satisfied" || len(passed.Conflicts) != 0 {
		t.Fatalf("human pass: %+v", passed)
	}

	failedTest := store.SummarizeAcceptanceEvidence([]store.AcceptanceEvidence{evidenceRow("test_result", "", "failed", 1)}, 1)
	if failedTest.Conclusion != "not_satisfied" {
		t.Fatalf("failed test: %+v", failedTest)
	}

	conflicted := store.SummarizeAcceptanceEvidence([]store.AcceptanceEvidence{
		evidenceRow("human_conclusion", "pass", "", 1),
		evidenceRow("test_result", "", "failed", 1),
	}, 1)
	if conflicted.Conclusion != "not_satisfied" {
		t.Fatalf("conflict must force not_satisfied: %+v", conflicted)
	}
	if len(conflicted.Conflicts) != 1 || conflicted.Conflicts[0] != "current_revision_has_conflicting_conclusions" {
		t.Fatalf("conflict marker: %v", conflicted.Conflicts)
	}
	if !conflicted.SelfReported {
		t.Fatal("evidence is always self-reported")
	}

	skipped := store.SummarizeAcceptanceEvidence([]store.AcceptanceEvidence{evidenceRow("test_result", "", "skipped", 1)}, 1)
	if skipped.Conclusion != "unknown" {
		t.Fatalf("skipped test must stay unknown: %+v", skipped)
	}
}

func TestAcceptanceEvidenceStale(t *testing.T) {
	base := time.Date(2026, 11, 17, 10, 0, 0, 0, time.UTC)
	oldPass := evidenceRow("human_conclusion", "pass", "", 1)
	oldPass.ID = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa1"
	oldPass.CreatedAt = base
	freshCommit := evidenceRow("commit", "", "", 2)
	freshCommit.ID = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa2"
	freshCommit.CreatedAt = base.Add(time.Minute)

	summary := store.SummarizeAcceptanceEvidence([]store.AcceptanceEvidence{oldPass, freshCommit}, 2)
	if summary.Conclusion != "unknown" {
		t.Fatalf("a stale pass must not satisfy the current revision: %+v", summary)
	}
	if summary.CurrentCount != 1 || summary.StaleCount != 1 {
		t.Fatalf("counts: %+v", summary)
	}
	if len(summary.KindsPresent) != 1 || summary.KindsPresent[0] != "commit" {
		t.Fatalf("stale kinds must not count as present: %v", summary.KindsPresent)
	}

	entries := []store.AcceptanceEvidenceEntry{
		store.ToAcceptanceEntry(oldPass, 2),
		store.ToAcceptanceEntry(freshCommit, 2),
	}
	if !entries[0].Stale || entries[1].Stale {
		t.Fatalf("stale flags: %+v", entries)
	}

	rows := []store.AcceptanceEvidence{freshCommit, oldPass}
	store.SortAcceptanceEvidence(rows)
	if rows[0].ID != oldPass.ID || rows[1].ID != freshCommit.ID {
		t.Fatalf("list order: %+v", rows)
	}
}
