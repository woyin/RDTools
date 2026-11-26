package api

import (
	"encoding/json"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"math"
	"net/http"
	"sort"
	"strconv"
	"strings"
	"time"
)

func (s *Server) registerExecutorCapacityRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/sprints/projects/{project_id}/capacities", s.executorCapacities)
	mux.HandleFunc("PUT /api/v1/sprints/projects/{project_id}/capacities", s.executorCapacities)
}
func capacityResponse(c store.ExecutorCapacity) map[string]any {
	raw, _ := json.Marshal(c)
	var result map[string]any
	_ = json.Unmarshal(raw, &result)
	result["created_at"] = c.CreatedAt.Format("2006-01-02T15:04:05.999999-07:00")
	result["updated_at"] = c.UpdatedAt.Format("2006-01-02T15:04:05.999999-07:00")
	return result
}
func (s *Server) executorCapacities(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	project, valid := projectCRUDUUID(r.PathValue("project_id"))
	if !valid {
		writeFieldErrors(w, uuidField(pathLoc("project_id"), r.PathValue("project_id")))
		return
	}
	action := authz.ActionView
	if r.Method == "PUT" {
		action = authz.ActionEdit
	}
	if !s.projectGuard(w, r, user, &project, authz.ResourceSprints, action) {
		return
	}
	if r.Method == "GET" {
		var sprint *string
		if values, present := r.URL.Query()["sprint_id"]; present {
			value, valid := projectCRUDUUID(values[0])
			if !valid {
				writeFieldErrors(w, uuidField(queryLoc("sprint_id"), values[0]))
				return
			}
			sprint = &value
		}
		records, err := s.store.ExecutorCapacities(r.Context(), project, sprint)
		if err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		result := make([]map[string]any, 0, len(records))
		for _, record := range records {
			result = append(result, capacityResponse(record))
		}
		writeJSON(w, 200, result)
		return
	}
	raw, ok := projectCRUDObject(w, r)
	if !ok {
		return
	}
	in := store.ExecutorCapacity{Dates: []string{}}
	errs := []fieldError{}
	errs = executorCapacityValidateIDs(raw, &in, errs)
	errs = executorCapacityValidateLimits(raw, &in, errs)
	errs = executorCapacityValidateAvailability(raw, &in, errs)
	errs = executorCapacityValidateCalendar(raw, &in, errs)
	if len(errs) > 0 {
		writeFieldErrors(w, errs...)
		return
	}
	result, err := s.store.UpsertExecutorCapacity(r.Context(), project, in)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, capacityResponse(result))
}

func executorCapacityValidateIDs(raw map[string]json.RawMessage, in *store.ExecutorCapacity, errs []fieldError) []fieldError {
	for _, field := range []string{"user_id", "sprint_id"} {
		value, present := raw[field]
		if !present {
			if field == "user_id" {
				errs = append(errs, missingField("body", field))
			}
			continue
		}
		if string(value) == "null" && field == "sprint_id" {
			continue
		}
		var text string
		if json.Unmarshal(value, &text) != nil {
			errs = append(errs, fieldError{Type: "uuid_type", Loc: bodyLoc(field), Msg: "UUID input should be a string, bytes or UUID object"})
			continue
		}
		id, valid := projectCRUDUUID(text)
		if !valid {
			errs = append(errs, uuidField(bodyLoc(field), text))
			continue
		}
		if field == "user_id" {
			in.UserID = id
		} else {
			in.SprintID = &id
		}
	}
	return errs
}

func executorCapacityValidateLimits(raw map[string]json.RawMessage, in *store.ExecutorCapacity, errs []fieldError) []fieldError {
	for _, field := range []string{"expected_revision", "max_review_slots", "max_concurrency", "token_budget", "timeout_seconds_budget"} {
		value, present := raw[field]
		if !present || string(value) == "null" {
			continue
		}
		number, valid := projectCRUDInt(value)
		if !valid {
			errs = append(errs, intField(bodyLoc(field), string(value)))
			continue
		}
		min := 0
		if field == "expected_revision" {
			min = 1
		}
		if number < min {
			errs = append(errs, greaterEqual(bodyLoc(field), number, min))
			continue
		}
		switch field {
		case "expected_revision":
			in.ExpectedRevision = &number
		case "max_review_slots":
			in.ReviewSlots = &number
		case "max_concurrency":
			in.Concurrency = &number
		case "token_budget":
			in.Tokens = &number
		case "timeout_seconds_budget":
			in.Timeout = &number
		}
	}
	return errs
}

func executorCapacityValidateAvailability(raw map[string]json.RawMessage, in *store.ExecutorCapacity, errs []fieldError) []fieldError {
	for _, field := range []string{"available_hours_per_day", "capacity_share"} {
		value, present := raw[field]
		if !present || string(value) == "null" {
			continue
		}
		var number float64
		err := json.Unmarshal(value, &number)
		if err != nil {
			var text string
			if json.Unmarshal(value, &text) == nil {
				number, err = strconv.ParseFloat(text, 64)
			} else {
				var boolean bool
				if json.Unmarshal(value, &boolean) == nil {
					err = nil
					if boolean {
						number = 1
					}
				}
			}
		}
		if err != nil {
			errs = append(errs, fieldError{Type: "float_parsing", Loc: bodyLoc(field), Msg: "Input should be a valid number, unable to parse string as a number"})
			continue
		}
		if math.IsNaN(number) || math.IsInf(number, 0) {
			errs = append(errs, fieldError{Type: "finite_number", Loc: bodyLoc(field), Msg: "Input should be a finite number"})
			continue
		}
		if number < 0 {
			errs = append(errs, greaterEqual(bodyLoc(field), number, 0))
			continue
		}
		if field == "capacity_share" && number > 1 {
			errs = append(errs, lessEqual(bodyLoc(field), number, 1))
			continue
		}
		if field == "capacity_share" {
			in.Share = &number
		} else {
			in.Hours = &number
		}
	}
	return errs
}

// executorCapacityValidateCalendar appends capacity kind and date errors and sorts normalized dates after checking duplicates.
func executorCapacityValidateCalendar(raw map[string]json.RawMessage, in *store.ExecutorCapacity, errs []fieldError) []fieldError {
	if value, present := raw["capacity_kind"]; present {
		var text string
		if json.Unmarshal(value, &text) != nil || text != "human" && text != "agent" {
			errs = append(errs, enumField(bodyLoc("capacity_kind"), text, []string{"human", "agent"}))
		}
	}
	if value, present := raw["unavailable_dates"]; present {
		var dates []json.RawMessage
		if json.Unmarshal(value, &dates) != nil || dates == nil {
			errs = append(errs, fieldError{Type: "list_type", Loc: bodyLoc("unavailable_dates"), Msg: "Input should be a valid list"})
		} else {
			seen := map[string]bool{}
			duplicate := false
			for index, rawDate := range dates {
				var text string
				if json.Unmarshal(rawDate, &text) != nil {
					errs = append(errs, dateField([]any{"body", "unavailable_dates", index}, string(rawDate)))
					continue
				}
				if strings.Contains(text, "T") {
					if parsed, err := time.Parse(time.RFC3339Nano, text); err == nil && parsed.Hour() == 0 && parsed.Minute() == 0 && parsed.Second() == 0 && parsed.Nanosecond() == 0 {
						text = parsed.Format(time.DateOnly)
					}
				}
				if _, err := time.Parse(time.DateOnly, text); err != nil {
					errs = append(errs, dateField([]any{"body", "unavailable_dates", index}, text))
					continue
				}
				if seen[text] {
					duplicate = true
				}
				seen[text] = true
				in.Dates = append(in.Dates, text)
			}
			if duplicate {
				errs = append(errs, fieldError{Type: "value_error", Loc: bodyLoc("unavailable_dates"), Msg: "Value error, unavailable_dates cannot contain duplicates"})
			}
			sort.Strings(in.Dates)
		}
	}
	return errs
}
