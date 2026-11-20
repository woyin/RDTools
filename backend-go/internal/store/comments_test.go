package store

import (
	"reflect"
	"strings"
	"testing"
)

func TestCommentMentionExtraction(t *testing.T) {
	id := "01234567-89ab-cdef-0123-456789abcdef"
	text := "@[甲](user:" + id + ") @[重复](user:0123456789ABCDEF0123456789ABCDEF) @[坏](user:------------------------------------) @[换\n行](user:" + id + ")"
	if got := ExtractCommentMentionIDs(text); !reflect.DeepEqual(got, []string{id}) {
		t.Fatalf("mentions=%v", got)
	}
	if got := ExtractCommentMentionIDs(""); len(got) != 0 {
		t.Fatal(got)
	}
}
func TestCommentEmailRendering(t *testing.T) {
	text, body := renderCommentEmail("提及", "标题<&\"'", "第一行\n第二行<script>", "/browse/ABC-1", "https://example.test/")
	if !strings.Contains(text, "查看详情：https://example.test/browse/ABC-1") || !strings.Contains(text, "通知偏好设置：https://example.test/notifications") {
		t.Fatal(text)
	}
	if strings.Contains(body, "<script>") || !strings.Contains(body, "&lt;script&gt;") || !strings.Contains(body, "第一行<br/>第二行") || !strings.Contains(body, "&quot;&#x27;") {
		t.Fatal(body)
	}
	text, _ = renderCommentEmail("新评论", "标题", "正文", "", "https://example.test/")
	if !strings.Contains(text, "查看详情：https://example.test\n") {
		t.Fatal(text)
	}
}
