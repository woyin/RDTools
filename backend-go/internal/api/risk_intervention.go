package api

import (
	"encoding/json"
	"net/http"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// listInterventions handles GET
// /api/v1/ai-governance/projects/{project_id}/interventions.
func (s *Server) listInterventions(w http.ResponseWriter, r *http.Request) {
	user, projectID, ok := s.aiGovernanceProject(w, r, authz.ActionView)
	if !ok {
		return
	}
	items, err := s.store.ListRiskInterventions(r.Context(), principal(user), projectID)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, items)
}

type riskInterventionScanBody struct {
	DryRun          bool  `json:"dry_run"`
	AutoScanEnabled *bool `json:"auto_scan_enabled"`
	IntervalMinutes *int  `json:"interval_minutes"`
}

// scanInterventions handles POST
// /api/v1/ai-governance/projects/{project_id}/interventions/scan.
func (s *Server) scanInterventions(w http.ResponseWriter, r *http.Request) {
	user, projectID, ok := s.aiGovernanceProject(w, r, authz.ActionEdit)
	if !ok {
		return
	}
	var body riskInterventionScanBody
	if raw := strings.TrimSpace(string(readBody(r))); raw != "" {
		if err := json.Unmarshal([]byte(raw), &body); err != nil {
			writeFieldErrors(w, malformedJSON(err))
			return
		}
	}
	result, err := s.store.ScanRiskInterventions(r.Context(), principal(user), projectID, store.RiskInterventionScanOptions{
		DryRun:          body.DryRun,
		AutoScanEnabled: body.AutoScanEnabled,
		IntervalMinutes: body.IntervalMinutes,
	})
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, result)
}

type riskInterventionRetrospectiveBody struct {
	Title       string `json:"title"`
	Description string `json:"description"`
}

// createRetrospective handles POST
// /api/v1/ai-governance/projects/{project_id}/interventions/{risk_id}/retrospective.
func (s *Server) createRetrospective(w http.ResponseWriter, r *http.Request) {
	user, projectID, ok := s.aiGovernanceProject(w, r, authz.ActionEdit)
	if !ok {
		return
	}
	riskID := r.PathValue("risk_id")
	if !uuidPattern.MatchString(riskID) {
		writeFieldErrors(w, uuidField(pathLoc("risk_id"), riskID))
		return
	}
	var body riskInterventionRetrospectiveBody
	if raw := strings.TrimSpace(string(readBody(r))); raw != "" {
		if err := json.Unmarshal([]byte(raw), &body); err != nil {
			writeFieldErrors(w, malformedJSON(err))
			return
		}
	}
	result, err := s.store.CreateRiskInterventionRetrospective(r.Context(), principal(user), projectID, riskID, store.RiskInterventionRetrospectiveInput{
		Title:       body.Title,
		Description: body.Description,
	})
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	status := http.StatusOK
	if result.Created {
		status = http.StatusCreated
	}
	writeJSON(w, status, result)
}

// getInterventionConfig handles GET
// /api/v1/ai-governance/projects/{project_id}/interventions/config.
func (s *Server) getInterventionConfig(w http.ResponseWriter, r *http.Request) {
	_, projectID, ok := s.aiGovernanceProject(w, r, authz.ActionView)
	if !ok {
		return
	}
	cfg, err := s.store.GetRiskInterventionAutoScanConfig(r.Context(), projectID)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, cfg)
}

type riskInterventionConfigBody struct {
	Enabled         bool `json:"enabled"`
	IntervalMinutes *int `json:"interval_minutes"`
}

// setInterventionConfig handles PUT
// /api/v1/ai-governance/projects/{project_id}/interventions/config.
func (s *Server) setInterventionConfig(w http.ResponseWriter, r *http.Request) {
	user, projectID, ok := s.aiGovernanceProject(w, r, authz.ActionEdit)
	if !ok {
		return
	}
	var body riskInterventionConfigBody
	raw := strings.TrimSpace(string(readBody(r)))
	if raw == "" {
		writeFieldErrors(w, missingField("body"))
		return
	}
	if err := json.Unmarshal([]byte(raw), &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	interval := 0
	if body.IntervalMinutes != nil {
		interval = *body.IntervalMinutes
	} else {
		current, err := s.store.GetRiskInterventionAutoScanConfig(r.Context(), projectID)
		if err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		interval = current.IntervalMinutes
	}
	cfg, err := s.store.SetRiskInterventionAutoScanConfig(r.Context(), principal(user), projectID, body.Enabled, interval)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, cfg)
}
