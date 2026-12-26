package api

import (
	"encoding/json"
	"errors"
	"net/http"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterOrgBackfillRoutes registers the P06 organization ownership backfill
// surface. The single endpoint is a platform-administrator action and is a
// dry-run preview unless the body sets apply=true with the digest the preview
// returned; the store performs the apply, its conflict checks and its audit
// rows inside one transaction.
func (s *Server) RegisterOrgBackfillRoutes(mux *http.ServeMux) {
	mux.HandleFunc("POST /api/v1/enterprise/organizations/backfill", s.backfillOrganizationOwnership)
}

// backfillOrganizationOwnership previews or applies an explicit set of
// record-to-organization mappings. Ownership is never inferred: every item
// names the kind, the record id and the target organization.
func (s *Server) backfillOrganizationOwnership(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireAdmin(w, r)
	if !ok {
		return
	}
	var body struct {
		Apply             *bool                   `json:"apply"`
		Confirm           string                  `json:"confirm"`
		AcknowledgeStrict bool                    `json:"acknowledge_strict"`
		Items             []store.OrgBackfillItem `json:"items"`
	}
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	request := store.OrgBackfillRequest{
		Apply:             body.Apply != nil && *body.Apply,
		Confirm:           body.Confirm,
		AcknowledgeStrict: body.AcknowledgeStrict,
		Items:             body.Items,
	}
	actor := store.OrgBackfillActor{UserID: user.ID, IPAddress: auditClientIP(r)}
	if agent := auditUserAgent(r); agent != nil {
		actor.UserAgent = *agent
	}
	result, err := s.store.BackfillOrganizationOwnership(r.Context(), actor, request)
	if err != nil {
		var conflict store.OrgBackfillConflictError
		if errors.As(err, &conflict) {
			writeJSON(w, http.StatusConflict, conflict.Result)
			return
		}
		var rule store.RuleError
		if errors.As(err, &rule) {
			writeDetail(w, rule.Status, rule.Detail, nil)
			return
		}
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
		return
	}
	writeJSON(w, http.StatusOK, result)
}
