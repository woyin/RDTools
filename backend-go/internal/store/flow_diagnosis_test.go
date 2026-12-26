package store

import "testing"

func TestFlowDiagnosisHelpers(t *testing.T) {
	if got := flowSeverityForCount(0, 10, 20); got != "ok" {
		t.Fatalf("expected ok, got %s", got)
	}
	if got := flowSeverityForCount(10, 10, 20); got != "warning" {
		t.Fatalf("expected warning, got %s", got)
	}
	if got := flowSeverityForCount(20, 10, 20); got != "critical" {
		t.Fatalf("expected critical, got %s", got)
	}
	if got := flowSeverityForDays(7, 3, 7); got != "critical" {
		t.Fatalf("expected critical days, got %s", got)
	}
	categories := map[string]string{"done": "done", "in_progress": "in_progress", "needs_validation": "in_progress"}
	if got := flowReworkKind("done", "in_progress", categories); got != "reopened_from_done" {
		t.Fatalf("expected reopened_from_done, got %q", got)
	}
	if got := flowReworkKind("needs_validation", "in_progress", categories); got != "validation_regression" {
		t.Fatalf("expected validation_regression, got %q", got)
	}
	if got := flowReworkKind("needs_review", "in_progress", categories); got != "" {
		t.Fatalf("expected no rework, got %q", got)
	}
	if got := FlowDiagnosisKindLabel("abnormal_rework"); got != "异常返工" {
		t.Fatalf("unexpected label %q", got)
	}
}
