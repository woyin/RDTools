package api

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"mime/multipart"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestImportExportPG(t *testing.T) {
	h := wikiHarness(t)
	mux := http.NewServeMux()
	h.Server.RegisterImportExportRoutes(mux)
	h.Handler = mux
	ctx := context.Background()
	base := "/api/v1/import-export/csv/"
	t.Cleanup(func() {
		for _, q := range []string{`DELETE FROM custom_field_values WHERE field_id IN (SELECT id FROM custom_fields WHERE project_id=$1)`, `DELETE FROM custom_fields WHERE project_id=$1`, `DELETE FROM work_items WHERE project_id=$1 AND id<>$2`} {
			args := []any{h.ProjectID}
			if strings.Contains(q, "$2") {
				args = append(args, h.ItemID)
			}
			if _, err := h.Pool.Exec(ctx, q, args...); err != nil {
				t.Error(err)
			}
		}
	})
	upload := func(action, data string) map[string]any {
		t.Helper()
		var body bytes.Buffer
		form := multipart.NewWriter(&body)
		file, err := form.CreateFormFile("file", "input.csv")
		if err != nil {
			t.Fatal(err)
		}
		if _, err := io.WriteString(file, data); err != nil {
			t.Fatal(err)
		}
		if action == "import" {
			if err := form.WriteField("request", `{"project_id":"`+h.ProjectID+`","column_mapping":{"Title":"title","Estimate":"original_estimate"}}`); err != nil {
				t.Fatal(err)
			}
		}
		if err := form.Close(); err != nil {
			t.Fatal(err)
		}
		req := httptest.NewRequest("POST", base+action, &body)
		req.Header.Set("Authorization", "Bearer "+h.Token)
		req.Header.Set("Content-Type", form.FormDataContentType())
		response := httptest.NewRecorder()
		mux.ServeHTTP(response, req)
		var result map[string]any
		if response.Code != 200 || json.Unmarshal(response.Body.Bytes(), &result) != nil {
			t.Fatalf("%s: %d %s", action, response.Code, response.Body.String())
		}
		return result
	}
	data := "Title,Estimate\nFirst,8\n,4\nSecond,invalid\n"
	if got := upload("preview", data); got["total_rows"] != float64(3) {
		t.Fatal(got)
	}
	if got := upload("import", data); got["created"] != float64(2) || got["skipped"] != float64(1) || len(got["errors"].([]any)) != 2 {
		t.Fatal(got)
	}
	var first, second int
	if err := h.Pool.QueryRow(ctx, `SELECT min(number),max(number) FROM work_items WHERE project_id=$1 AND title IN ('First','Second')`, h.ProjectID).Scan(&first, &second); err != nil || second != first+1 {
		t.Fatalf("numbers %d %d: %v", first, second, err)
	}
	var field string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO custom_fields(id,project_id,name,field_key,field_type,sort_order,required) VALUES(gen_random_uuid(),$1,'Customer','customer','text',1,false) RETURNING id`, h.ProjectID).Scan(&field); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO custom_field_values(id,work_item_id,field_id,value_text) SELECT gen_random_uuid(),id,$2,'ACME' FROM work_items WHERE project_id=$1 AND title='First'`, h.ProjectID, field); err != nil {
		t.Fatal(err)
	}
	for path, want := range map[string]string{"export": "ACME", "template": "custom:customer"} {
		response := customFieldsRequest(h, h.Token, "GET", base+path+"?project_id="+h.ProjectID, nil)
		if response.Code != 200 || !strings.Contains(response.Body.String(), want) {
			t.Fatalf("%s: %d %s", path, response.Code, response.Body.String())
		}
	}
}
