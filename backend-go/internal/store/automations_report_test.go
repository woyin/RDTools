package store

// normalizeAutomationReport is pure report post-processing, so these tests need no database.

import (
	"reflect"
	"strings"
	"testing"
)

func automationReportTestValues() map[string]any {
	return map[string]any{
		"metrics.completed.count": float64(12),
		"metrics.completed.rate":  float64(0.123456789),
		"period.ready":            true,
		"period.blocked":          false,
		"period.label":            "第3周",
	}
}

func automationReportTestSection(t *testing.T, out map[string]any, section string) []map[string]any {
	t.Helper()
	items, ok := out[section].([]map[string]any)
	if !ok {
		t.Fatalf("section %s is %T, want []map[string]any", section, out[section])
	}
	return items
}

func TestNormalizeAutomationReportRendersPlaceholders(t *testing.T) {
	raw := map[string]any{
		"summary": "本周完成 {{metrics.completed.count}} 项任务",
		"highlights": []any{
			map[string]any{"text": "状态 {{period.label}}", "work_item_ids": []any{"w1", "w2", "w1", "missing", 5}},
			map[string]any{"text": "无有效引用", "work_item_ids": []any{"missing"}},
			map[string]any{"text": "缺少引用字段"},
			"不是对象",
		},
		"risks":      []any{},
		"next_steps": []any{map[string]any{"text": "完成率 {{metrics.completed.rate}}", "work_item_ids": []any{"w2"}}},
	}
	out, err := normalizeAutomationReport(raw, automationReportTestValues(), []string{"w1", "w2"})
	if err != nil {
		t.Fatalf("normalizeAutomationReport returned error: %v", err)
	}
	if out["summary"] != "本周完成 {{metrics.completed.count}} 项任务" {
		t.Fatalf("summary = %v, want the original text", out["summary"])
	}
	rendered := out["rendered"].(map[string]any)
	if rendered["summary"] != "本周完成 12 项任务" {
		t.Fatalf("rendered summary = %v", rendered["summary"])
	}
	highlights := automationReportTestSection(t, out, "highlights")
	if len(highlights) != 1 {
		t.Fatalf("highlights items = %d, want 1", len(highlights))
	}
	if highlights[0]["text"] != "状态 {{period.label}}" {
		t.Fatalf("highlight text = %v", highlights[0]["text"])
	}
	if ids := highlights[0]["work_item_ids"]; !reflect.DeepEqual(ids, []string{"w1", "w2"}) {
		t.Fatalf("highlight ids = %v, want the known ids once each in input order", ids)
	}
	renderedHighlights := rendered["highlights"].([]map[string]any)
	if renderedHighlights[0]["text"] != "状态 第3周" {
		t.Fatalf("rendered highlight = %v; values may still render digits into the output", renderedHighlights[0]["text"])
	}
	if len(automationReportTestSection(t, out, "risks")) != 0 {
		t.Fatalf("risks must stay empty when the generated list is empty")
	}
	nextSteps := automationReportTestSection(t, out, "next_steps")
	if len(nextSteps) != 1 || nextSteps[0]["text"] != "完成率 {{metrics.completed.rate}}" {
		t.Fatalf("next_steps = %v", nextSteps)
	}
	if renderedNext := rendered["next_steps"].([]map[string]any); renderedNext[0]["text"] != "完成率 0.123457" {
		t.Fatalf("rendered next step = %v, want six significant digits", renderedNext[0]["text"])
	}
	want := map[string]map[string]string{
		"metrics.completed.count": {"value": "12", "source": "metrics.completed.count"},
		"metrics.completed.rate":  {"value": "0.123457", "source": "metrics.completed.rate"},
		"period.label":            {"value": "第3周", "source": "period.label"},
	}
	if used := out["placeholders"]; !reflect.DeepEqual(used, want) {
		t.Fatalf("placeholders = %v, want %v", used, want)
	}
}

func TestNormalizeAutomationReportRendersBooleansAsChinese(t *testing.T) {
	raw := map[string]any{"summary": "就绪 {{period.ready}} 阻塞 {{period.blocked}}"}
	out, err := normalizeAutomationReport(raw, automationReportTestValues(), nil)
	if err != nil {
		t.Fatalf("normalizeAutomationReport returned error: %v", err)
	}
	rendered := out["rendered"].(map[string]any)
	if rendered["summary"] != "就绪 是 阻塞 否" {
		t.Fatalf("rendered summary = %v", rendered["summary"])
	}
}

func TestNormalizeAutomationReportRejectsInvalidSummary(t *testing.T) {
	values := automationReportTestValues()
	values["Metrics.Count"] = float64(1)
	cases := []struct {
		name    string
		summary any
		want    string
	}{
		{"missing", nil, "summary 必须是非空文本"},
		{"blank", "   ", "summary 必须是非空文本"},
		{"not text", 42, "summary 必须是非空文本"},
		{"too long", strings.Repeat("报", 5001), "summary 必须是非空文本"},
		{"maximum length", strings.Repeat("报", 5000), ""},
		{"unclosed placeholder", "本周 {{未闭合", "summary 包含无法解析的占位符"},
		{"stray closing braces", "本周完成 }}", "summary 包含无法解析的占位符"},
		{"latin digit", "完成 12 项", "summary 包含未经核实的数字"},
		{"measure word", "完成 三种任务", "summary 包含未经核实的数字"},
		{"idiom with two", "完成两项任务", "summary 包含未经核实的数字"},
		{"allowed idiom", "完成两种任务", ""},
		{"unknown key", "使用 {{unknown.key}}", "summary 引用了未知的指标占位符 {{unknown.key}}"},
		{"keys must be lowercase", "使用 {{Metrics.Count}}", "summary 引用了未知的指标占位符 {{Metrics.Count}}"},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			raw := map[string]any{"summary": c.summary}
			_, err := normalizeAutomationReport(raw, values, nil)
			if c.want == "" {
				if err != nil {
					t.Fatalf("normalizeAutomationReport returned error: %v", err)
				}
				return
			}
			if err == nil || err.Error() != c.want {
				t.Fatalf("error = %v, want %q", err, c.want)
			}
		})
	}
}

func TestNormalizeAutomationReportValidatesSections(t *testing.T) {
	values := automationReportTestValues()
	cases := []struct {
		name string
		raw  map[string]any
		want string
	}{
		{"highlights not a list", map[string]any{"summary": "本周", "highlights": "文本"}, "highlights 必须是列表"},
		{"null section", map[string]any{"summary": "本周", "highlights": nil}, "highlights 必须是列表"},
		{"item text type", map[string]any{"summary": "本周", "highlights": []any{
			map[string]any{"text": "正常", "work_item_ids": []any{"w1"}}, "跳过", map[string]any{"text": 1},
		}}, "highlights[2].text 必须是非空文本"},
		{"item text numbers", map[string]any{"summary": "本周", "risks": []any{map[string]any{"text": "12 项风险"}}}, "risks[0].text 包含未经核实的数字"},
		{"next steps not a list", map[string]any{"summary": "本周", "next_steps": 3}, "next_steps 必须是列表"},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			_, err := normalizeAutomationReport(c.raw, values, []string{"w1"})
			if err == nil || err.Error() != c.want {
				t.Fatalf("error = %v, want %q", err, c.want)
			}
		})
	}
}

func TestNormalizeAutomationReportKeepsEntriesAfterDroppedReferences(t *testing.T) {
	raw := map[string]any{
		"summary": "本周",
		"highlights": []any{
			map[string]any{"text": "无有效引用", "work_item_ids": []any{"missing"}},
			map[string]any{"text": "有效引用", "work_item_ids": []any{"w2"}},
		},
	}
	out, err := normalizeAutomationReport(raw, automationReportTestValues(), []string{"w1", "w2"})
	if err != nil {
		t.Fatalf("normalizeAutomationReport returned error: %v", err)
	}
	highlights := automationReportTestSection(t, out, "highlights")
	if len(highlights) != 1 || highlights[0]["text"] != "有效引用" {
		t.Fatalf("highlights = %v, want the entry after the dropped one", highlights)
	}
}

func TestNormalizeAutomationReportKeepsOnlyFirstFiftyEntries(t *testing.T) {
	entries := make([]any, 0, 60)
	for i := 0; i < 60; i++ {
		text := "结论"
		if i == 55 {
			text = "12 项结论"
		}
		entries = append(entries, map[string]any{"text": text, "work_item_ids": []any{"w1"}})
	}
	raw := map[string]any{"summary": "本周", "highlights": entries}
	out, err := normalizeAutomationReport(raw, automationReportTestValues(), []string{"w1"})
	if err != nil {
		t.Fatalf("entries beyond the first fifty must not be rendered: %v", err)
	}
	if items := automationReportTestSection(t, out, "highlights"); len(items) != 50 {
		t.Fatalf("highlights items = %d, want 50", len(items))
	}
}
