package api

import (
	"net/http"
	"strings"
)

func (s *Server) emailStatus(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.requireUser(w, r); !ok {
		return
	}
	configured := strings.TrimSpace(s.cfg.Email.SMTPHost) != "" && strings.TrimSpace(s.cfg.Email.SMTPFrom) != ""
	var host, from *string
	message := "邮件未配置"
	if configured {
		host = &s.cfg.Email.SMTPHost
		from = &s.cfg.Email.SMTPFrom
		message = "邮件通知已配置"
	}
	writeJSON(w, 200, map[string]any{"configured": configured, "smtp_host": host, "smtp_from": from, "message": message})
}
