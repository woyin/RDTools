package api

import (
	"encoding/json"
	"errors"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"net/http"
	"strings"
)

var notificationEventTypes = []string{"work_item.created", "work_item.updated", "work_item.assigned", "work_item.status_changed", "comment.added", "mention.added", "issue.created", "issue.resolved", "release.published", "sprint.started", "sprint.ended", "test_run.completed", "approval.requested", "approval.approved", "approval.rejected"}

type preferenceResponse struct {
	ID        string  `json:"id"`
	UserID    string  `json:"user_id"`
	EventType string  `json:"event_type"`
	Channels  *string `json:"channels"`
	ProjectID *string `json:"project_id"`
	Enabled   bool    `json:"enabled"`
	CreatedAt string  `json:"created_at"`
	UpdatedAt string  `json:"updated_at"`
}

func preferenceJSON(p store.NotificationPreference) preferenceResponse {
	return preferenceResponse{p.ID, p.UserID, p.EventType, p.Channels, p.ProjectID, p.Enabled, pythonDateTime(p.CreatedAt), pythonDateTime(p.UpdatedAt)}
}

// RegisterNotificationPreferenceRoutes registers /api/v1/notification-preferences event discovery and per-user preference management.
func (s *Server) RegisterNotificationPreferenceRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/notification-preferences/events", s.notificationPreferenceEvents)
	mux.HandleFunc("GET /api/v1/notification-preferences/", s.listNotificationPreferences)
	mux.HandleFunc("POST /api/v1/notification-preferences/", s.createNotificationPreference)
	mux.HandleFunc("PUT /api/v1/notification-preferences/{preference_id}", s.updateNotificationPreference)
	mux.HandleFunc("DELETE /api/v1/notification-preferences/{preference_id}", s.deleteNotificationPreference)
}
func (s *Server) notificationPreferenceEvents(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.requireUser(w, r); !ok {
		return
	}
	writeJSON(w, 200, notificationEventTypes)
}
func (s *Server) listNotificationPreferences(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	rows, err := s.store.NotificationPreferences(r.Context(), user.ID)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	result := make([]preferenceResponse, 0, len(rows))
	for _, row := range rows {
		result = append(result, preferenceJSON(row))
	}
	writeJSON(w, 200, result)
}

// decodePreference validates preference values and distinguishes required creation fields from omitted update fields.
func decodePreference(w http.ResponseWriter, r *http.Request, p *store.NotificationPreference, create bool) (any, bool) {
	raw, err := decodeRawObject(readBody(r))
	if err != nil {
		writeFieldErrors(w, invalidValue([]any{"body"}, nil, err.Error()))
		return nil, false
	}
	if create {
		for _, name := range []string{"user_id", "event_type"} {
			if _, present := raw[name]; !present {
				writeFieldErrors(w, missingField("body", name))
				return nil, false
			}
		}
		id, err := stringValue(raw["user_id"])
		if err != nil || !uuidPattern.MatchString(id) {
			writeFieldErrors(w, uuidField(bodyLoc("user_id"), id))
			return nil, false
		}
		p.UserID = id
		value, err := stringValue(raw["event_type"])
		if err != nil {
			writeFieldErrors(w, fieldError{Type: "string_type", Loc: bodyLoc("event_type"), Msg: "Input should be a valid string"})
			return nil, false
		}
		p.EventType = value
		if value, present := raw["project_id"]; present {
			id, err := optionalUUID(value)
			if err != nil {
				writeFieldErrors(w, uuidField(bodyLoc("project_id"), string(value)))
				return nil, false
			}
			p.ProjectID = id
		}
	}
	if value, present := raw["channels"]; present {
		channels, err := optionalString(value)
		if err != nil {
			writeFieldErrors(w, fieldError{Type: "string_type", Loc: bodyLoc("channels"), Msg: "Input should be a valid string"})
			return nil, false
		}
		p.Channels = channels
	}
	var enabled any = p.Enabled
	if value, present := raw["enabled"]; present {
		if isNull(value) && !create {
			return nil, true
		}
		var parsed any
		if err := json.Unmarshal(value, &parsed); err != nil {
			writeFieldErrors(w, invalidValue(bodyLoc("enabled"), nil, ""))
			return nil, false
		}
		valid := true
		switch v := parsed.(type) {
		case bool:
			p.Enabled = v
		case float64:
			if v == 0 {
				p.Enabled = false
			} else if v == 1 {
				p.Enabled = true
			} else {
				valid = false
			}
		case string:
			switch strings.ToLower(v) {
			case "1", "true", "t", "yes", "y", "on":
				p.Enabled = true
			case "0", "false", "f", "no", "n", "off":
				p.Enabled = false
			default:
				valid = false
			}
		default:
			valid = false
		}
		if !valid {
			problem := fieldError{Type: "bool_parsing", Loc: bodyLoc("enabled"), Msg: "Input should be a valid boolean, unable to interpret input"}
			if parsed == nil {
				problem.Type = "bool_type"
				problem.Msg = "Input should be a valid boolean"
			}
			writeFieldErrors(w, problem)
			return nil, false
		}
		enabled = p.Enabled
	}
	return enabled, true
}
func (s *Server) createNotificationPreference(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return
	}
	p := store.NotificationPreference{Enabled: true}
	if _, ok := decodePreference(w, r, &p, true); !ok {
		return
	}
	if p.UserID != user.ID {
		writeDetail(w, 403, "不能为其他用户创建通知偏好", nil)
		return
	}
	row, err := s.store.CreateNotificationPreference(r.Context(), p)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 201, preferenceJSON(row))
}
func (s *Server) ownedPreference(w http.ResponseWriter, r *http.Request, action string) (store.NotificationPreference, bool) {
	user, ok := s.requireUser(w, r)
	if !ok {
		return store.NotificationPreference{}, false
	}
	id := r.PathValue("preference_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("preference_id"), id))
		return store.NotificationPreference{}, false
	}
	p, err := s.store.NotificationPreference(r.Context(), id)
	if errors.Is(err, pgx.ErrNoRows) {
		writeDetail(w, 404, "通知偏好不存在", nil)
		return p, false
	}
	if err != nil {
		s.writeWorkItemError(w, err)
		return p, false
	}
	if p.UserID != user.ID {
		writeDetail(w, 403, "无权"+action+"此通知偏好", nil)
		return p, false
	}
	return p, true
}
func (s *Server) updateNotificationPreference(w http.ResponseWriter, r *http.Request) {
	p, ok := s.ownedPreference(w, r, "修改")
	if !ok {
		return
	}
	original := p
	enabled, ok := decodePreference(w, r, &p, false)
	if !ok {
		return
	}
	channelsEqual := p.Channels == nil && original.Channels == nil || p.Channels != nil && original.Channels != nil && *p.Channels == *original.Channels
	if enabled != nil && p.Enabled == original.Enabled && channelsEqual {
		writeJSON(w, http.StatusOK, preferenceJSON(original))
		return
	}
	row, err := s.store.UpdateNotificationPreference(r.Context(), p, enabled)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, preferenceJSON(row))
}
func (s *Server) deleteNotificationPreference(w http.ResponseWriter, r *http.Request) {
	p, ok := s.ownedPreference(w, r, "删除")
	if !ok {
		return
	}
	if err := s.store.DeleteNotificationPreference(r.Context(), p.ID); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusNoContent)
}
