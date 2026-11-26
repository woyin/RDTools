package api

import (
	"net/http"
	"slices"
	"sort"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// CodingAgentInfo identifies the coding CLI advertised by the catalog and reports its transport and availability.
type CodingAgentInfo struct {
	Name      string `json:"name"`
	Transport string `json:"transport"`
	Enabled   bool   `json:"enabled"`
	Default   bool   `json:"default"`
}

// RegisterCodeAgentRoutes registers /api/v1/code-agent endpoints using the configured CLI catalog and executable availability.
func (s *Server) RegisterCodeAgentRoutes(mux *http.ServeMux) {
	catalog, defaultName := store.CodingCLIConfig()
	agents := []CodingAgentInfo{{Name: defaultName, Transport: "stdio", Default: true, Enabled: catalog[defaultName].Available()}}
	for name, cli := range catalog {
		if name != defaultName {
			agents = append(agents, CodingAgentInfo{Name: name, Transport: "stdio", Enabled: cli.Available()})
		}
	}
	sort.Slice(agents[1:], func(i, j int) bool { return agents[i+1].Name < agents[j+1].Name })
	s.RegisterCodeAgentRoutesWithCatalog(mux, agents)
}

// RegisterCodeAgentRoutesWithCatalog uses the catalog configured for the worker.
func (s *Server) RegisterCodeAgentRoutesWithCatalog(mux *http.ServeMux, catalog []CodingAgentInfo) {
	agents := append([]CodingAgentInfo{}, catalog...)
	const base = "/api/v1/code-agent"
	mux.HandleFunc("GET "+base+"/agents", func(w http.ResponseWriter, r *http.Request) {
		if _, ok := s.requireUser(w, r); ok {
			writeJSON(w, 200, agents)
		}
	})
	create := func(w http.ResponseWriter, r *http.Request) { s.createAgentRun(w, r, true, agents) }
	mux.HandleFunc("POST "+base+"/runs", create)
	mux.HandleFunc("POST /api/v1/projects/{project_id}/coding-agent-runs", create)
	s.registerAgentRunRoutes(mux, base, true)
}

func resolveCodingAgent(in *store.AgentRunInput, agents []CodingAgentInfo) error {
	index := slices.IndexFunc(agents, func(agent CodingAgentInfo) bool {
		if in.Agent == nil || *in.Agent == "" {
			return agent.Default
		}
		return agent.Name == *in.Agent
	})
	if index < 0 {
		return store.RuleError{Status: 400, Detail: "未知的 coding agent"}
	}
	if !agents[index].Enabled {
		return store.RuleError{Status: 503, Detail: "Coding agent 尚未启用"}
	}
	in.Agent = &agents[index].Name
	return nil
}
