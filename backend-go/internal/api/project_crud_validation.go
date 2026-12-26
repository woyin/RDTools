package api

import (
	"bytes"
	"encoding/hex"
	"encoding/json"
	"math/big"
	"net/http"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"
)

var projectCRUDDecimalPattern = regexp.MustCompile(`^[+-]?(?:[0-9]+(?:[.][0-9]*)?|[.][0-9]+)(?:[eE][+-]?[0-9]+)?$`)
var projectCRUDStatuses = []string{"planning", "active", "archived", "completed"}
var projectCRUDMilestoneStatuses = []string{"open", "in_progress", "completed", "overdue"}

func projectCRUDUUID(text string) (string, bool) {
	text = strings.TrimPrefix(text, "urn:uuid:")
	text = strings.TrimPrefix(strings.TrimSuffix(text, "}"), "{")
	text = strings.ReplaceAll(text, "-", "")
	if len(text) != 32 {
		return "", false
	}
	raw, err := hex.DecodeString(text)
	if err != nil {
		return "", false
	}
	text = hex.EncodeToString(raw)
	return text[:8] + "-" + text[8:12] + "-" + text[12:16] + "-" + text[16:20] + "-" + text[20:], true
}
func projectCRUDObject(w http.ResponseWriter, r *http.Request) (map[string]json.RawMessage, bool) {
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
	var object map[string]json.RawMessage
	if json.Unmarshal(body, &object) != nil {
		writeFieldErrors(w, fieldError{Type: "model_attributes_type", Loc: []any{"body"}, Msg: "Input should be a valid dictionary or object to extract fields from"})
		return nil, false
	}
	return object, true
}
func projectCRUDBool(raw json.RawMessage) (bool, bool) {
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
		case "true", "t", "1", "yes", "y", "on":
			return true, true
		case "false", "f", "0", "no", "n", "off":
			return false, true
		}
	}
	return false, false
}
func projectCRUDInt(raw json.RawMessage) (int, bool) {
	if isNull(raw) {
		return 0, false
	}
	var n int
	if json.Unmarshal(raw, &n) == nil {
		return n, true
	}
	var text string
	if json.Unmarshal(raw, &text) == nil {
		v, err := strconv.Atoi(strings.TrimSpace(text))
		return v, err == nil
	}
	var f float64
	if json.Unmarshal(raw, &f) == nil && f == float64(int(f)) {
		return int(f), true
	}
	var b bool
	if json.Unmarshal(raw, &b) == nil {
		if b {
			return 1, true
		}
		return 0, true
	}
	return 0, false
}
func projectCRUDTimestamp(raw json.RawMessage) (time.Time, bool) {
	var text string
	if json.Unmarshal(raw, &text) == nil {
		for _, layout := range []string{time.RFC3339Nano, "2006-01-02T15:04:05.999999999", "2006-01-02 15:04:05.999999999", time.DateOnly} {
			if t, err := time.Parse(layout, text); err == nil {
				return t, true
			}
		}
		return time.Time{}, false
	}
	var n float64
	if json.Unmarshal(raw, &n) == nil {
		if n > 2e10 || n < -2e10 {
			n /= 1000
		}
		sec := int64(n)
		return time.Unix(sec, int64((n-float64(sec))*1e9)).UTC(), true
	}
	return time.Time{}, false
}

// decodeProjectCRUDBody validates project, milestone, or team membership fields with resource-specific defaults and null rules.
func decodeProjectCRUDBody(w http.ResponseWriter, r *http.Request, kind string, create bool) (map[string]any, bool) {
	raw, ok := projectCRUDObject(w, r)
	if !ok {
		return nil, false
	}
	out := map[string]any{}
	fields := []string{"name", "key", "description", "status", "portfolio_id", "working_days", "block_on_dependencies", "template_id"}
	enums := projectCRUDStatuses
	if kind == "milestone" {
		fields = []string{"name", "description", "status", "due_date", "completed_at"}
		enums = projectCRUDMilestoneStatuses
	}
	if kind == "team" {
		fields = []string{"team_id", "role"}
		enums = []string{"owner", "admin", "member", "viewer"}
		out["role"] = "member"
	}
	if create && !projectCRUDDefaults(w, raw, out, kind) {
		return nil, false
	}
	for _, name := range fields {
		value, exists := raw[name]
		if !exists || (create && name == "completed_at") {
			continue
		}
		nullable := !create || name == "key" || name == "description" || name == "portfolio_id" || name == "due_date" || name == "template_id"
		if nullable && isNull(value) {
			out[name] = nil
			continue
		}
		switch name {
		case "working_days":
			parsed, ok := projectCRUDWorkingDays(w, name, value)
			if !ok {
				return nil, false
			}
			out[name] = parsed
		case "block_on_dependencies":
			b, ok := projectCRUDBool(value)
			if !ok {
				writeFieldErrors(w, fieldError{Type: "bool_parsing", Loc: bodyLoc(name), Msg: "Input should be a valid boolean, unable to interpret input"})
				return nil, false
			}
			out[name] = b
		case "due_date", "completed_at":
			t, ok := projectCRUDTimestamp(value)
			if !ok {
				writeFieldErrors(w, fieldError{Type: "datetime_from_date_parsing", Loc: bodyLoc(name), Msg: "Input should be a valid datetime or date"})
				return nil, false
			}
			out[name] = t
		default:
			parsed, ok := projectCRUDText(w, name, value, enums)
			if !ok {
				return nil, false
			}
			out[name] = parsed
		}
	}
	return out, true
}

// decodeProjectCRUDAISettings validates AI feature flags and allows at most one monthly budget limit.
func decodeProjectCRUDAISettings(w http.ResponseWriter, r *http.Request) (map[string]any, bool) {
	raw, ok := projectCRUDObject(w, r)
	if !ok {
		return nil, false
	}
	enabled := map[string]bool{}
	if value, present := raw["enabled_features"]; present {
		var values map[string]json.RawMessage
		if isNull(value) || json.Unmarshal(value, &values) != nil {
			writeFieldErrors(w, fieldError{Type: "dict_type", Loc: bodyLoc("enabled_features"), Msg: "Input should be a valid dictionary"})
			return nil, false
		}
		for key, v := range values {
			b, ok := projectCRUDBool(v)
			if !ok {
				writeFieldErrors(w, fieldError{Type: "bool_parsing", Loc: []any{"body", "enabled_features", key}, Msg: "Input should be a valid boolean, unable to interpret input"})
				return nil, false
			}
			enabled[key] = b
		}
	}
	out := map[string]any{"enabled_features": enabled, "monthly_token_budget": nil, "monthly_budget_usd": nil}
	if value, present := raw["monthly_token_budget"]; present && !isNull(value) {
		n, ok := projectCRUDInt(value)
		if !ok {
			writeFieldErrors(w, intField(bodyLoc("monthly_token_budget"), string(value)))
			return nil, false
		}
		if n < 1 {
			writeFieldErrors(w, greaterEqual(bodyLoc("monthly_token_budget"), n, 1))
			return nil, false
		}
		if n > 2000000000 {
			writeFieldErrors(w, lessEqual(bodyLoc("monthly_token_budget"), n, 2000000000))
			return nil, false
		}
		out["monthly_token_budget"] = n
	}
	if value, present := raw["monthly_budget_usd"]; present && !isNull(value) {
		text, ok := projectCRUDBudgetUSD(w, value)
		if !ok {
			return nil, false
		}
		out["monthly_budget_usd"] = text
	}
	if out["monthly_token_budget"] != nil && out["monthly_budget_usd"] != nil {
		writeFieldErrors(w, invalidValue([]any{"body"}, nil, "每月预算只能选择 token 上限或金额上限"))
		return nil, false
	}
	return out, true
}

func projectCRUDWorkingDays(w http.ResponseWriter, name string, value json.RawMessage) ([]int, bool) {
	var rows []json.RawMessage
	if isNull(value) || json.Unmarshal(value, &rows) != nil {
		writeFieldErrors(w, fieldError{Type: "list_type", Loc: bodyLoc(name), Msg: "Input should be a valid list"})
		return nil, false
	}
	days := []int{}
	seen := map[int]bool{}
	message := ""
	if len(rows) == 0 || len(rows) > 7 {
		message = "working_days must contain one to seven weekdays"
	}
	for i, v := range rows {
		day, ok := projectCRUDInt(v)
		if !ok {
			problem := intField([]any{"body", name, i}, string(v))
			writeFieldErrors(w, problem)
			return nil, false
		}
		if message == "" && seen[day] {
			message = "working_days cannot contain duplicates"
		}
		seen[day] = true
		days = append(days, day)
	}
	if message == "" {
		for _, day := range days {
			if day < 0 || day > 6 {
				message = "working_days values must be between 0 and 6"
				break
			}
		}
	}
	if message != "" {
		writeFieldErrors(w, invalidValue(bodyLoc(name), nil, message))
		return nil, false
	}
	sort.Ints(days)
	return days, true
}

func projectCRUDText(w http.ResponseWriter, name string, value json.RawMessage, enums []string) (string, bool) {
	var text string
	if isNull(value) || json.Unmarshal(value, &text) != nil {
		writeFieldErrors(w, fieldError{Type: "string_type", Loc: bodyLoc(name), Msg: "Input should be a valid string"})
		return "", false
	}
	if name == "portfolio_id" || name == "team_id" || name == "template_id" {
		id, ok := projectCRUDUUID(text)
		if !ok {
			writeFieldErrors(w, uuidField(bodyLoc(name), text))
			return "", false
		}
		text = id
	}
	if name == "status" || name == "role" {
		valid := false
		for _, allowed := range enums {
			valid = valid || text == allowed
		}
		if !valid {
			writeFieldErrors(w, enumField(bodyLoc(name), text, enums))
			return "", false
		}
	}
	return text, true
}

// projectCRUDBudgetUSD validates a positive decimal budget and enforces the storage precision before formatting it.
func projectCRUDBudgetUSD(w http.ResponseWriter, value json.RawMessage) (string, bool) {
	text := string(value)
	if len(value) > 0 && value[0] == '"' {
		if json.Unmarshal(value, &text) != nil {
			return "", false
		}
	}
	text = strings.TrimSpace(text)
	if value[0] != '"' && strings.ContainsAny(text, ".eE") {
		if number, err := strconv.ParseFloat(text, 64); err == nil {
			text = strconv.FormatFloat(number, 'g', -1, 64)
			if !strings.ContainsAny(text, ".eE") {
				text += ".0"
			}
		}
	}
	decimalValid := projectCRUDDecimalPattern.MatchString(text)
	if at := strings.IndexAny(text, "eE"); at >= 0 {
		exponent, err := strconv.Atoi(text[at+1:])
		if err != nil || exponent > len(text)+12 || exponent < -len(text)-12 {
			decimalValid = false
		}
	}
	if !decimalValid {
		writeFieldErrors(w, invalidValue(bodyLoc("monthly_budget_usd"), nil, "monthly_budget_usd must be a positive decimal"))
		return "", false
	}
	number, ok := new(big.Rat).SetString(text)
	if !ok || number.Sign() <= 0 {
		writeFieldErrors(w, invalidValue(bodyLoc("monthly_budget_usd"), nil, "monthly_budget_usd must be a positive decimal"))
		return "", false
	}
	scaled := new(big.Rat).Mul(number, big.NewRat(1000000, 1))
	if !scaled.IsInt() || number.Cmp(big.NewRat(1000000, 1)) >= 0 {
		writeFieldErrors(w, invalidValue(bodyLoc("monthly_budget_usd"), nil, "monthly_budget_usd permits at most 12 digits and 6 decimal places"))
		return "", false
	}
	return projectCRUDFormatBudgetUSD(text), true
}

func projectCRUDFormatBudgetUSD(text string) string {
	// Match Decimal.__str__: retain coefficient precision but normalize
	// leading zeros and exponent spelling before persisting the setting.
	coefficient, exponent := strings.TrimPrefix(text, "+"), 0
	if at := strings.IndexAny(coefficient, "eE"); at >= 0 {
		exponent, _ = strconv.Atoi(coefficient[at+1:])
		coefficient = coefficient[:at]
	}
	if at := strings.IndexByte(coefficient, '.'); at >= 0 {
		exponent -= len(coefficient) - at - 1
		coefficient = coefficient[:at] + coefficient[at+1:]
	}
	digits := strings.TrimLeft(coefficient, "0")
	adjusted := len(digits) + exponent - 1
	if exponent <= 0 && adjusted >= -6 {
		point := len(digits) + exponent
		switch {
		case point <= 0:
			text = "0." + strings.Repeat("0", -point) + digits
		case point < len(digits):
			text = digits[:point] + "." + digits[point:]
		default:
			text = digits
		}
	} else {
		text = digits[:1]
		if len(digits) > 1 {
			text += "." + digits[1:]
		}
		text += "E"
		if adjusted >= 0 {
			text += "+"
		}
		text += strconv.Itoa(adjusted)
	}
	return text
}

func projectCRUDDefaults(w http.ResponseWriter, raw map[string]json.RawMessage, out map[string]any, kind string) bool {
	required := "name"
	if kind == "team" {
		required = "team_id"
	}
	if _, exists := raw[required]; !exists {
		writeFieldErrors(w, missingField("body", required))
		return false
	}
	if kind == "project" {
		out["status"] = "active"
		out["working_days"] = []int{0, 1, 2, 3, 4}
		out["block_on_dependencies"] = false
	}
	if kind == "milestone" {
		out["status"] = "open"
	}
	return true
}
