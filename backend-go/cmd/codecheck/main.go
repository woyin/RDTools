// Command codecheck enforces cyclomatic complexity, GoDoc, and safe outbound
// HTTP invariants across non-migration production packages under backend-go.
package main

import (
	"fmt"
	"go/ast"
	"go/parser"
	"go/token"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

const (
	maxCyclomaticComplexity = 25
	docRequiredComplexity   = 15
)

func main() {
	roots := os.Args[1:]
	if len(roots) == 0 {
		roots = []string{"."}
	}
	os.Exit(run(roots, os.Stdout, os.Stderr))
}

func run(roots []string, stdout, stderr io.Writer) int {
	violations, err := checkRoots(roots)
	if err != nil {
		fmt.Fprintln(stderr, err)
		return 2
	}
	for _, v := range violations {
		fmt.Fprintln(stdout, v)
	}
	fmt.Fprintf(stdout, "VIOLATIONS=%d\n", len(violations))
	if len(violations) > 0 {
		return 1
	}
	return 0
}

// checkRoots walks every root directory or explicit Go file path, checking
// non-test, non-migration Go files for package docs, GoDoc coverage, and complexity.
func checkRoots(roots []string) ([]string, error) {
	fset := token.NewFileSet()
	pkgHasDoc := map[string]bool{}
	explicitFiles := false
	var violations []string

	for _, root := range roots {
		info, err := os.Stat(root)
		if err != nil {
			return nil, fmt.Errorf("stat %s: %w", root, err)
		}
		if !info.IsDir() {
			explicitFiles = true
		}
		err = filepath.WalkDir(root, func(path string, d fs.DirEntry, walkErr error) error {
			if walkErr != nil {
				return walkErr
			}
			if d.IsDir() {
				if isSkippedDir(path) {
					return filepath.SkipDir
				}
				return nil
			}
			if !strings.HasSuffix(path, ".go") || strings.HasSuffix(path, "_test.go") {
				return nil
			}
			fileViolations := inspectFile(fset, path, pkgHasDoc)
			violations = append(violations, fileViolations...)
			return nil
		})
		if err != nil {
			return nil, err
		}
	}

	if !explicitFiles {
		for dir, ok := range pkgHasDoc {
			if !ok {
				violations = append(violations, fmt.Sprintf("PKGDOC %s missing package doc comment", dir))
			}
		}
	}
	sort.Strings(violations)
	return violations, nil
}

func isSkippedDir(path string) bool {
	clean := filepath.ToSlash(path)
	return strings.HasSuffix(clean, "/internal/migrate") ||
		clean == "internal/migrate" ||
		strings.Contains(clean, "/internal/migrate/") ||
		strings.HasPrefix(filepath.Base(clean), ".") && filepath.Base(clean) != "."
}

func inspectFile(fset *token.FileSet, path string, pkgHasDoc map[string]bool) []string {
	clean := filepath.ToSlash(path)
	data, err := os.ReadFile(path)
	if err != nil {
		return []string{fmt.Sprintf("READ %s: %v", clean, err)}
	}
	file, err := parser.ParseFile(fset, path, data, parser.ParseComments)
	if err != nil {
		return []string{fmt.Sprintf("PARSE %s: %v", clean, err)}
	}
	dir := filepath.ToSlash(filepath.Dir(path))
	if file.Doc != nil && len(file.Doc.List) > 0 {
		pkgHasDoc[dir] = true
	} else if _, exists := pkgHasDoc[dir]; !exists {
		pkgHasDoc[dir] = false
	}

	var violations []string
	for _, decl := range file.Decls {
		switch node := decl.(type) {
		case *ast.FuncDecl:
			violations = append(violations, inspectFunc(fset, clean, node)...)
		case *ast.GenDecl:
			if node.Tok == token.TYPE {
				violations = append(violations, inspectTypeSpecs(fset, clean, node)...)
			}
		}
	}
	if !allowsRawHTTPClient(clean) {
		violations = append(violations, inspectOutboundHTTP(fset, clean, file)...)
	}
	return violations
}

func inspectFunc(fset *token.FileSet, path string, fn *ast.FuncDecl) []string {
	var violations []string
	cyc := cyclomaticComplexity(fn)
	hasDoc := fn.Doc != nil && len(fn.Doc.List) > 0
	line := fset.Position(fn.Pos()).Line
	name := fn.Name.Name
	if cyc > maxCyclomaticComplexity {
		violations = append(violations, fmt.Sprintf("CYC %s:%d %s cyclomatic=%d (> %d)", path, line, name, cyc, maxCyclomaticComplexity))
	}
	if fn.Name.IsExported() && !hasDoc {
		violations = append(violations, fmt.Sprintf("DOC %s:%d exported func %s missing GoDoc", path, line, name))
	} else if cyc > docRequiredComplexity && !hasDoc {
		violations = append(violations, fmt.Sprintf("DOC %s:%d complex func %s (cyc=%d) missing doc comment", path, line, name, cyc))
	}
	return violations
}

func inspectTypeSpecs(fset *token.FileSet, path string, decl *ast.GenDecl) []string {
	var violations []string
	for _, spec := range decl.Specs {
		ts, ok := spec.(*ast.TypeSpec)
		if !ok || !ts.Name.IsExported() {
			continue
		}
		if decl.Doc == nil && ts.Doc == nil {
			line := fset.Position(ts.Pos()).Line
			violations = append(violations, fmt.Sprintf("DOC %s:%d exported type %s missing GoDoc", path, line, ts.Name.Name))
		}
	}
	return violations
}

func allowsRawHTTPClient(cleanPath string) bool {
	return strings.Contains(cleanPath, "internal/outboundhttp/") ||
		strings.Contains(cleanPath, "internal/ai/") ||
		strings.HasPrefix(cleanPath, "cmd/") ||
		strings.Contains(cleanPath, "/cmd/")
}

// inspectOutboundHTTP flags direct net/http client usage outside internal/outboundhttp and internal/ai.
func inspectOutboundHTTP(fset *token.FileSet, path string, file *ast.File) []string {
	httpAliases := map[string]bool{}
	for _, imp := range file.Imports {
		if imp.Path.Value != `"net/http"` {
			continue
		}
		if imp.Name != nil {
			if imp.Name.Name != "_" && imp.Name.Name != "." {
				httpAliases[imp.Name.Name] = true
			}
		} else {
			httpAliases["http"] = true
		}
	}
	if len(httpAliases) == 0 {
		return nil
	}
	var violations []string
	ast.Inspect(file, func(n ast.Node) bool {
		switch node := n.(type) {
		case *ast.SelectorExpr:
			id, ok := node.X.(*ast.Ident)
			if !ok || !httpAliases[id.Name] {
				return true
			}
			switch node.Sel.Name {
			case "DefaultClient", "Get", "Post", "PostForm", "Head":
				line := fset.Position(node.Pos()).Line
				violations = append(violations, fmt.Sprintf("OUTBOUND %s:%d use internal/outboundhttp instead of %s.%s", path, line, id.Name, node.Sel.Name))
			}
		case *ast.CompositeLit:
			sel, ok := node.Type.(*ast.SelectorExpr)
			if !ok {
				return true
			}
			id, ok := sel.X.(*ast.Ident)
			if ok && httpAliases[id.Name] && sel.Sel.Name == "Client" {
				line := fset.Position(node.Pos()).Line
				violations = append(violations, fmt.Sprintf("OUTBOUND %s:%d use internal/outboundhttp instead of %s.Client{}", path, line, id.Name))
			}
		}
		return true
	})
	return violations
}

// cyclomaticComplexity counts decision points in fn using standard Go AST branches.
func cyclomaticComplexity(fn *ast.FuncDecl) int {
	c := 1
	if fn.Body == nil {
		return c
	}
	ast.Inspect(fn.Body, func(n ast.Node) bool {
		switch node := n.(type) {
		case *ast.IfStmt, *ast.ForStmt, *ast.RangeStmt:
			c++
		case *ast.CaseClause:
			if len(node.List) > 0 {
				c++
			}
		case *ast.CommClause:
			if node.Comm != nil {
				c++
			}
		case *ast.BinaryExpr:
			if node.Op == token.LAND || node.Op == token.LOR {
				c++
			}
		}
		return true
	})
	return c
}
