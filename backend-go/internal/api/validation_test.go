package api

import (
	"encoding/json"
	"errors"
	"fmt"
	"net/http/httptest"
	"strings"
	"testing"
)

// decodeDetail renders one 422 response and returns its parsed detail list.
func decodeDetail(t *testing.T, errs ...fieldError) []map[string]any {
	t.Helper()
	recorder := httptest.NewRecorder()
	writeFieldErrors(recorder, errs...)
	if recorder.Code != 422 {
		t.Fatalf("expected 422, got %d", recorder.Code)
	}
	var body struct {
		Detail []map[string]any `json:"detail"`
	}
	if err := json.Unmarshal(recorder.Body.Bytes(), &body); err != nil {
		t.Fatalf("detail must be a list: %v (%s)", err, recorder.Body.String())
	}
	return body.Detail
}

func TestMissingFieldMatchesFastAPIShape(t *testing.T) {
	detail := decodeDetail(t, missingField("body", "role"))
	if len(detail) != 1 {
		t.Fatalf("expected one entry, got %d", len(detail))
	}
	if detail[0]["type"] != "missing" {
		t.Fatalf("wrong type: %v", detail[0]["type"])
	}
	loc := detail[0]["loc"].([]any)
	if len(loc) != 2 || loc[0] != "body" || loc[1] != "role" {
		t.Fatalf("wrong loc: %v", loc)
	}
	if detail[0]["msg"] != "Field required" {
		t.Fatalf("wrong msg: %v", detail[0]["msg"])
	}
}

func TestMalformedJSONReportsTheDecoderOffset(t *testing.T) {
	var target map[string]any
	err := json.Unmarshal([]byte("{\n"), &target)
	detail := decodeDetail(t, malformedJSON(err))
	if detail[0]["type"] != "json_invalid" {
		t.Fatalf("wrong type: %v", detail[0]["type"])
	}
	loc := detail[0]["loc"].([]any)
	if len(loc) != 2 || loc[0] != "body" {
		t.Fatalf("wrong loc: %v", loc)
	}
	offset, ok := loc[1].(float64)
	if !ok || offset != 2 {
		t.Fatalf("the second loc element must be the numeric offset, got %v", loc[1])
	}
}

func TestEnumFieldListsTheAllowedValues(t *testing.T) {
	detail := decodeDetail(t, enumField(bodyLoc("action"), "approve_all", []string{"view", "create"}))
	if detail[0]["type"] != "enum" {
		t.Fatalf("wrong type: %v", detail[0]["type"])
	}
	message, _ := detail[0]["msg"].(string)
	if !strings.Contains(message, "'view'") || !strings.Contains(message, "'create'") {
		t.Fatalf("enum message must list the allowed values: %q", message)
	}
}

func TestPathAndQueryLocationsAreSeparated(t *testing.T) {
	detail := decodeDetail(t, uuidField(pathLoc("work_item_id"), "not-a-uuid"))
	loc := detail[0]["loc"].([]any)
	if loc[0] != "path" || loc[1] != "work_item_id" {
		t.Fatalf("wrong path loc: %v", loc)
	}
	detail = decodeDetail(t, intField(queryLoc("limit"), "abc"))
	loc = detail[0]["loc"].([]any)
	if loc[0] != "query" || loc[1] != "limit" {
		t.Fatalf("wrong query loc: %v", loc)
	}
	if detail[0]["type"] != "int_parsing" {
		t.Fatalf("wrong type: %v", detail[0]["type"])
	}
}

func TestWrappedDecodeErrorsKeepTheirKind(t *testing.T) {
	// The create path wraps the decoder error; the 422 body must still see the
	// decoder kind so the offset survives.
	var target map[string]any
	base := json.Unmarshal([]byte("{"), &target)
	wrapped := fmt.Errorf("body must be an object: %w", base)
	if !errors.Is(wrapped, base) {
		t.Fatal("the decode error must stay reachable through the wrapper")
	}
	detail := decodeDetail(t, malformedJSON(wrapped))
	if detail[0]["type"] != "json_invalid" {
		t.Fatalf("wrong type: %v", detail[0]["type"])
	}
}

// Python's global validation handler omits input and ctx from every 422.
func TestValidationResponseOmitsSubmittedInput(t *testing.T) {
	detail := decodeDetail(t, intField(queryLoc("limit"), "private-value"))
	if _, present := detail[0]["input"]; present {
		t.Fatalf("submitted input must not be reflected: %#v", detail[0])
	}
	detail = decodeDetail(t, uuidField(queryLoc("project_id"), "bad"))
	if detail[0]["msg"] != "Input should be a valid UUID, invalid length: expected length 32 for simple format, found 3" {
		t.Fatalf("UUID error: %#v", detail[0])
	}
}
