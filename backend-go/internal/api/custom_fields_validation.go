package api

import (
	"bytes"
	"encoding/hex"
	"encoding/json"
	"math"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

var customFieldTypes = []string{"text", "number", "date", "select", "multi_select", "user", "url"}

func customFieldUUID(text string) (string, bool) {
	text = strings.TrimPrefix(text, "urn:uuid:")
	if strings.HasPrefix(text, "{") && strings.HasSuffix(text, "}") {
		text = text[1 : len(text)-1]
	}
	text = strings.ReplaceAll(text, "-", "")
	if len(text) != 32 {
		return "", false
	}
	data, err := hex.DecodeString(text)
	if err != nil {
		return "", false
	}
	text = hex.EncodeToString(data)
	return text[:8] + "-" + text[8:12] + "-" + text[12:16] + "-" + text[16:20] + "-" + text[20:], true
}
func customFieldObjectBody(w http.ResponseWriter, body []byte, loc []any) (map[string]json.RawMessage, bool) {
	body = bytes.TrimSpace(body)
	if len(body) == 0 || bytes.Equal(body, []byte("null")) {
		writeFieldErrors(w, fieldError{Type: "missing", Loc: loc, Msg: "Field required"})
		return nil, false
	}
	if !json.Valid(body) {
		var value any
		err := json.Unmarshal(body, &value)
		writeFieldErrors(w, malformedJSON(err))
		return nil, false
	}
	if body[0] != '{' {
		writeFieldErrors(w, fieldError{Type: "model_attributes_type", Loc: loc, Msg: "Input should be a valid dictionary or object to extract fields from"})
		return nil, false
	}
	var object map[string]json.RawMessage
	_ = json.Unmarshal(body, &object)
	return object, true
}
func customFieldDictionary(w http.ResponseWriter, raw json.RawMessage, loc []any, parseString bool) (map[string]any, bool) {
	if parseString {
		var text string
		if len(raw) > 0 && raw[0] == '"' && json.Unmarshal(raw, &text) == nil {
			raw = []byte(text)
		}
	}
	var result map[string]any
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.UseNumber()
	if !json.Valid(raw) || decoder.Decode(&result) != nil {
		writeFieldErrors(w, fieldError{Type: "dict_type", Loc: loc, Msg: "Input should be a valid dictionary"})
		return nil, false
	}
	return result, true
}
func customFieldBool(raw json.RawMessage) (bool, bool) {
	var value any
	if json.Unmarshal(raw, &value) != nil {
		return false, false
	}
	switch v := value.(type) {
	case bool:
		return v, true
	case float64:
		if v == 0 || v == 1 {
			return v == 1, true
		}
	case string:
		switch strings.ToLower(v) {
		case "0", "off", "f", "false", "n", "no":
			return false, true
		case "1", "on", "t", "true", "y", "yes":
			return true, true
		}
	}
	return false, false
}
func customFieldFloat(raw json.RawMessage) (float64, bool) {
	var value any
	if json.Unmarshal(raw, &value) != nil {
		return 0, false
	}
	switch v := value.(type) {
	case bool:
		if v {
			return 1, true
		}
		return 0, true
	case float64:
		return v, true
	case string:
		n, err := strconv.ParseFloat(strings.TrimSpace(v), 64)
		return n, err == nil
	}
	return 0, false
}
func customFieldInt(raw json.RawMessage) (int, bool) {
	var value int
	if json.Unmarshal(raw, &value) == nil {
		return value, true
	}
	var text string
	if json.Unmarshal(raw, &text) == nil {
		if n, err := strconv.ParseInt(strings.ReplaceAll(strings.TrimSpace(text), "_", ""), 10, 64); err == nil {
			return int(n), true
		}
	}
	n, ok := customFieldFloat(raw)
	if !ok || math.IsNaN(n) || math.IsInf(n, 0) || n != math.Trunc(n) || n >= float64(math.MaxInt64) || n < float64(math.MinInt64) {
		return 0, false
	}
	return int(n), true
}

// customFieldDate normalizes date inputs and rejects timestamps with a non-midnight time component.
func customFieldDate(raw json.RawMessage) (time.Time, *fieldError) {
	loc := []any{}
	var text string
	if json.Unmarshal(raw, &text) == nil {
		for _, layout := range []string{time.DateOnly, time.RFC3339Nano, "2006-01-02T15:04:05.999999999", "2006-01-02 15:04:05.999999999"} {
			if date, err := time.Parse(layout, text); err == nil {
				if date.Hour() != 0 || date.Minute() != 0 || date.Second() != 0 || date.Nanosecond() != 0 {
					return time.Time{}, &fieldError{Type: "date_from_datetime_inexact", Loc: loc, Msg: "Datetimes provided to dates should have zero time - e.g. be exact dates"}
				}
				return time.Date(date.Year(), date.Month(), date.Day(), 0, 0, 0, 0, time.UTC), nil
			}
		}
		problem := dateField(loc, text)
		return time.Time{}, &problem
	}
	var number json.Number
	if json.Unmarshal(raw, &number) == nil {
		n, err := number.Float64()
		if math.Abs(n) > 2e10 {
			n /= 1000
		}
		if err == nil && !math.IsInf(n, 0) && !math.IsNaN(n) && math.Mod(n, 86400) == 0 && n >= -62135596800 && n <= 253402214400 {
			return time.Unix(int64(n), 0).UTC(), nil
		}
		return time.Time{}, &fieldError{Type: "date_from_datetime_inexact", Loc: loc, Msg: "Datetimes provided to dates should have zero time - e.g. be exact dates"}
	}
	return time.Time{}, &fieldError{Type: "date_type", Loc: loc, Msg: "Input should be a valid date"}
}

// decodeCustomFieldDefinition applies creation defaults and validates definitions. Updates ignore project_id and field_key.
func decodeCustomFieldDefinition(w http.ResponseWriter, r *http.Request, create bool) (map[string]any, bool) {
	raw, ok := customFieldObjectBody(w, readBody(r), []any{"body"})
	if !ok {
		return nil, false
	}
	values := map[string]any{}
	if create {
		for _, name := range []string{"project_id", "name", "field_key"} {
			if _, ok := raw[name]; !ok {
				writeFieldErrors(w, missingField("body", name))
				return nil, false
			}
		}
		values["field_type"] = "text"
		values["required"] = false
		values["sort_order"] = 0
		values["options"] = nil
	}
	for _, name := range []string{"project_id", "name", "field_key", "field_type", "options", "required", "default_value", "description", "sort_order"} {
		value, ok := raw[name]
		if !ok || (!create && (name == "project_id" || name == "field_key")) {
			continue
		}
		if isNull(value) && (!create || name == "options" || name == "default_value" || name == "description") {
			values[name] = nil
			continue
		}
		switch name {
		case "options":
			object, ok := customFieldDictionary(w, value, bodyLoc(name), true)
			if !ok {
				return nil, false
			}
			values[name] = nil
			if object != nil && (!create || len(object) > 0) {
				encoded, _ := json.Marshal(object)
				values[name] = string(encoded)
			}
		case "required":
			v, ok := customFieldBool(value)
			if !ok {
				writeFieldErrors(w, fieldError{Type: "bool_parsing", Loc: bodyLoc(name), Msg: "Input should be a valid boolean, unable to interpret input"})
				return nil, false
			}
			values[name] = v
		case "sort_order":
			v, ok := customFieldInt(value)
			if !ok {
				writeFieldErrors(w, intField(bodyLoc(name), string(value)))
				return nil, false
			}
			values[name] = v
		default:
			text, ok := customFieldDefinitionText(w, name, value)
			if !ok {
				return nil, false
			}
			values[name] = text
		}
	}
	return values, true
}

// decodeCustomFieldValues validates work-item field values against their definitions before persistence.
func decodeCustomFieldValues(w http.ResponseWriter, r *http.Request) ([]store.CustomFieldValueInput, bool) {
	body := bytes.TrimSpace(readBody(r))
	if len(body) == 0 || bytes.Equal(body, []byte("null")) {
		writeFieldErrors(w, missingField("body"))
		return nil, false
	}
	if !json.Valid(body) {
		var v any
		err := json.Unmarshal(body, &v)
		writeFieldErrors(w, malformedJSON(err))
		return nil, false
	}
	var rows []json.RawMessage
	if json.Unmarshal(body, &rows) != nil {
		writeFieldErrors(w, fieldError{Type: "list_type", Loc: []any{"body"}, Msg: "Input should be a valid list"})
		return nil, false
	}
	result := make([]store.CustomFieldValueInput, 0, len(rows))
	for i, row := range rows {
		raw, ok := customFieldObjectBody(w, row, []any{"body", i})
		if !ok {
			return nil, false
		}
		var value store.CustomFieldValueInput
		if _, ok := raw["field_id"]; !ok {
			writeFieldErrors(w, fieldError{Type: "missing", Loc: []any{"body", i, "field_id"}, Msg: "Field required"})
			return nil, false
		}
		var field string
		if isNull(raw["field_id"]) || json.Unmarshal(raw["field_id"], &field) != nil {
			writeFieldErrors(w, fieldError{Type: "uuid_type", Loc: []any{"body", i, "field_id"}, Msg: "UUID input should be a string, bytes or UUID object"})
			return nil, false
		}
		value.FieldID, ok = customFieldUUID(field)
		if !ok {
			writeFieldErrors(w, uuidField([]any{"body", i, "field_id"}, field))
			return nil, false
		}
		for _, name := range []string{"value_text", "value_number", "value_date", "value_json"} {
			v, ok := raw[name]
			if !ok || isNull(v) {
				continue
			}
			loc := []any{"body", i, name}
			switch name {
			case "value_text":
				var text string
				if json.Unmarshal(v, &text) != nil {
					writeFieldErrors(w, fieldError{Type: "string_type", Loc: loc, Msg: "Input should be a valid string"})
					return nil, false
				}
				value.ValueText = &text
			case "value_number":
				n, ok := customFieldFloat(v)
				if !ok {
					writeFieldErrors(w, fieldError{Type: "float_parsing", Loc: loc, Msg: "Input should be a valid number, unable to parse string as a number"})
					return nil, false
				}
				value.ValueNumber = &n
			case "value_date":
				date, problem := customFieldDate(v)
				if problem != nil {
					problem.Loc = loc
					writeFieldErrors(w, *problem)
					return nil, false
				}
				value.ValueDate = &date
			case "value_json":
				value.ValueJSON, ok = customFieldDictionary(w, v, loc, false)
				if !ok {
					return nil, false
				}
			}
		}
		result = append(result, value)
	}
	return result, true
}

func customFieldDefinitionText(w http.ResponseWriter, name string, value json.RawMessage) (string, bool) {
	var text string
	if isNull(value) || json.Unmarshal(value, &text) != nil {
		writeFieldErrors(w, fieldError{Type: "string_type", Loc: bodyLoc(name), Msg: "Input should be a valid string"})
		return "", false
	}
	if name == "project_id" {
		var ok bool
		text, ok = customFieldUUID(text)
		if !ok {
			writeFieldErrors(w, uuidField(bodyLoc(name), string(value)))
			return "", false
		}
	}
	if name == "field_type" {
		valid := false
		for _, kind := range customFieldTypes {
			valid = valid || kind == text
		}
		if !valid {
			writeFieldErrors(w, enumField(bodyLoc(name), text, customFieldTypes))
			return "", false
		}
	}
	return text, true
}
