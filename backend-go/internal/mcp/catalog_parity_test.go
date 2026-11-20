package mcp

import (
	"encoding/json"
	"os"
	"slices"
	"testing"
)

// The fixture records the legacy MCP tool inventory and authorization policies.
func TestCatalogParity(t *testing.T) {
	raw, err := os.ReadFile("testdata/tool_catalog.json")
	if err != nil {
		t.Fatal(err)
	}
	var baseline struct {
		Tools []struct {
			Name             string   `json:"name"`
			Module           string   `json:"module"`
			Resource         string   `json:"resource"`
			Action           string   `json:"action"`
			ProjectSource    string   `json:"project_source"`
			Collection       bool     `json:"collection"`
			ProjectVia       []string `json:"project_via"`
			ObjectIDArgument string   `json:"object_id_argument"`
		} `json:"tools"`
		PolymorphicParents map[string]string `json:"polymorphic_parents"`
	}
	if err := json.Unmarshal(raw, &baseline); err != nil {
		t.Fatal(err)
	}
	s := New(nil, Options{})
	if len(baseline.Tools) != 103 || len(s.tools) != 103 || len(s.policies) != 103 {
		t.Fatalf("baseline tools=%d, Go tools=%d, Go policies=%d", len(baseline.Tools), len(s.tools), len(s.policies))
	}
	seen := make(map[string]bool, len(baseline.Tools))
	for _, want := range baseline.Tools {
		if want.Name == "" || want.Module == "" || seen[want.Name] {
			t.Fatalf("invalid or duplicate tool %q (%s)", want.Name, want.Module)
		}
		seen[want.Name] = true
		if _, ok := s.tools[want.Name]; !ok {
			t.Errorf("missing %s (%s)", want.Name, want.Module)
		}
		p, ok := s.policies[want.Name]
		if !ok {
			t.Errorf("missing policy %s", want.Name)
			continue
		}
		action, projectSource := p.Action, p.ProjectSource
		if action == "" {
			action = "view"
		}
		if projectSource == "" {
			projectSource = "none"
		}
		if p.Resource != want.Resource || action != want.Action || projectSource != want.ProjectSource || p.Collection != want.Collection || !slices.Equal(p.ProjectVia, want.ProjectVia) || (projectSource == "object" && p.ObjectIDArgument != want.ObjectIDArgument) {
			t.Errorf("policy %s: Go %+v, baseline %+v", want.Name, p, want)
		}
	}
	for name := range s.tools {
		if !seen[name] {
			t.Errorf("unexpected Go tool %s", name)
		}
	}
	if len(baseline.PolymorphicParents) != 3 || len(baseline.PolymorphicParents) != len(polymorphicParents) {
		t.Fatalf("parent allow-list size: Go %d, baseline %d", len(polymorphicParents), len(baseline.PolymorphicParents))
	}
	for parent, want := range baseline.PolymorphicParents {
		if got, ok := polymorphicParents[parent]; !ok || got != want {
			t.Errorf("parent %s: Go %q, baseline %q", parent, got, want)
		}
	}
}
