// Package api wires HTTP routes onto the store.
package api

import (
	"net/http"
	"strings"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/config"
	"github.com/woyin/RDTools/backend-go/internal/mcp"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// Server holds the configuration and data store used by the HTTP API.
type Server struct {
	metrics   prometheusMetrics
	cfg       config.Config
	store     *store.Store
	startedAt time.Time
}

// New constructs an API server using the supplied configuration and store.
func New(cfg config.Config, db *store.Store) *Server {
	return &Server{cfg: cfg, store: db, startedAt: time.Now()}
}

// Handler registers API routes and returns the HTTP handler with its middleware.
func (s *Server) Handler() http.Handler {
	mux := http.NewServeMux()
	s.RegisterOpenAPIRoutes(mux)
	mcp.New(s.store, mcp.Options{AI: s.cfg.AI, ArtifactRoot: s.cfg.DeliveryArtifactRoot, JWTSecret: s.cfg.JWTSecret, RequireAuth: true, AllowJWT: true, AllowAPIKey: true, Email: store.CommentEmailConfig{Enabled: strings.TrimSpace(s.cfg.Email.SMTPHost) != "" && strings.TrimSpace(s.cfg.Email.SMTPFrom) != "", AppBaseURL: s.cfg.Email.AppBaseURL}}).RegisterMCPRoutes(mux)
	mux.HandleFunc("GET /metrics", s.prometheusEndpoint)
	mux.HandleFunc("GET /healthz", s.healthz)
	mux.HandleFunc("GET /health", s.enhancedHealth)
	mux.HandleFunc("GET /health/liveness", s.liveness)
	mux.HandleFunc("GET /health/readiness", s.readiness)
	mux.HandleFunc("GET /health/version", s.version)
	mux.HandleFunc("POST /api/v1/auth/login", s.login)
	mux.HandleFunc("GET /api/v1/auth/me", s.me)
	mux.HandleFunc("PUT /api/v1/auth/password", s.changePassword)
	mux.HandleFunc("GET /api/v1/admin/users/", s.listAdminUsers)
	mux.HandleFunc("POST /api/v1/admin/users/", s.createAdminUser)
	mux.HandleFunc("PATCH /api/v1/admin/users/{userID}", s.updateAdminUser)
	mux.HandleFunc("POST /api/v1/admin/users/{userID}/reset-password", s.resetAdminUserPassword)
	mux.HandleFunc("GET /api/v1/teams/users", s.listProjectUsers)
	mux.HandleFunc("GET /api/v1/teams/users/available", s.listCandidateUsers)
	mux.HandleFunc("GET /api/v1/teams/projects/{projectID}/members", s.listProjectMembers)
	mux.HandleFunc("POST /api/v1/teams/projects/{projectID}/members", s.addProjectMember)
	mux.HandleFunc("PUT /api/v1/teams/projects/{projectID}/members/{userID}", s.updateProjectMember)
	mux.HandleFunc("DELETE /api/v1/teams/projects/{projectID}/members/{userID}", s.removeProjectMember)
	mux.HandleFunc("GET /api/v1/notifications/", s.listNotifications)
	mux.HandleFunc("GET /api/v1/notifications/unread-count", s.unreadNotificationCount)
	mux.HandleFunc("GET /api/v1/notifications/channels", s.listNotificationChannels)
	mux.HandleFunc("POST /api/v1/notifications/channels", s.createNotificationChannel)
	mux.HandleFunc("PUT /api/v1/notifications/channels/{channelID}", s.updateNotificationChannel)
	mux.HandleFunc("POST /api/v1/notifications/read-all", s.markAllNotificationsRead)
	mux.HandleFunc("POST /api/v1/notifications/{notificationID}/read", s.markNotificationRead)
	mux.HandleFunc("POST /api/v1/notifications/", s.sendNotification)
	mux.HandleFunc("GET /api/v1/work-items/", s.listWorkItems)
	mux.HandleFunc("POST /api/v1/work-items/", s.createWorkItem)
	mux.HandleFunc("GET /api/v1/work-items/{id}", s.getWorkItem)
	mux.HandleFunc("PUT /api/v1/work-items/{id}", s.updateWorkItem)
	mux.HandleFunc("PATCH /api/v1/work-items/{id}/status", s.updateWorkItemStatus)
	mux.HandleFunc("GET /api/v1/work-items/{id}/transitions", s.workItemTransitions)
	mux.HandleFunc("GET /api/v1/work-items/{id}/task-book", s.workItemTaskBook)
	mux.HandleFunc("GET /api/v1/work-items/{id}/acceptance-evidence", s.listAcceptanceEvidence)
	mux.HandleFunc("POST /api/v1/work-items/{id}/acceptance-evidence", s.createAcceptanceEvidence)
	mux.HandleFunc("DELETE /api/v1/work-items/{id}/acceptance-evidence/{evidence_id}", s.deleteAcceptanceEvidence)
	s.RegisterAIDraftRoutes(mux)
	s.RegisterScheduleRoutes(mux)
	s.RegisterAIStatusRoutes(mux)
	s.RegisterActivityRoutes(mux)
	s.RegisterNotificationPreferenceRoutes(mux)
	s.RegisterTimeLogRoutes(mux)
	s.RegisterPortfolioRoutes(mux)
	s.RegisterCommentRoutes(mux)
	s.RegisterEventRoutes(mux)
	s.RegisterTeamCRUDRoutes(mux)
	s.RegisterRetiredRoutes(mux)
	s.RegisterCustomFieldRoutes(mux)
	s.RegisterInteractionRoutes(mux)
	s.RegisterProjectCRUDRoutes(mux)
	s.RegisterMFARoutes(mux)
	s.RegisterOAuthRoutes(mux)
	s.RegisterVersionRoutes(mux)
	s.RegisterReleaseRoutes(mux)
	s.RegisterTestCaseRoutes(mux)
	s.RegisterTestRunRoutes(mux)
	s.RegisterWorkspaceRoutes(mux)
	s.RegisterInsightsRoutes(mux)
	s.RegisterAnalyticsRoutes(mux)
	s.RegisterDashboardRoutes(mux)
	s.RegisterWikiRoutes(mux)
	s.RegisterAttachmentRoutes(mux)
	s.RegisterGanttRoutes(mux)
	s.RegisterFiveWhysRoutes(mux)
	s.RegisterMetricsRoutes(mux)
	s.RegisterReportsRoutes(mux)
	s.RegisterSecurityLevelsRoutes(mux)
	s.RegisterProjectTemplatesRoutes(mux)
	s.RegisterValueMapsRoutes(mux)
	s.RegisterIMIntegrationRoutes(mux)
	s.RegisterOutboundWebhooksRoutes(mux)
	s.RegisterProcessesRoutes(mux)
	riskMux := http.NewServeMux()
	s.RegisterRisksRoutes(riskMux)
	capacityMux := http.NewServeMux()
	s.registerExecutorCapacityRoutes(capacityMux)
	s.RegisterWorkflowsRoutes(mux)
	s.RegisterAutomationsRoutes(mux)
	s.RegisterApprovalsRoutes(mux)
	s.RegisterIntegrationsRoutes(mux)
	s.RegisterGitPortRoutes(mux)
	s.RegisterDeliveryRoutes(mux)
	s.RegisterPMAssessmentRoutes(mux)
	s.RegisterWorkItemExtraRoutes(mux)
	s.RegisterAIRemainingRoutes(mux)
	s.RegisterAISDLCRoutes(mux)
	s.RegisterAISearchRoutes(mux)
	s.RegisterAIAgentsRoutes(mux)
	s.RegisterAIGovernanceRoutes(mux)
	s.RegisterWave2GovernanceRoutes(mux)
	s.RegisterGenericAutomationRoutes(mux)
	s.RegisterAIPlatformRoutes(mux)
	s.RegisterProcessTemplatesRoutes(mux)
	s.RegisterTeamNormsRoutes(mux)
	s.RegisterSCIMRoutes(mux)
	s.RegisterSCIMGroupMappingRoutes(mux)
	s.RegisterOrganizationRoutes(mux)
	s.RegisterOrgBackfillRoutes(mux)
	s.RegisterAIFinOpsRoutes(mux)
	s.RegisterAgentTraceRoutes(mux)
	s.RegisterSystemHealthRoutes(mux)
	s.RegisterCodeAgentRoutes(mux)
	s.RegisterTraceabilityRoutes(mux)
	s.RegisterImportExportRoutes(mux)
	mux.HandleFunc("GET /api/v1/notifications/email-status", s.emailStatus)
	mux.HandleFunc("POST /api/v1/admin/users/agents", s.createManagedAgent)
	mux.HandleFunc("POST /api/v1/admin/users/agents/{agent_id}/deactivate", s.deactivateManagedAgent)
	s.RegisterDefectAnalysisRoutes(mux)
	mux.HandleFunc("POST /api/v1/auth/register", s.registerUser)
	mux.HandleFunc("GET /api/v1/git-integration/work-items/{work_item_id}/links", s.listWorkItemGitLinks)
	mux.HandleFunc("GET /api/v1/audit-logs/", s.listAuditLogs)
	mux.HandleFunc("GET /api/v1/audit-logs/{audit_log_id}", s.getAuditLog)
	mux.HandleFunc("GET /api/v1/features/", s.listFeatures)
	mux.HandleFunc("GET /api/v1/components/projects/{projectID}", s.listComponents)
	mux.HandleFunc("POST /api/v1/components/projects/{projectID}", s.createComponent)
	mux.HandleFunc("GET /api/v1/components/work-items/{workItemID}", s.listWorkItemComponents)
	mux.HandleFunc("POST /api/v1/components/work-items/{workItemID}", s.addWorkItemComponent)
	mux.HandleFunc("DELETE /api/v1/components/work-items/{workItemID}/{componentID}", s.removeWorkItemComponent)
	mux.HandleFunc("GET /api/v1/search/", s.globalSearch)
	mux.HandleFunc("GET /api/v1/search/quick", s.quickSearch)
	mux.HandleFunc("GET /api/v1/search/rql/suggest", s.rqlSuggest)
	mux.HandleFunc("POST /api/v1/search/work-items", s.rqlSearchWorkItems)
	mux.HandleFunc("POST /api/v1/search/work-items/export", s.rqlSearchExport)
	mux.HandleFunc("POST /api/v1/filters/search", s.filterSearch)
	mux.HandleFunc("POST /api/v1/filters/", s.createSavedFilter)
	mux.HandleFunc("GET /api/v1/filters/", s.listSavedFilters)
	mux.HandleFunc("PUT /api/v1/filters/{filterID}", s.updateSavedFilter)
	mux.HandleFunc("DELETE /api/v1/filters/{filterID}", s.deleteSavedFilter)
	mux.HandleFunc("GET /api/v1/components/{componentID}", s.getComponent)
	mux.HandleFunc("PUT /api/v1/components/{componentID}", s.updateComponent)
	mux.HandleFunc("DELETE /api/v1/components/{componentID}", s.deleteComponent)
	mux.HandleFunc("POST /api/v1/work-items/{id}/rank", s.rankWorkItem)
	mux.HandleFunc("GET /api/v1/kanban/boards", s.listKanbanBoards)
	mux.HandleFunc("POST /api/v1/kanban/boards", s.createKanbanBoard)
	mux.HandleFunc("GET /api/v1/kanban/boards/{boardID}", s.getKanbanBoard)
	mux.HandleFunc("PUT /api/v1/kanban/boards/{boardID}", s.updateKanbanBoard)
	mux.HandleFunc("DELETE /api/v1/kanban/boards/{boardID}", s.deleteKanbanBoard)
	mux.HandleFunc("POST /api/v1/kanban/boards/{boardID}/columns", s.addKanbanColumn)
	mux.HandleFunc("PUT /api/v1/kanban/boards/{boardID}/columns/{columnID}", s.updateKanbanColumn)
	mux.HandleFunc("DELETE /api/v1/kanban/boards/{boardID}/columns/{columnID}", s.deleteKanbanColumn)
	mux.HandleFunc("POST /api/v1/kanban/boards/{boardID}/move", s.moveKanbanCard)
	mux.HandleFunc("GET /api/v1/kanban/boards/{boardID}/metrics", s.kanbanBoardMetrics)
	mux.HandleFunc("GET /api/v1/work-items/board", s.projectBoard)
	mux.HandleFunc("GET /api/v1/sprints/", s.listSprints)
	mux.HandleFunc("POST /api/v1/sprints/", s.createSprint)
	mux.HandleFunc("GET /api/v1/sprints/projects/{projectID}/velocity", s.projectVelocity)
	mux.HandleFunc("GET /api/v1/sprints/{sprintID}", s.getSprint)
	mux.HandleFunc("PUT /api/v1/sprints/{sprintID}", s.updateSprint)
	mux.HandleFunc("DELETE /api/v1/sprints/{sprintID}", s.deleteSprint)
	mux.HandleFunc("POST /api/v1/sprints/{sprintID}/start", s.startSprint)
	mux.HandleFunc("POST /api/v1/sprints/{sprintID}/complete", s.completeSprint)
	mux.HandleFunc("GET /api/v1/sprints/{sprintID}/items", s.listSprintItems)
	mux.HandleFunc("POST /api/v1/sprints/{sprintID}/items", s.addSprintItem)
	mux.HandleFunc("PUT /api/v1/sprints/{sprintID}/items/{itemID}", s.updateSprintItem)
	mux.HandleFunc("DELETE /api/v1/sprints/{sprintID}/items/{itemID}", s.removeSprintItem)
	mux.HandleFunc("GET /api/v1/sprints/{sprintID}/board", s.sprintBoard)
	mux.HandleFunc("GET /api/v1/sprints/{sprintID}/burndown", s.sprintBurndown)
	mux.HandleFunc("GET /api/v1/sprints/{sprintID}/burnup", s.sprintBurnup)
	mux.HandleFunc("GET /api/v1/sprints/{sprintID}/cumulative-flow", s.sprintCumulativeFlow)
	mux.HandleFunc("GET /api/v1/permissions/matrix", s.getPermissionMatrix)
	mux.HandleFunc("POST /api/v1/permissions/", s.upsertPermission)
	mux.HandleFunc("PUT /api/v1/permissions/{permissionID}", s.updatePermission)
	return s.metrics.wrap(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		// Match main.py: normalize a bare resource path without an auth-losing redirect.
		if strings.HasPrefix(r.URL.Path, "/api/v1/") {
			tail := strings.TrimPrefix(r.URL.Path, "/api/v1/")
			if tail != "" && !strings.Contains(tail, "/") {
				// Exact-match patterns (e.g. GET /api/v1/agent-runs) must win over
				// the bare-resource normalization; keep the trailing-slash rewrite
				// for subtree patterns that would otherwise redirect.
				if _, pattern := mux.Handler(r); pattern != r.Method+" "+r.URL.Path {
					r.URL.Path += "/"
					r.URL.RawPath = ""
				}
			}
		}
		// by-key overlaps literal per-item tails in Go ServeMux; route its fixed
		// prefix first, matching FastAPI's declared by-key precedence.
		if r.Method == http.MethodGet && strings.HasPrefix(r.URL.Path, "/api/v1/work-items/by-key/") {
			key := strings.TrimPrefix(r.URL.Path, "/api/v1/work-items/by-key/")
			if key == "" || strings.Contains(key, "/") {
				http.NotFound(w, r)
				return
			}
			r.SetPathValue("key", key)
			r.Pattern = "GET /api/v1/work-items/by-key/{key}"
			s.getWorkItemByKey(w, r)
			return
		}
		// Risk action paths overlap project milestone patterns in ServeMux.
		for _, group := range []*http.ServeMux{riskMux, capacityMux} {
			if _, pattern := group.Handler(r); pattern != "" {
				group.ServeHTTP(w, r)
				return
			}
		}
		mux.ServeHTTP(w, r)
	}))
}
