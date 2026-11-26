package api

import (
	"encoding/json"
	"math"
	"net/http"
	"strconv"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterTimeLogRoutes registers time-log collection, summary, and mutation endpoints.
func (s *Server) RegisterTimeLogRoutes(mux *http.ServeMux) {
	mux.HandleFunc("POST /api/v1/time-logs/{$}", s.createTimeLog)
	mux.HandleFunc("GET /api/v1/time-logs/{$}", s.listTimeLogs)
	mux.HandleFunc("GET /api/v1/time-logs/summary", s.summarizeTimeLogs)
	mux.HandleFunc("PUT /api/v1/time-logs/{log_id}", s.updateTimeLog)
	mux.HandleFunc("DELETE /api/v1/time-logs/{log_id}", s.deleteTimeLog)
}

type timeLogResponse struct {
	ID           string  `json:"id"`
	WorkItemID   string  `json:"work_item_id"`
	UserID       string  `json:"user_id"`
	Hours        float64 `json:"hours"`
	LoggedDate   string  `json:"logged_date"`
	Description  *string `json:"description"`
	ActivityType string  `json:"activity_type"`
	CreatedAt    string  `json:"created_at"`
	UpdatedAt    string  `json:"updated_at"`
}

func timeLogJSON(log store.TimeLog) timeLogResponse {
	return timeLogResponse{log.ID, log.WorkItemID, log.UserID, log.Hours, log.LoggedDate.Format(time.DateOnly), log.Description, log.ActivityType, pythonDateTime(log.CreatedAt), pythonDateTime(log.UpdatedAt)}
}

var timeLogActivities = []string{"development", "testing", "review", "meeting", "other"}

// decodeTimeLogBody validates time-log fields and distinguishes required creation fields from optional updates.
func decodeTimeLogBody(w http.ResponseWriter, r *http.Request, create bool) (map[string]any, bool) {
	raw, err := decodeRawObject(readBody(r))
	if err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return nil, false
	}
	if raw == nil {
		writeFieldErrors(w, fieldError{Type: "model_attributes_type", Loc: []any{"body"}, Msg: "Input should be a valid dictionary or object to extract fields from"})
		return nil, false
	}
	values := map[string]any{}
	if create {
		for _, name := range []string{"work_item_id", "hours", "logged_date"} {
			if _, ok := raw[name]; !ok {
				writeFieldErrors(w, missingField("body", name))
				return nil, false
			}
		}
		values["activity_type"] = "development"
	}
	for _, name := range []string{"work_item_id", "hours", "logged_date", "description", "activity_type"} {
		value, ok := raw[name]
		if !ok || (!create && name == "work_item_id") {
			continue
		}
		if isNull(value) {
			if !create || name == "description" {
				values[name] = nil
				continue
			}
		}
		if name == "hours" {
			hours, ok := timeLogHours(w, name, value)
			if !ok {
				return nil, false
			}
			values[name] = hours
			continue
		}
		var text string
		if isNull(value) || json.Unmarshal(value, &text) != nil {
			writeFieldErrors(w, fieldError{Type: "string_type", Loc: bodyLoc(name), Msg: "Input should be a valid string", Input: json.RawMessage(value)})
			return nil, false
		}
		switch name {
		case "work_item_id":
			if !uuidPattern.MatchString(text) {
				writeFieldErrors(w, uuidField(bodyLoc(name), text))
				return nil, false
			}
		case "logged_date":
			if _, err := time.Parse(time.DateOnly, text); err != nil {
				writeFieldErrors(w, dateField(bodyLoc(name), text))
				return nil, false
			}
		case "activity_type":
			valid := false
			for _, a := range timeLogActivities {
				valid = valid || a == text
			}
			if !valid {
				writeFieldErrors(w, enumField(bodyLoc(name), text, timeLogActivities))
				return nil, false
			}
		}
		values[name] = text
	}
	return values, true
}

func (s *Server) createTimeLog(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	values, ok := decodeTimeLogBody(w, r, true)
	if !ok {
		return
	}
	date, _ := time.Parse(time.DateOnly, values["logged_date"].(string))
	in := store.TimeLog{WorkItemID: values["work_item_id"].(string), Hours: values["hours"].(float64), LoggedDate: date, ActivityType: values["activity_type"].(string)}
	if description, ok := values["description"].(string); ok {
		in.Description = &description
	}
	log, err := s.store.CreateTimeLog(r.Context(), principal(user), in)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, timeLogJSON(log))
}
func (s *Server) listTimeLogs(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	q := store.TimeLogQuery{}
	for _, f := range []struct {
		name   string
		target **string
	}{{"work_item_id", &q.WorkItemID}, {"project_id", &q.ProjectID}, {"user_id", &q.UserID}, {"date_from", &q.DateFrom}, {"date_to", &q.DateTo}} {
		if !r.URL.Query().Has(f.name) {
			continue
		}
		value := r.URL.Query().Get(f.name)
		if f.name == "date_from" || f.name == "date_to" {
			if _, err := time.Parse(time.DateOnly, value); err != nil {
				writeFieldErrors(w, dateField(queryLoc(f.name), value))
				return
			}
		} else if !uuidPattern.MatchString(value) {
			writeFieldErrors(w, uuidField(queryLoc(f.name), value))
			return
		}
		*f.target = &value
	}
	var problem *fieldError
	q.Limit, problem = readQueryInt(r, "limit", 100, 1, 500)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	q.Offset, problem = readQueryInt(r, "offset", 0, 0, int(^uint(0)>>1))
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	if q.DateFrom != nil && q.DateTo != nil && *q.DateFrom > *q.DateTo {
		writeDetail(w, 422, "开始日期不能晚于结束日期", nil)
		return
	}
	logs, err := s.store.ListTimeLogs(r.Context(), principal(user), q)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	result := make([]timeLogResponse, 0, len(logs))
	for _, log := range logs {
		result = append(result, timeLogJSON(log))
	}
	writeJSON(w, 200, result)
}
func (s *Server) summarizeTimeLogs(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	if !r.URL.Query().Has("work_item_id") {
		writeFieldErrors(w, missingField("query", "work_item_id"))
		return
	}
	id := r.URL.Query().Get("work_item_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(queryLoc("work_item_id"), id))
		return
	}
	summary, err := s.store.SummarizeTimeLogs(r.Context(), principal(user), id)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, summary)
}
func (s *Server) updateTimeLog(w http.ResponseWriter, r *http.Request) { s.mutateTimeLog(w, r, false) }
func (s *Server) deleteTimeLog(w http.ResponseWriter, r *http.Request) { s.mutateTimeLog(w, r, true) }
func (s *Server) mutateTimeLog(w http.ResponseWriter, r *http.Request, remove bool) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	id := r.PathValue("log_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("log_id"), id))
		return
	}
	var values map[string]any
	if !remove {
		var ok bool
		values, ok = decodeTimeLogBody(w, r, false)
		if !ok {
			return
		}
	}
	log, err := s.store.MutateTimeLog(r.Context(), principal(user), id, values, remove)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if remove {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusNoContent)
		return
	}
	writeJSON(w, 200, timeLogJSON(log))
}

func timeLogHours(w http.ResponseWriter, name string, value json.RawMessage) (float64, bool) {
	var hours float64
	err := json.Unmarshal(value, &hours)
	if err != nil {
		var text string
		if json.Unmarshal(value, &text) == nil {
			hours, err = strconv.ParseFloat(text, 64)
		}
	}
	if err != nil || isNull(value) {
		errorType := "float_parsing"
		if isNull(value) {
			errorType = "float_type"
		}
		writeFieldErrors(w, fieldError{Type: errorType, Loc: bodyLoc(name), Msg: "Input should be a valid number", Input: json.RawMessage(value)})
		return 0, false
	}
	if math.IsNaN(hours) || math.IsInf(hours, 0) {
		writeFieldErrors(w, fieldError{Type: "finite_number", Loc: bodyLoc(name), Msg: "Input should be a finite number", Input: json.RawMessage(value)})
		return 0, false
	}
	if hours <= 0 {
		writeFieldErrors(w, fieldError{Type: "greater_than", Loc: bodyLoc(name), Msg: "Input should be greater than 0", Input: hours})
		return 0, false
	}
	return hours, true
}
