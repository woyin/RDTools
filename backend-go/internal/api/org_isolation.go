package api

import (
	"encoding/json"
	"errors"
	"net/http"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterOrganizationRoutes registers the enterprise organization surface:
// listing, creation, portfolio binding and the isolation-mode switch. Every
// route is a platform-administrator action and each mutation writes an audit
// row. The AI FinOps read path lives in its own route group (api/ai_finops.go).
func (s *Server) RegisterOrganizationRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/enterprise/organizations", s.listOrganizations)
	mux.HandleFunc("POST /api/v1/enterprise/organizations", s.createOrganization)
	mux.HandleFunc("POST /api/v1/enterprise/organizations/{org_id}/portfolios/{portfolio_id}", s.bindOrgPortfolio)
	mux.HandleFunc("PUT /api/v1/enterprise/organizations/{org_id}/isolation", s.setOrganizationIsolation)
}

// derefString unwraps an optional JSON string for an enum error message.
func derefString(value *string) string {
	if value == nil {
		return ""
	}
	return *value
}

func (s *Server) writeOrganizationError(w http.ResponseWriter, err error) {
	if errors.Is(err, store.ErrNotFound) {
		writeDetail(w, http.StatusNotFound, "组织不存在", nil)
		return
	}
	s.writeWorkItemError(w, err)
}

func (s *Server) listOrganizations(w http.ResponseWriter, r *http.Request) {
	if _, ok := s.requireAdmin(w, r); !ok {
		return
	}
	orgs, err := s.store.ListOrganizations(r.Context())
	if err != nil {
		s.writeOrganizationError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, orgs)
}

func (s *Server) createOrganization(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireAdmin(w, r)
	if !ok {
		return
	}
	var org store.Organization
	if err := json.Unmarshal(readBody(r), &org); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	created, err := s.store.CreateOrganization(r.Context(), org)
	if err != nil {
		s.writeOrganizationError(w, err)
		return
	}
	_ = s.store.RecordAudit(r.Context(), store.AuditEntry{
		UserID: &user.ID, Action: "organization.create", EntityType: "organization", EntityID: &created.ID,
		Changes: map[string]any{
			"slug": created.Slug, "name": created.Name,
			"isolation_mode": created.IsolationMode, "scim_enabled": created.SCIMEnabled,
		},
		IPAddress: stringPointer(auditClientIP(r)), UserAgent: auditUserAgent(r),
	})
	writeJSON(w, http.StatusCreated, created)
}

func (s *Server) bindOrgPortfolio(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireAdmin(w, r)
	if !ok {
		return
	}
	orgID := r.PathValue("org_id")
	portfolioID := r.PathValue("portfolio_id")
	if !uuidPattern.MatchString(orgID) || !uuidPattern.MatchString(portfolioID) {
		writeDetail(w, http.StatusUnprocessableEntity, "org_id 与 portfolio_id 必须为有效 UUID", nil)
		return
	}
	if err := s.store.BindPortfolioToOrganization(r.Context(), orgID, portfolioID); err != nil {
		s.writeOrganizationError(w, err)
		return
	}
	_ = s.store.RecordAudit(r.Context(), store.AuditEntry{
		UserID: &user.ID, Action: "organization.bind_portfolio", EntityType: "organization", EntityID: &orgID,
		Changes:   map[string]any{"organization_id": orgID, "portfolio_id": portfolioID},
		IPAddress: stringPointer(auditClientIP(r)), UserAgent: auditUserAgent(r),
	})
	writeJSON(w, http.StatusOK, map[string]any{"status": "bound", "organization_id": orgID, "portfolio_id": portfolioID})
}

// setOrganizationIsolation switches an organization between strict row-level
// isolation and the default portfolio_logical mode.
func (s *Server) setOrganizationIsolation(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireAdmin(w, r)
	if !ok {
		return
	}
	orgID := r.PathValue("org_id")
	if !uuidPattern.MatchString(orgID) {
		writeFieldErrors(w, uuidField(pathLoc("org_id"), orgID))
		return
	}
	var body struct {
		IsolationMode *string `json:"isolation_mode"`
	}
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	if body.IsolationMode == nil || !store.ValidIsolationMode(*body.IsolationMode) {
		writeFieldErrors(w, enumField(bodyLoc("isolation_mode"), derefString(body.IsolationMode), []string{store.IsolationStrict, store.IsolationPortfolioLogical}))
		return
	}
	before, err := s.store.GetOrganization(r.Context(), orgID)
	if err != nil {
		s.writeOrganizationError(w, err)
		return
	}
	updated, err := s.store.SetOrganizationIsolation(r.Context(), orgID, *body.IsolationMode)
	if err != nil {
		s.writeOrganizationError(w, err)
		return
	}
	_ = s.store.RecordAudit(r.Context(), store.AuditEntry{
		UserID: &user.ID, Action: "organization.isolation_update", EntityType: "organization", EntityID: &updated.ID,
		Changes:   map[string]any{"from": before.IsolationMode, "to": updated.IsolationMode},
		IPAddress: stringPointer(auditClientIP(r)), UserAgent: auditUserAgent(r),
	})
	writeJSON(w, http.StatusOK, updated)
}
