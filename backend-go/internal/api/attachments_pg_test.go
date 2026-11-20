package api

import (
	"bytes"
	"context"
	"encoding/json"
	"mime/multipart"
	"net/http"
	"net/http/httptest"
	"net/textproto"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func attachmentUpload(t *testing.T, h *aiHarness, name, kind, entity, contentType string, data []byte) *httptest.ResponseRecorder {
	t.Helper()
	var body bytes.Buffer
	form := multipart.NewWriter(&body)
	if err := form.WriteField("entity_type", kind); err != nil {
		t.Fatal(err)
	}
	if err := form.WriteField("entity_id", entity); err != nil {
		t.Fatal(err)
	}
	header := textproto.MIMEHeader{}
	header.Set("Content-Disposition", `form-data; name="file"; filename="`+name+`"`)
	header.Set("Content-Type", contentType)
	part, err := form.CreatePart(header)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = part.Write(data); err != nil {
		t.Fatal(err)
	}
	if err = form.Close(); err != nil {
		t.Fatal(err)
	}
	r := httptest.NewRequest("POST", "/api/v1/attachments/upload", &body)
	r.Header.Set("Content-Type", form.FormDataContentType())
	r.Header.Set("Authorization", "Bearer "+h.Token)
	w := httptest.NewRecorder()
	h.Handler.ServeHTTP(w, r)
	return w
}
func TestAttachmentsLifecyclePG(t *testing.T) {
	h := wikiHarness(t)
	data := []byte("附件真实内容\n")
	w := attachmentUpload(t, h, "报告.txt", "work_item", h.ItemID, "text/plain", data)
	if w.Code != 201 {
		t.Fatal(w.Code, w.Body.String())
	}
	var a map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &a); err != nil {
		t.Fatal(err)
	}
	if _, ok := a["storage_path"]; ok {
		t.Fatal("storage path leaked")
	}
	id := a["id"].(string)
	var path string
	if err := h.Pool.QueryRow(context.Background(), `SELECT storage_path FROM attachments WHERE id=$1::uuid`, id).Scan(&path); err != nil {
		t.Fatal(err)
	}
	disk, err := os.ReadFile(path)
	if err != nil || !bytes.Equal(disk, data) {
		t.Fatalf("disk=%s err=%v", disk, err)
	}
	download := customFieldsRequest(h, h.Token, "GET", "/api/v1/attachments/"+id+"/download", nil)
	if download.Code != 200 || !bytes.Equal(download.Body.Bytes(), data) || !strings.Contains(download.Header().Get("Content-Disposition"), "attachment") {
		t.Fatal(download.Code, download.Body.String())
	}
	list := customFieldsRequest(h, h.Token, "GET", "/api/v1/attachments/?entity_type=work_item&entity_id="+h.ItemID, nil)
	if list.Code != 200 || !strings.Contains(list.Body.String(), id) {
		t.Fatal(list.Code, list.Body.String())
	}
	bad := attachmentUpload(t, h, "bad.exe", "work_item", h.ItemID, "application/octet-stream", data)
	if bad.Code != 400 {
		t.Fatal(bad.Code, bad.Body.String())
	}
	large := attachmentUpload(t, h, "large.txt", "work_item", h.ItemID, "text/plain", make([]byte, attachmentMaxSize+1))
	if large.Code != 400 {
		t.Fatal(large.Code, large.Body.String())
	}
	files, err := os.ReadDir(filepath.Dir(path))
	if err != nil || len(files) != 1 {
		t.Fatal("oversize cleanup", files, err)
	}
	wikiObject(t, h, "DELETE", "/api/v1/attachments/"+id, nil, 204)
	if _, err = os.Stat(path); !os.IsNotExist(err) {
		t.Fatal("file not removed", err)
	}
	missing := customFieldsRequest(h, h.Token, "GET", "/api/v1/attachments/"+id+"/download", nil)
	if missing.Code != 404 {
		t.Fatal(missing.Code, missing.Body.String())
	}
}

func TestAttachmentsConfiguredLimitPG(t *testing.T) {
	h := wikiHarness(t)
	dir := t.TempDir()
	mux := http.NewServeMux()
	h.Server.RegisterAttachmentRoutesWithStorage(mux, dir, 4)
	h.Handler = mux
	accepted := attachmentUpload(t, h, "boundary.txt", "work_item", h.ItemID, "text/plain", []byte("1234"))
	if accepted.Code != 201 {
		t.Fatal(accepted.Code, accepted.Body.String())
	}
	rejected := attachmentUpload(t, h, "oversize.txt", "work_item", h.ItemID, "text/plain", []byte("12345"))
	if rejected.Code != 400 {
		t.Fatal(rejected.Code, rejected.Body.String())
	}
	files, err := os.ReadDir(filepath.Join(dir, "work_item", h.ItemID))
	if err != nil || len(files) != 1 {
		t.Fatal("configured limit cleanup", files, err)
	}
	var count int
	if err := h.Pool.QueryRow(context.Background(), `SELECT count(*) FROM attachments WHERE entity_id=$1::uuid`, h.ItemID).Scan(&count); err != nil || count != 1 {
		t.Fatal(count, err)
	}
}

func TestGanttLifecyclePG(t *testing.T) {
	h := wikiHarness(t)
	base := "/api/v1/gantt"
	ctx := context.Background()
	create := func(item string) map[string]any {
		return wikiObject(t, h, "POST", base+"/tasks", map[string]any{"project_id": h.ProjectID, "title": "ignored", "linked_entity_type": "work_item", "linked_entity_id": item}, 201)
	}
	a := create(h.ItemID)
	if a["title"] != h.ItemTitle {
		t.Fatal("not derived from canonical item", a)
	}
	var second string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO work_items(id,title,type,status,priority,clarification_questions,project_id,reporter_id) VALUES(gen_random_uuid(),'第二个事项','task','needs_triage','medium','[]'::json,$1::uuid,$2::uuid) RETURNING id::text`, h.ProjectID, h.UserID).Scan(&second); err != nil {
		t.Fatal(err)
	}
	b := create(second)
	wikiObject(t, h, "GET", base+"/tasks/"+a["id"].(string), nil, 200)
	for _, method := range []string{"PUT", "DELETE"} {
		w := customFieldsRequest(h, h.Token, method, base+"/tasks/"+a["id"].(string), map[string]any{})
		if w.Code != 409 {
			t.Fatal(w.Code, w.Body.String())
		}
	}
	edge := map[string]any{"predecessor_id": a["id"], "successor_id": b["id"]}
	dep := wikiObject(t, h, "POST", base+"/dependencies", edge, 201)
	again := wikiObject(t, h, "POST", base+"/dependencies", edge, 201)
	if dep["id"] != again["id"] {
		t.Fatal("duplicate edge", dep, again)
	}
	reverse := customFieldsRequest(h, h.Token, "POST", base+"/dependencies", map[string]any{"predecessor_id": b["id"], "successor_id": a["id"]})
	if reverse.Code != 409 {
		t.Fatal(reverse.Code, reverse.Body.String())
	}
	timeline := wikiObject(t, h, "GET", base+"/projects/"+h.ProjectID+"/timeline", nil, 200)
	if len(timeline["tasks"].([]any)) != 2 || len(timeline["dependencies"].([]any)) != 1 {
		t.Fatal(timeline)
	}
	report := wikiObject(t, h, "GET", base+"/projects/"+h.ProjectID+"/migration-report", nil, 200)
	if report["tasks"].(map[string]any)["total"] != float64(0) {
		t.Fatal(report)
	}
	wikiObject(t, h, "DELETE", base+"/dependencies/"+dep["id"].(string), nil, 204)
	var audits int
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM audit_logs WHERE user_id=$1::uuid AND action IN('work_item.link_add','work_item.link_remove')`, h.UserID).Scan(&audits); err != nil || audits != 2 {
		t.Fatal(audits, err)
	}
}
