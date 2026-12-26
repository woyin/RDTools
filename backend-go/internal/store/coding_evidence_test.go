package store

import "testing"

func TestCodingEvidenceMissingAndDoDClauses(t *testing.T) {
	enabled := []string{"independent_code_review", "contract_verified"}
	checks := []WorkItemDoDCheck{{
		ClauseKey: "independent_code_review",
		Status:    "passed",
	}}
	clauses := codingEvidenceDoDClauses(enabled, checks)
	if len(clauses) != 2 {
		t.Fatalf("expected 2 clauses, got %d", len(clauses))
	}
	if clauses[0].Status != "passed" || clauses[1].Status != "missing" {
		t.Fatalf("unexpected clause statuses: %+v", clauses)
	}
	payload := CodingEvidencePayload{
		DoDClauses: clauses,
		AcceptanceEvidence: []CodingEvidenceAcceptance{{
			Kind: "commit",
		}},
	}
	missing := codingEvidenceMissing(payload)
	want := map[string]bool{
		"branch": true, "pull_request": true, "ci": true, "test": true,
		"dod:contract_verified": true,
	}
	if len(missing) != len(want) {
		t.Fatalf("missing = %v", missing)
	}
	for _, item := range missing {
		if !want[item] {
			t.Fatalf("unexpected missing entry %q in %v", item, missing)
		}
	}
	if _, ok := want["commit"]; ok {
		t.Fatal("commit evidence should not be missing")
	}
}
