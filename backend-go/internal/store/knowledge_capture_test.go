package store

import (
	"strings"
	"testing"
)

// TestE16KnowledgeDraftRules verifies deterministic rule extraction, source
// attribution, missing notes and redaction without any model call.
func TestE16KnowledgeDraftRules(t *testing.T) {
	secret := "storeSecretE16"
	desc := "描述 password=" + secret
	item := WorkItem{
		ID: "11111111-1111-1111-1111-111111111111", Title: "E16 修复并发问题",
		Description: &desc, Type: "bug", Status: "done", Priority: "high", Revision: 3,
	}
	mat := &knowledgeMaterial{item: item}
	mat.defects = append(mat.defects, knowledgeLinkedItem{
		ID: "22222222-2222-2222-2222-222222222222", Title: "E16 缺陷", Description: "token=" + secret,
		Type: "bug", Status: "closed", LinkType: "relates_to",
	})
	mat.sources = append(mat.sources, KnowledgeSource{Type: "work_item", ID: item.ID, Title: item.Title})
	draft := buildKnowledgeDraft(item, mat)
	if draft.SourceRevision != 3 || draft.Title == "" || draft.Content == "" {
		t.Fatalf("incomplete draft: %+v", draft)
	}
	if !draft.Redacted || strings.Contains(draft.Content, secret) || !strings.Contains(draft.Content, "[REDACTED]") {
		t.Fatalf("draft not redacted: %+v", draft)
	}
	if len(draft.Sources) == 0 || len(draft.Missing) == 0 {
		t.Fatalf("draft missing provenance or missing notes: %+v", draft)
	}
	found := false
	for _, note := range draft.Missing {
		if note == "acceptance_criteria" {
			found = true
		}
	}
	if !found {
		t.Fatalf("expected acceptance_criteria missing note: %v", draft.Missing)
	}
}
