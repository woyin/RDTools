package api

import (
	"archive/zip"
	"bytes"
	"context"
	"io"
	"net/http"
	"strings"
	"testing"
)

func TestReportsPG(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	mux := http.NewServeMux()
	h.Server.RegisterReportsRoutes(mux)
	h.Handler = mux
	ctx := context.Background()
	if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET owner_id=$2::uuid,type='bug',status='in_progress',original_estimate=10,remaining_estimate=6,start_date='2026-11-01',due_date='2026-11-30',created_at='2026-11-01' WHERE id=$1::uuid`, h.ItemID, h.UserID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO time_logs(id,work_item_id,user_id,hours,logged_date,activity_type) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,2.5,'2026-11-15','development')`, h.ItemID, h.UserID); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(context.Background(), `DELETE FROM time_logs WHERE work_item_id=$1::uuid`, h.ItemID); err != nil {
			t.Error(err)
		}
	})
	base := "/api/v1/reports/projects/" + h.ProjectID + "/management"
	query := "?date_from=2026-11-01&date_to=2026-11-30&as_of=2026-11-18"
	w := projectCRUDRequest(h, h.Token, "GET", base+query, nil)
	projectCRUDExpect(t, w, 200)
	report := projectCRUDObjectResult(t, w)
	hours := report["work_hours"].(map[string]any)
	if hours["original_estimate_hours"] != float64(10) || hours["remaining_estimate_hours"] != float64(6) || hours["actual_hours"] != 2.5 {
		t.Fatal(report)
	}
	if report["defects"].(map[string]any)["total"] != float64(1) {
		t.Fatal(report)
	}
	csv := projectCRUDRequest(h, h.Token, "GET", base+".csv"+query, nil)
	projectCRUDExpect(t, csv, 200)
	if !strings.HasPrefix(csv.Body.String(), "\ufeff") || !strings.Contains(csv.Body.String(), "2.5") {
		t.Fatal(csv.Body.String())
	}
	for _, kind := range []string{"work_item_summary", "work_item_by_type", "work_item_by_priority", "work_item_completion", "sprint_progress"} {
		body := map[string]any{"project_id": h.ProjectID, "report_type": kind, "title": "中文<&报告"}
		excel := projectCRUDRequest(h, h.Token, "POST", "/api/v1/reports/export/excel", body)
		projectCRUDExpect(t, excel, 200)
		reader, err := zip.NewReader(bytes.NewReader(excel.Body.Bytes()), int64(excel.Body.Len()))
		if err != nil {
			t.Fatal(err)
		}
		found := false
		for _, file := range reader.File {
			if file.Name == "xl/worksheets/sheet1.xml" {
				r, err := file.Open()
				if err != nil {
					t.Fatal(err)
				}
				raw, err := io.ReadAll(r)
				r.Close()
				if err != nil {
					t.Fatal(err)
				}
				if strings.Contains(string(raw), kind) && strings.Contains(string(raw), "中文&lt;&amp;报告") {
					found = true
				}
			}
		}
		if !found {
			t.Fatal("xlsx lost report data")
		}
		html := projectCRUDRequest(h, h.Token, "POST", "/api/v1/reports/export/pdf", body)
		projectCRUDExpect(t, html, 200)
		if !strings.Contains(html.Body.String(), "中文&lt;&amp;报告") {
			t.Fatal(html.Body.String())
		}
	}
	projectCRUDExpect(t, projectCRUDRequest(h, h.Token, "GET", base+"?date_from=2026-12-01&date_to=2026-11-01", nil), 422)
}
