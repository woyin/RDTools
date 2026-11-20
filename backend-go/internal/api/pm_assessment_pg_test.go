package api

import (
	"context"
	"net/http"
	"strings"
	"testing"
)

func TestPMAssessmentPG(t *testing.T) {
	h := wikiHarness(t)
	mux := http.NewServeMux()
	h.Server.RegisterPMAssessmentRoutes(mux)
	h.Handler = mux
	ctx := context.Background()
	t.Cleanup(func() {
		for _, table := range []string{"dimension_scores", "assessment_records", "assessment_dimensions", "assessment_templates"} {
			if _, err := h.Pool.Exec(ctx, `DELETE FROM `+table); err != nil {
				t.Error(err)
			}
		}
	})
	base := "/api/v1/pm-assessment"
	wikiObject(t, h, "POST", base+"/templates", map[string]any{"name": "Team"}, 403)
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET role='admin' WHERE id=$1`, h.UserID); err != nil {
		t.Fatal(err)
	}
	tmpl := wikiObject(t, h, "POST", base+"/templates/default", nil, 201)
	tid := tmpl["id"].(string)
	if duplicate := wikiObject(t, h, "POST", base+"/templates/default", nil, 201); duplicate["id"] != tid {
		t.Fatal(duplicate)
	}
	templates := customFieldsRequest(h, h.Token, "GET", base+"/templates?active_only=true", nil)
	if templates.Code != 200 || !strings.Contains(templates.Body.String(), tid) {
		t.Fatal(templates.Body.String())
	}
	template := base + "/templates/" + tid
	wikiObject(t, h, "GET", template, nil, 200)
	wikiObject(t, h, "PUT", template, map[string]any{"period_type": "quarterly"}, 200)
	extra := wikiObject(t, h, "POST", template+"/dimensions", map[string]any{"name": "Extra"}, 201)
	extraPath := template + "/dimensions/" + extra["id"].(string)
	wikiObject(t, h, "PUT", extraPath, map[string]any{"weight": 2.5}, 200)
	wikiObject(t, h, "DELETE", extraPath, nil, 204)
	r := wikiObject(t, h, "POST", base+"/records", map[string]any{"template_id": tid, "project_id": h.ProjectID, "pm_user_id": h.UserID}, 201)
	record := base + "/records/" + r["id"].(string)
	dimensions := r["dimension_scores"].([]any)
	if len(dimensions) != 10 {
		t.Fatal(r)
	}
	did := dimensions[0].(map[string]any)["dimension_id"].(string)
	wikiObject(t, h, "PUT", record+"/dimensions/"+did+"/manual-score", map[string]any{"manual_score": 99}, 200)
	result := wikiObject(t, h, "POST", record+"/auto-score", nil, 200)
	score := result["dimension_scores"].([]any)[0].(map[string]any)
	if score["score"] != float64(99) || score["auto_score"] != float64(70) {
		t.Fatal(result)
	}
	wikiObject(t, h, "PUT", record, map[string]any{"comment": "reviewed"}, 200)
	wikiObject(t, h, "GET", record, nil, 200)
	list := customFieldsRequest(h, h.Token, "GET", base+"/records?status_=completed&project_id="+h.ProjectID, nil)
	if list.Code != 200 || !strings.Contains(list.Body.String(), "reviewed") {
		t.Fatal(list.Body.String())
	}
	if ranked := wikiObject(t, h, "GET", base+"/ranking", nil, 200); len(ranked["rankings"].([]any)) != 1 {
		t.Fatal(ranked)
	}
	if dashboard := wikiObject(t, h, "GET", base+"/dashboard?project_id="+h.ProjectID, nil, 200); len(dashboard["recent_records"].([]any)) != 1 {
		t.Fatal(dashboard)
	}
	wikiObject(t, h, "DELETE", record, nil, 204)
	wikiObject(t, h, "DELETE", template, nil, 204)
}
