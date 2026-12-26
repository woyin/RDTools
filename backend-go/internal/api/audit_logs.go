package api

import (
	"github.com/woyin/RDTools/backend-go/internal/store"
	"net/http"
	"time"
)

type auditLogResponse struct {
	ID         string  `json:"id"`
	UserID     *string `json:"user_id"`
	Action     string  `json:"action"`
	EntityType string  `json:"entity_type"`
	EntityID   *string `json:"entity_id"`
	Changes    *string `json:"changes"`
	IPAddress  *string `json:"ip_address"`
	UserAgent  *string `json:"user_agent"`
	ActorType  string  `json:"actor_type"`
	CreatedAt  string  `json:"created_at"`
}

func auditResponse(row store.AuditLog) auditLogResponse {
	return auditLogResponse{row.ID, row.UserID, row.Action, row.EntityType, row.EntityID, row.Changes, row.IPAddress, row.UserAgent, row.ActorType, pythonDateTime(row.CreatedAt)}
}
func (s *Server) auditAdmin(w http.ResponseWriter, r *http.Request) bool {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return false
	}
	if user.Role != "admin" {
		writeDetail(w, http.StatusForbidden, "仅管理员可查看审计日志", nil)
		return false
	}
	return true
}
func (s *Server) listAuditLogs(w http.ResponseWriter, r *http.Request) {
	if !s.auditAdmin(w, r) {
		return
	}
	values := r.URL.Query()
	limit, problem := readQueryInt(r, "limit", 100, 1, 500)
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	offset, problem := readQueryInt(r, "offset", 0, 0, int(^uint(0)>>1))
	if problem != nil {
		writeFieldErrors(w, *problem)
		return
	}
	q := store.AuditLogQuery{Action: values.Get("action"), EntityType: values.Get("entity_type"), EntityID: values.Get("entity_id"), UserID: values.Get("user_id"), Limit: limit, Offset: offset}
	if values.Has("user_id") && !uuidPattern.MatchString(q.UserID) {
		writeFieldErrors(w, uuidField(queryLoc("user_id"), q.UserID))
		return
	}
	for _, param := range []struct {
		name   string
		target **time.Time
	}{{"date_from", &q.DateFrom}, {"date_to", &q.DateTo}} {
		if !values.Has(param.name) {
			continue
		}
		raw := values.Get(param.name)
		var value time.Time
		var err error
		for _, layout := range []string{time.RFC3339Nano, "2006-01-02T15:04:05.999999999", "2006-01-02 15:04:05.999999999", "2006-01-02"} {
			value, err = time.Parse(layout, raw)
			if err == nil {
				break
			}
		}
		if err != nil {
			message := "Input should be a valid datetime or date"
			if len(raw) < 10 {
				message += ", input is too short"
			}
			writeFieldErrors(w, fieldError{Type: "datetime_from_date_parsing", Loc: queryLoc(param.name), Msg: message, Input: raw})
			return
		}
		*param.target = &value
	}
	rows, err := s.store.ListAuditLogs(r.Context(), q)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	response := make([]auditLogResponse, 0, len(rows))
	for _, row := range rows {
		response = append(response, auditResponse(row))
	}
	writeJSON(w, http.StatusOK, response)
}
func (s *Server) getAuditLog(w http.ResponseWriter, r *http.Request) {
	if !s.auditAdmin(w, r) {
		return
	}
	id := r.PathValue("audit_log_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("audit_log_id"), id))
		return
	}
	rows, err := s.store.ListAuditLogs(r.Context(), store.AuditLogQuery{ID: id, Limit: 1})
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if len(rows) == 0 {
		writeDetail(w, http.StatusNotFound, "审计日志不存在", nil)
		return
	}
	writeJSON(w, http.StatusOK, auditResponse(rows[0]))
}
