package store

import (
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/ai"
)

func TestE12CodingReviewValidation(t *testing.T) {
	if err := ValidateCodingReviewRequest(CodingReviewRequest{}); err == nil {
		t.Fatal("empty diff should fail")
	}
	if err := ValidateCodingReviewRequest(CodingReviewRequest{Diff: strings.Repeat("a", CodingReviewMaxDiffChars+1)}); err == nil {
		t.Fatal("oversized diff should fail")
	}
	if err := ValidateCodingReviewRequest(CodingReviewRequest{Diff: "+ok"}); err != nil {
		t.Fatalf("valid diff rejected: %v", err)
	}
	valid := `{"summary":"ok","requirement_coverage":[],"code_risks":[],"test_gaps":[]}`
	result, err := ParseCodingReviewResponse(valid)
	if err != nil || result.Summary != "ok" || result.RequirementCoverage == nil || result.CodeRisks == nil || result.TestGaps == nil {
		t.Fatalf("valid response rejected: %+v err=%v", result, err)
	}
	bad := []string{
		`not-json`,
		`{"summary":"x","requirement_coverage":[],"code_risks":[]}`,
		`{"summary":"","requirement_coverage":[],"code_risks":[],"test_gaps":[]}`,
		`{"summary":"x","requirement_coverage":{},"code_risks":[],"test_gaps":[]}`,
		`{"summary":"x","requirement_coverage":[{"requirement":"a","status":"bogus"}],"code_risks":[],"test_gaps":[]}`,
		`{"summary":"x","requirement_coverage":[],"code_risks":[{"severity":"severe","title":"a","description":"b"}],"test_gaps":[]}`,
		`{"summary":"x","requirement_coverage":[],"code_risks":[],"test_gaps":[{"severity":"high","title":"a","description":"b","suggested_test":123}]}`,
	}
	for _, raw := range bad {
		if _, err := ParseCodingReviewResponse(raw); err == nil {
			t.Fatalf("expected invalid response for %s", raw)
		}
	}
	secret := "password=E12_STORE_SECRET_123"
	raw := "{\"summary\":\"" + secret + "\",\"requirement_coverage\":[],\"code_risks\":[],\"test_gaps\":[]}"
	redacted, err := ParseCodingReviewResponse(raw)
	if err != nil || strings.Contains(redacted.Summary, "E12_STORE_SECRET_123") {
		t.Fatalf("response not redacted: %+v err=%v", redacted, err)
	}
}

func TestE12CodingReviewPromptRedaction(t *testing.T) {
	item := WorkItem{ID: "item-1", Title: "title", Description: stringPtr("desc")}
	messages, redacted, err := BuildCodingReviewMessages(item, CodingContext{}, CodingEvidencePayload{}, CodingReviewRequest{
		Diff: "+token=ghp_aaaaaaaaaaaaaaaaaaaaaaaaaaaa",
	})
	if err != nil || !redacted {
		t.Fatalf("prompt redaction failed: %v redacted=%v", err, redacted)
	}
	joined := messages[0].Content + messages[1].Content
	if strings.Contains(joined, "ghp_aaaaaaaaaaaaaaaaaaaaaaaaaaaa") {
		t.Fatalf("prompt leaked secret: %s", joined)
	}
	if !strings.Contains(joined, "requirement_coverage") || !strings.Contains(joined, "code_risks") || !strings.Contains(joined, "test_gaps") {
		t.Fatalf("prompt missing schema: %s", joined)
	}
	if _, err := ParseCodingReviewResponse("not-json"); err == nil {
		t.Fatal("expected parse error")
	} else if aiErr, ok := err.(*ai.Error); !ok || aiErr.Code != ai.CodeInvalidDraftResponse {
		t.Fatalf("expected ai invalid draft error, got %v", err)
	}
}

func stringPtr(value string) *string { return &value }
