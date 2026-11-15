// Package api wires HTTP routes onto the store.
package api

import (
	"net/http"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/config"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

type Server struct {
	cfg       config.Config
	store     *store.Store
	startedAt time.Time
}

func New(cfg config.Config, db *store.Store) *Server {
	return &Server{cfg: cfg, store: db, startedAt: time.Now()}
}

func (s *Server) Handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /healthz", s.healthz)
	mux.HandleFunc("GET /health/readiness", s.readiness)
	mux.HandleFunc("GET /health/version", s.version)
	mux.HandleFunc("POST /api/v1/auth/login", s.login)
	mux.HandleFunc("GET /api/v1/auth/me", s.me)
	mux.HandleFunc("GET /api/v1/work-items/", s.listWorkItems)
	mux.HandleFunc("POST /api/v1/work-items/", s.createWorkItem)
	mux.HandleFunc("GET /api/v1/work-items/{id}", s.getWorkItem)
	mux.HandleFunc("PUT /api/v1/work-items/{id}", s.updateWorkItem)
	mux.HandleFunc("PATCH /api/v1/work-items/{id}/status", s.updateWorkItemStatus)
	mux.HandleFunc("GET /api/v1/work-items/{id}/transitions", s.workItemTransitions)
	return mux
}
