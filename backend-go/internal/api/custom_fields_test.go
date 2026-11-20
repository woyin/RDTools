package api

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

const customFieldTestUUID = "01234567-89ab-cdef-0123-456789abcdef"

func TestCustomFieldDefinitionValidation(t *testing.T) {
	base := `"project_id":"` + customFieldTestUUID + `","name":"字段","field_key":"key"`
	for _, tc := range []struct {
		body          string
		create, valid bool
	}{
		{`{` + base + `}`, true, true}, {`{` + base + `,"options":"{\"choices\":[\"甲\"]}","required":"yes","sort_order":"2"}`, true, true},
		{`{` + base + `,"options":{},"name":""}`, true, true}, {`{` + base + `,"options":"null"}`, true, true},
		{`{` + base + `,"field_type":"invalid"}`, true, false}, {`{` + base + `,"required":null}`, true, false},
		{`{` + base + `,"options":[]}`, true, false}, {`{` + base + `,"options":"bad json"}`, true, false},
		{`{` + base + `,"sort_order":1.5}`, true, false}, {`{` + base + `,"name":12}`, true, false},
		{`{}`, true, false}, {`[]`, true, false}, {`null`, true, false}, {`{`, true, false},
		{`{}`, false, true}, {`{"name":null,"options":null,"required":null}`, false, true},
		{`{"field_key":12,"project_id":"bad"}`, false, true},
	} {
		t.Run(tc.body, func(t *testing.T) {
			w := httptest.NewRecorder()
			_, ok := decodeCustomFieldDefinition(w, httptest.NewRequest("POST", "/", strings.NewReader(tc.body)), tc.create)
			if ok != tc.valid {
				t.Fatalf("valid=%v want %v: %s", ok, tc.valid, w.Body.String())
			}
			if !ok && (w.Code != 422 || strings.Contains(w.Body.String(), `"input"`)) {
				t.Fatal(w.Body.String())
			}
		})
	}
	w := httptest.NewRecorder()
	values, ok := decodeCustomFieldDefinition(w, httptest.NewRequest("POST", "/", strings.NewReader(`{`+base+`,"options":{}}`)), true)
	if !ok || values["field_type"] != "text" || values["required"] != false || values["sort_order"] != 0 || values["options"] != nil {
		t.Fatalf("defaults=%v", values)
	}
	w = httptest.NewRecorder()
	values, ok = decodeCustomFieldDefinition(w, httptest.NewRequest("PUT", "/", strings.NewReader(`{"options":{}}`)), false)
	if !ok || values["options"] != "{}" {
		t.Fatalf("update empty options=%v", values)
	}
}
func TestCustomFieldValueValidation(t *testing.T) {
	for _, tc := range []struct {
		body  string
		valid bool
	}{
		{`[]`, true}, {`[{"field_id":"` + customFieldTestUUID + `"}]`, true},
		{`[{"field_id":"` + customFieldTestUUID + `","value_text":"","value_number":"2.5","value_date":"2026-01-02T00:00:00Z","value_json":{}}]`, true},
		{`[{"field_id":"` + customFieldTestUUID + `","value_number":0,"value_text":null,"value_date":null,"value_json":null}]`, true},
		{`[{"field_id":"` + customFieldTestUUID + `","value_json":"{}"}]`, false},
		{`[{"field_id":"` + customFieldTestUUID + `","value_json":[]}]`, false},
		{`[{"field_id":"` + customFieldTestUUID + `","value_text":3}]`, false},
		{`[{"field_id":"` + customFieldTestUUID + `","value_number":{}}]`, false},
		{`[{"field_id":"` + customFieldTestUUID + `","value_date":"2026-02-30"}]`, false},
		{`[{"field_id":"` + customFieldTestUUID + `","value_date":"2026-01-02T00:01:00Z"}]`, false},
		{`[{"field_id":null}]`, false}, {`[{"field_id":"bad"}]`, false}, {`[{}]`, false}, {`[null]`, false}, {`{}`, false}, {`null`, false},
	} {
		t.Run(tc.body, func(t *testing.T) {
			w := httptest.NewRecorder()
			_, ok := decodeCustomFieldValues(w, httptest.NewRequest("POST", "/", strings.NewReader(tc.body)))
			if ok != tc.valid {
				t.Fatalf("valid=%v want %v: %s", ok, tc.valid, w.Body.String())
			}
			if !ok && (w.Code != 422 || strings.Contains(w.Body.String(), `"input"`)) {
				t.Fatal(w.Body.String())
			}
		})
	}
}
func TestCustomFieldStoredJSON(t *testing.T) {
	for _, tc := range []struct {
		text                  string
		options, valid, empty bool
	}{{`bad`, true, true, true}, {`bad`, false, true, true}, {`null`, true, true, true}, {`{"x":9007199254740993}`, true, true, false}, {`"{\"x\":1}"`, true, true, false}, {`"{\"x\":1}"`, false, false, false}, {`[]`, true, false, false}, {`"bad"`, true, false, false}} {
		t.Run(tc.text, func(t *testing.T) {
			object, err := customFieldStoredDictionary(&tc.text, tc.options)
			if (err == nil) != tc.valid {
				t.Fatalf("object=%v err=%v", object, err)
			}
			if tc.valid && (object == nil) != tc.empty {
				t.Fatalf("object=%v", object)
			}
			if tc.text == `{"x":9007199254740993}` {
				if object["x"].(json.Number).String() != "9007199254740993" {
					t.Fatal(object)
				}
			}
		})
	}
}
func TestCustomFieldUUIDAndDate(t *testing.T) {
	for _, text := range []string{customFieldTestUUID, "0123456789ABCDEF0123456789ABCDEF", "urn:uuid:" + customFieldTestUUID, "{" + customFieldTestUUID + "}"} {
		id, ok := customFieldUUID(text)
		if !ok || id != customFieldTestUUID {
			t.Fatalf("uuid %q=%s %v", text, id, ok)
		}
	}
	for _, raw := range []string{`"2026-01-02"`, `"2026-01-02T00:00:00+08:00"`, `1767312000`, `1767312000000`} {
		date, problem := customFieldDate([]byte(raw))
		if problem != nil || date.Format(time.DateOnly) != "2026-01-02" {
			t.Fatalf("date %s=%s %+v", raw, date, problem)
		}
	}
}
func TestCustomFieldAuthentication(t *testing.T) {
	s := &Server{}
	mux := http.NewServeMux()
	s.RegisterCustomFieldRoutes(mux)
	for _, tc := range []struct{ method, path string }{{"GET", "/api/v1/custom-fields/"}, {"POST", "/api/v1/custom-fields/"}, {"PUT", "/api/v1/custom-fields/bad"}, {"DELETE", "/api/v1/custom-fields/bad"}, {"GET", "/api/v1/custom-fields/work-items/bad/values"}, {"POST", "/api/v1/custom-fields/work-items/bad/values"}} {
		w := httptest.NewRecorder()
		mux.ServeHTTP(w, httptest.NewRequest(tc.method, tc.path, nil))
		if w.Code != 401 {
			t.Fatalf("%s %s=%d", tc.method, tc.path, w.Code)
		}
	}
}
