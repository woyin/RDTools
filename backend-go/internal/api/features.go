package api

import (
	"github.com/woyin/RDTools/backend-go/internal/config"
	"net/http"
)

// listFeatures exposes navigation switches without disabling backend routes.
func (s *Server) listFeatures(w http.ResponseWriter, r *http.Request) {
	if _, failure := s.currentUser(r); failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	response := make(map[string]bool, len(config.FeatureNames))
	for _, name := range config.FeatureNames {
		response[name] = s.cfg.Features[name]
	}
	writeJSON(w, http.StatusOK, response)
}
