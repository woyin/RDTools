package main

import (
	"bytes"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestCodecheckPassesValidPackage(t *testing.T) {
	dir := t.TempDir()
	src := `// Package sample verifies clean code rules.
package sample

// Config holds test flags.
type Config struct{}

// Run executes cleanly.
func Run(a, b bool) int {
	if a && b {
		return 1
	}
	return 0
}
`
	if err := os.WriteFile(filepath.Join(dir, "sample.go"), []byte(src), 0644); err != nil {
		t.Fatal(err)
	}
	var out, errOut bytes.Buffer
	code := run([]string{dir}, &out, &errOut)
	if code != 0 || !strings.Contains(out.String(), "VIOLATIONS=0") {
		t.Fatalf("expected 0 violations, got code=%d out=%s err=%s", code, out.String(), errOut.String())
	}
}

func TestCodecheckFlagsComplexityAndMissingDocs(t *testing.T) {
	dir := t.TempDir()
	var branches strings.Builder
	for i := 0; i < 26; i++ {
		fmt.Fprintf(&branches, "\tif n == %d { return %d }\n", i, i)
	}
	src := fmt.Sprintf(`package bad

type MissingDoc struct{}

func ExportedNoDoc() {}

func complexNoDoc(n int) int {
%s	return -1
}
`, branches.String())
	if err := os.WriteFile(filepath.Join(dir, "bad.go"), []byte(src), 0644); err != nil {
		t.Fatal(err)
	}
	var out, errOut bytes.Buffer
	code := run([]string{dir}, &out, &errOut)
	if code != 1 {
		t.Fatalf("expected exit 1, got %d out=%s", code, out.String())
	}
	for _, want := range []string{"PKGDOC", "exported type MissingDoc", "exported func ExportedNoDoc", "complexNoDoc", "cyclomatic=27"} {
		if !strings.Contains(out.String(), want) {
			t.Fatalf("missing %q in output:\n%s", want, out.String())
		}
	}
}

func TestCodecheckEnforcesOutboundHTTPBoundary(t *testing.T) {
	root := t.TempDir()
	apiDir := filepath.Join(root, "internal", "api")
	aiDir := filepath.Join(root, "internal", "ai")
	for _, d := range []string{apiDir, aiDir} {
		if err := os.MkdirAll(d, 0755); err != nil {
			t.Fatal(err)
		}
	}
	src := `// Package sample tests outbound HTTP enforcement.
package sample

import "net/http"

func call() {
	_, _ = http.Get("https://example.com")
	_ = &http.Client{}
}
`
	if err := os.WriteFile(filepath.Join(apiDir, "bad.go"), []byte(src), 0644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(aiDir, "ok.go"), []byte(src), 0644); err != nil {
		t.Fatal(err)
	}
	var out, errOut bytes.Buffer
	code := run([]string{root}, &out, &errOut)
	if code != 1 {
		t.Fatalf("expected exit 1, got %d out=%s err=%s", code, out.String(), errOut.String())
	}
	if !strings.Contains(out.String(), "OUTBOUND") || !strings.Contains(out.String(), "internal/api/bad.go") {
		t.Fatalf("expected OUTBOUND violation in internal/api/bad.go, got:\n%s", out.String())
	}
	if strings.Contains(out.String(), "internal/ai/ok.go") {
		t.Fatalf("internal/ai should be exempt from OUTBOUND rule, got:\n%s", out.String())
	}
}
