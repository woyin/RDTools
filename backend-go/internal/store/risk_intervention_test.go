package store

import (
	"testing"
	"time"
)

func TestE15RiskInterventionHelpers(t *testing.T) {
	if got := riskInterventionFingerprint("waiting", "w1"); got != "waiting:w1" {
		t.Fatalf("fingerprint=%q", got)
	}
	if riskInterventionFingerprint("waiting", "w1") == riskInterventionFingerprint("waiting", "w2") {
		t.Fatal("fingerprints collided")
	}
	if got := riskInterventionIntervalOrDefault(0); got != 60 {
		t.Fatalf("default interval=%d", got)
	}
	if got := riskInterventionIntervalOrDefault(15); got != 15 {
		t.Fatalf("custom interval=%d", got)
	}
	owner := "u1"
	result := FlowDiagnosisResult{Diagnoses: []FlowDiagnosisCategory{
		{Kind: "waiting", Severity: "critical", Items: []FlowDiagnosisItem{{WorkItemID: "w1", Title: "等待", Severity: "critical", OwnerID: &owner, WaitingDays: 9, Reasons: []string{"超时"}}}},
		{Kind: "backlog", Severity: "ok", Items: []FlowDiagnosisItem{{WorkItemID: "w2", Title: "积压", Severity: "ok"}}},
		{Kind: "abnormal_rework", Severity: "warning", Items: []FlowDiagnosisItem{{WorkItemID: "w3", Title: "返工", Severity: "warning", ReworkCount: 2}}},
	}}
	findings := riskInterventionFindings(result)
	if len(findings) != 2 {
		t.Fatalf("findings=%+v", findings)
	}
	now := time.Date(2026, 1, 2, 3, 4, 5, 0, time.UTC)
	ev := riskInterventionNewEvidence(findings[0], now)
	if ev.State != "open" || ev.Severity != "critical" || ev.OwnerID == nil || *ev.OwnerID != owner {
		t.Fatalf("evidence=%+v", ev)
	}
	raw, err := riskInterventionEncodeEvidence(ev)
	if err != nil {
		t.Fatal(err)
	}
	parsed, err := riskInterventionParseEvidence(raw)
	if err != nil || parsed.Fingerprint != ev.Fingerprint || parsed.WorkItemID != "w1" {
		t.Fatalf("parsed=%+v err=%v", parsed, err)
	}
	recovered := parsed
	recovered.State = "recovered"
	recovered.RetrospectiveWorkItemID = nil
	if got := riskInterventionOutcome(recovered); got != "recovered_without_retrospective" {
		t.Fatalf("outcome=%q", got)
	}
	itemID := "retro1"
	recovered.RetrospectiveWorkItemID = &itemID
	if got := riskInterventionOutcome(recovered); got != "recovered_after_retrospective" {
		t.Fatalf("outcome=%q", got)
	}
	cfg := RiskInterventionAutoScanConfig{Enabled: true, IntervalMinutes: 30}
	if !riskInterventionDue(cfg, now) {
		t.Fatal("never-scanned enabled config should be due")
	}
	last := now.Add(-10 * time.Minute)
	cfg.LastScanAt = &last
	if riskInterventionDue(cfg, now) {
		t.Fatal("recent scan should not be due")
	}
	last = now.Add(-40 * time.Minute)
	if !riskInterventionDue(cfg, now) {
		t.Fatal("old scan should be due")
	}
	cfg.Enabled = false
	if riskInterventionDue(cfg, now) {
		t.Fatal("disabled config must not be due")
	}
}
