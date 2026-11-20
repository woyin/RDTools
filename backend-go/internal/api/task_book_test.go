package api

// Z2-T4: the Go task book must reproduce the Python renderer byte for byte.
// The original golden file is stored in testdata for standalone Go tests.

import (
	"os"
	"strings"
	"testing"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

func ptr(value string) *string { return &value }

func day(value time.Time) *time.Time { return &value }

func goldenTaskBook() store.TaskBook {
	return store.TaskBook{
		Key:                  ptr("RD-7"),
		Title:                "任务书导出",
		Revision:             3,
		Type:                 "requirement",
		Status:               "ready_for_planning",
		Priority:             "high",
		Owner:                ptr("林责"),
		SprintName:           ptr("Sprint 12"),
		SprintStart:          day(time.Date(2026, 1, 5, 0, 0, 0, 0, time.UTC)),
		SprintEnd:            day(time.Date(2026, 1, 16, 0, 0, 0, 0, time.UTC)),
		Parent:               &store.TaskBookRef{Key: ptr("RD-6"), Title: "父事项", SameProject: true},
		Labels:               []string{"验收", "backend"},
		Description:          ptr("支持按 id 导出 Markdown 任务书。\n第二行原样保留：不做转义。"),
		ExecutionConstraints: ptr("仅只读；不写审计。"),
		AcceptanceCriteria:   ptr("导出正文逐字节稳定。"),
		AcceptanceItems: []store.TaskBookAcceptanceItem{
			{ID: ptr("a2"), Text: "返回 text/markdown"},
			{ID: ptr("a1"), Text: "末尾恰好一个换行"},
		},
		Questions: []string{"是否需要 by-key 导出？", "revision 冲突返回 409？"},
		Blocks:    []store.TaskBookRef{{Key: ptr("RD-8"), Title: "被阻塞事项", SameProject: true}},
		BlockedBy: []store.TaskBookRef{{Key: ptr("RD-5"), Title: "前置事项", SameProject: true}},
	}
}

func TestTaskBookExportMatchesPythonGoldenFile(t *testing.T) {
	golden, err := os.ReadFile("testdata/task_book_expected.md")
	if err != nil {
		t.Fatalf("read golden file: %v", err)
	}
	rendered := store.RenderTaskBook(goldenTaskBook())
	if rendered != string(golden) {
		t.Fatalf("task book differs from the Python golden file:\n--- go ---\n%s\n--- python ---\n%s", rendered, string(golden))
	}
}

func TestTaskBookExportKeepsUnknownAndKeyOnly(t *testing.T) {
	book := store.TaskBook{
		Title:    "只有标题",
		Revision: 1,
		Type:     "requirement",
		Status:   "needs_triage",
		Priority: "medium",
		// Cross-project dependencies and parents never leak a title.
		Parent:    &store.TaskBookRef{Key: ptr("XX-1"), Title: "不该出现的标题", SameProject: false},
		Blocks:    []store.TaskBookRef{{Key: ptr("XX-2"), Title: "也不该出现", SameProject: false}},
		Questions: []string{"还需要确认吗？"},
	}
	rendered := store.RenderTaskBook(book)

	for _, expected := range []string{
		"# 未知 只有标题\n\n",
		"- key: 未知\n",
		"- revision: 1\n",
		"- owner: 未知\n",
		"- sprint: 未知\n",
		"- parent: XX-1\n",
		"- labels: 未知\n",
		"## 目标\n\n未知\n",
		"### 验收项\n\n未知\n",
		"## 未决问题\n\n- 还需要确认吗？\n",
		"## 依赖\n\n- blocks: XX-2\n",
	} {
		if !strings.Contains(rendered, expected) {
			t.Fatalf("missing %q in:\n%s", expected, rendered)
		}
	}
	if strings.Contains(rendered, "不该出现的标题") || strings.Contains(rendered, "也不该出现") {
		t.Fatalf("cross-project titles leaked:\n%s", rendered)
	}
	if !strings.HasSuffix(rendered, "\n") || strings.HasSuffix(rendered, "\n\n") {
		t.Fatalf("the document must end with exactly one newline:\n%q", rendered)
	}
	if strings.Contains(rendered, "\r") {
		t.Fatalf("line endings must be \\n:\n%q", rendered)
	}
}
