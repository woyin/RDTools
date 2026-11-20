package api

import (
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"strings"
	"time"
)

// fieldError mirrors one entry of FastAPI's 422 detail list. The Go service
// cannot reuse Pydantic, so this is the single formatter every handler uses
// instead of writing its own body.
type fieldError struct {
	Type  string `json:"type"`
	Loc   []any  `json:"loc"`
	Msg   string `json:"msg"`
	Input any    `json:"input,omitempty"`
}

func writeFieldErrors(w http.ResponseWriter, errs ...fieldError) {
	// main.py strips submitted input from validation responses.
	for i := range errs {
		errs[i].Input = nil
	}
	writeJSON(w, http.StatusUnprocessableEntity, errorBody{Detail: errs})
}

// missingField reports an absent required field.
func missingField(loc ...string) fieldError {
	return fieldError{Type: "missing", Loc: locAny(loc...), Msg: "Field required"}
}

// malformedJSON reports a body that could not be decoded at all. The second
// loc element is the character offset the decoder stopped at, matching the
// position Pydantic reports.
func malformedJSON(err error) fieldError {
	position := 0
	var syntax *json.SyntaxError
	if errors.As(err, &syntax) {
		position = int(syntax.Offset)
	}
	return fieldError{
		Type: "json_invalid",
		Loc:  []any{"body", position},
		Msg:  "JSON decode error",
	}
}

// uuidField reports a value that is not a UUID.
func uuidField(loc []any, input string) fieldError {
	if !strings.Contains(input, "-") && len(input) != 32 {
		return fieldError{Type: "uuid_parsing", Loc: loc, Msg: fmt.Sprintf("Input should be a valid UUID, invalid length: expected length 32 for simple format, found %d", len(input)), Input: input}
	}
	return fieldError{
		Type:  "uuid_parsing",
		Loc:   loc,
		Msg:   "Input should be a valid UUID, invalid character: expected an optional prefix of `urn:uuid:` followed by [0-9a-fA-F-]",
		Input: input,
	}
}

// intField reports a value that is not an integer.
func intField(loc []any, input string) fieldError {
	return fieldError{
		Type:  "int_parsing",
		Loc:   loc,
		Msg:   "Input should be a valid integer, unable to parse string as an integer",
		Input: input,
	}
}

// greaterEqual reports a number below its lower bound.
func greaterEqual(loc []any, input any, bound int) fieldError {
	return fieldError{
		Type:  "greater_than_equal",
		Loc:   loc,
		Msg:   fmt.Sprintf("Input should be greater than or equal to %d", bound),
		Input: input,
	}
}

// lessEqual reports a number above its upper bound.
func lessEqual(loc []any, input any, bound int) fieldError {
	return fieldError{
		Type:  "less_than_equal",
		Loc:   loc,
		Msg:   fmt.Sprintf("Input should be less than or equal to %d", bound),
		Input: input,
	}
}

// enumField reports a value outside a closed set, the way Pydantic does.
func enumField(loc []any, input string, allowed []string) fieldError {
	quoted := make([]string, 0, len(allowed))
	for _, value := range allowed {
		quoted = append(quoted, "'"+value+"'")
	}
	expected := strings.Join(quoted, "")
	if len(quoted) > 1 {
		expected = strings.Join(quoted[:len(quoted)-1], ", ") + " or " + quoted[len(quoted)-1]
	}
	return fieldError{
		Type:  "enum",
		Loc:   loc,
		Msg:   "Input should be " + expected,
		Input: input,
	}
}

// dateField reports a value that is not a YYYY-MM-DD date.
func dateField(loc []any, input string) fieldError {
	message := "Input should be a valid date or datetime, invalid date separator or digits"
	if _, err := time.Parse(time.DateOnly, input); err != nil {
		if strings.Contains(err.Error(), "day out of range") {
			message = "Input should be a valid date or datetime, day value is outside expected range"
		}
		if strings.Contains(err.Error(), "month out of range") {
			message = "Input should be a valid date or datetime, month value is outside expected range of 1-12"
		}
	}
	return fieldError{
		Type:  "date_from_datetime_parsing",
		Loc:   loc,
		Msg:   message,
		Input: input,
	}
}

// patternField reports a string that does not match a regex constraint.
func patternField(loc []any, input, pattern string) fieldError {
	return fieldError{
		Type:  "string_pattern_mismatch",
		Loc:   loc,
		Msg:   "String should match pattern '" + pattern + "'",
		Input: input,
	}
}

// literalField reports a value outside a Literal union.
func literalField(loc []any, input string, allowed []string) fieldError {
	quoted := make([]string, 0, len(allowed))
	for _, value := range allowed {
		quoted = append(quoted, "'"+value+"'")
	}
	message := "Input should be " + strings.Join(quoted, " or ")
	return fieldError{Type: "literal_error", Loc: loc, Msg: message, Input: input}
}

// invalidValue reports a value a route-level rule rejected. Pydantic reports
// custom validator failures with this type as well.
func invalidValue(loc []any, input any, message string) fieldError {
	if message == "" {
		message = "Value error, 输入无效"
	} else {
		message = "Value error, " + message
	}
	return fieldError{Type: "value_error", Loc: loc, Msg: message, Input: input}
}

// bodyLoc is shorthand for a field inside the request body.
func bodyLoc(field string) []any { return locAny("body", field) }

// pathLoc is shorthand for a path parameter.
func pathLoc(name string) []any { return locAny("path", name) }

// queryLoc is shorthand for a query parameter.
func queryLoc(name string) []any { return locAny("query", name) }

// locAny widens a field path for the JSON list Pydantic emits.
func locAny(parts ...string) []any {
	out := make([]any, len(parts))
	for index, part := range parts {
		out[index] = part
	}
	return out
}
