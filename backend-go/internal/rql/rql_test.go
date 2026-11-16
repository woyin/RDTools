package rql

import (
	"strings"
	"testing"
)

func TestLexerEmitsPositionsAndSkipsSpaces(t *testing.T) {
	tokens, err := Tokenize("status = done")
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(tokens) != 3 {
		t.Fatalf("expected 3 tokens, got %d: %+v", len(tokens), tokens)
	}
	if tokens[0].Kind != TokenIdent || tokens[0].Value != "status" || tokens[0].Position != 0 {
		t.Fatalf("first token wrong: %+v", tokens[0])
	}
	if tokens[1].Kind != TokenOp || tokens[1].Value != "=" || tokens[1].Position != 7 {
		t.Fatalf("operator token wrong: %+v", tokens[1])
	}
	if tokens[2].Position != 9 {
		t.Fatalf("value position wrong: %+v", tokens[2])
	}
}

func TestLexerRejectsInjectionCharacters(t *testing.T) {
	for _, text := range []string{"status = done;", "text ~ a--b", "status = done && 1"} {
		if _, err := Tokenize(text); err == nil {
			t.Fatalf("expected a lexer error for %q", text)
		}
	}
	err := func() error {
		_, failure := Tokenize("status = 'open")
		return failure
	}()
	rqlErr, ok := err.(*Error)
	if !ok || rqlErr.Message != "字符串缺少结束引号" || rqlErr.Position != 9 {
		t.Fatalf("unterminated string error wrong: %+v", err)
	}
}

func TestParserPrecedenceIsNotThenAndThenOr(t *testing.T) {
	query, err := Parse("NOT type = bug AND status = done OR priority = high")
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	top, ok := query.Where.(Or)
	if !ok || len(top.Parts) != 2 {
		t.Fatalf("expected OR at the top with two parts: %+v", query.Where)
	}
	left, ok := top.Parts[0].(And)
	if !ok || len(left.Parts) != 2 {
		t.Fatalf("expected AND as the left OR branch: %+v", top.Parts[0])
	}
	if _, ok := left.Parts[0].(Not); !ok {
		t.Fatalf("NOT must bind tighter than AND: %+v", left.Parts[0])
	}
}

func TestParserHonoursParenthesesAndOrderBy(t *testing.T) {
	query, err := Parse("(type = bug OR status = done) AND NOT text ~ 'x' ORDER BY priority ASC, created DESC")
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if _, ok := query.Where.(And); !ok {
		t.Fatalf("parentheses must group into AND: %+v", query.Where)
	}
	if len(query.Order) != 2 {
		t.Fatalf("expected two order items, got %+v", query.Order)
	}
	if query.Order[0].Field != "priority" || query.Order[0].Desc {
		t.Fatalf("first order item wrong: %+v", query.Order[0])
	}
	if query.Order[1].Field != "created" || !query.Order[1].Desc {
		t.Fatalf("second order item wrong: %+v", query.Order[1])
	}
}

func TestParserReportsErrorPositions(t *testing.T) {
	cases := []struct {
		text     string
		message  string
		position int
	}{
		{"", "查询为空", 0},
		{"fixVersion = 1", "未知字段 fixVersion", 0},
		{"status = done trailing", "查询末尾有多余内容", 14},
		{"status", "比较缺少运算符", 6},
		{"labels IN done", "IN 后需要左括号", 10},
		{"(status = done", "查询意外结束", 14},
		{"status = ", "查询意外结束", 9},
		{"order = 1", "期望字段名，得到关键字 order", 0},
	}
	for _, testCase := range cases {
		_, err := Parse(testCase.text)
		rqlErr, ok := err.(*Error)
		if !ok {
			t.Fatalf("%q: expected an RQL error, got %v", testCase.text, err)
		}
		if rqlErr.Message != testCase.message || rqlErr.Position != testCase.position {
			t.Fatalf("%q: got (%q, %d), want (%q, %d)", testCase.text,
				rqlErr.Message, rqlErr.Position, testCase.message, testCase.position)
		}
	}
}

func TestParserRequiresQuotesForKeywordValues(t *testing.T) {
	if _, err := Parse("status = order"); err == nil {
		t.Fatal("bare keyword value must be rejected")
	}
	if _, err := Parse("status = 'order'"); err != nil {
		t.Fatalf("quoted keyword value must parse: %v", err)
	}
}

func compile(t *testing.T, text string, scope Scope) (*Compiled, error) {
	t.Helper()
	query, err := Parse(text)
	if err != nil {
		return nil, err
	}
	return Compile(query, scope)
}

func TestCompilerBindsValuesInsteadOfSplicingThem(t *testing.T) {
	scope := Scope{UserID: "11111111-1111-4111-8111-111111111111", IsAdmin: true}
	compiled, err := compile(t, `text ~ "'; DROP TABLE work_items; --"`, scope)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if strings.Contains(strings.ToUpper(compiled.Where), "DROP TABLE") {
		t.Fatalf("user text reached the SQL: %s", compiled.Where)
	}
	if len(compiled.Args) != 1 {
		t.Fatalf("expected one bound argument, got %+v", compiled.Args)
	}
	pattern, ok := compiled.Args[0].(string)
	if !ok || pattern != "%'; DROP TABLE work_items; --%" {
		t.Fatalf("argument not bound as a pattern: %+v", compiled.Args[0])
	}
}

func TestCompilerAppendsVisibilityForNonAdmins(t *testing.T) {
	scope := Scope{UserID: "11111111-1111-4111-8111-111111111111"}
	compiled, err := compile(t, "status = done OR status = closed", scope)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if !strings.Contains(compiled.Where, "project_members") || strings.Contains(compiled.Where, " TRUE") {
		t.Fatalf("visibility clause missing: %s", compiled.Where)
	}
	adminCompiled, err := compile(t, "status = done", Scope{UserID: scope.UserID, IsAdmin: true})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if strings.Contains(adminCompiled.Where, "project_members") || strings.Contains(adminCompiled.Where, "w.reporter_id") {
		t.Fatalf("admin query must not carry a visibility clause: %s", adminCompiled.Where)
	}
}

func TestCompilerOrderAndDefaults(t *testing.T) {
	scope := Scope{UserID: "11111111-1111-4111-8111-111111111111", IsAdmin: true}
	compiled, err := compile(t, "status = done ORDER BY key DESC", scope)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if compiled.Order != " ORDER BY p.key DESC NULLS LAST, w.number DESC NULLS LAST" {
		t.Fatalf("key ordering wrong: %s", compiled.Order)
	}
	plain, err := compile(t, "status = done", scope)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if plain.Order != " ORDER BY w.created_at DESC" {
		t.Fatalf("default ordering wrong: %s", plain.Order)
	}
}

func TestCompilerRejectsUnsupportedCombinations(t *testing.T) {
	scope := Scope{UserID: "11111111-1111-4111-8111-111111111111", IsAdmin: true}
	for _, text := range []string{
		"text = x",
		"key IS EMPTY",
		"statusCategory = nope",
		"assignee = openSprints()",
		"created >= 不存在的日期",
		"storyPoints = abc",
		"sprint = bogusSprints()",
	} {
		if _, err := compile(t, text, scope); err == nil {
			t.Fatalf("expected a compile error for %q", text)
		}
	}
}

func TestCompilerKeepsSetFunctions(t *testing.T) {
	scope := Scope{UserID: "11111111-1111-4111-8111-111111111111", IsAdmin: true}
	compiled, err := compile(t, "assignee = currentUser() AND sprint IN openSprints()", scope)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if !strings.Contains(compiled.Where, "s.status = ANY($2)") {
		t.Fatalf("sprint function not compiled: %s", compiled.Where)
	}
	statuses, ok := compiled.Args[1].([]string)
	if !ok || len(statuses) != 2 || statuses[0] != "planning" {
		t.Fatalf("unexpected sprint statuses: %+v", compiled.Args[1])
	}
}
