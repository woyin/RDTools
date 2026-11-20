package api

import (
	"encoding/json"
	"slices"
)

type workflowGraphNode struct {
	Status   string   `json:"status"`
	Entry    bool     `json:"is_entry"`
	Terminal bool     `json:"is_terminal"`
	Color    *string  `json:"color"`
	X        *int     `json:"position_x"`
	Y        *int     `json:"position_y"`
	Incoming []string `json:"incoming"`
	Outgoing []string `json:"outgoing"`
}

type workflowGraphEdge struct {
	From   string  `json:"from_status"`
	To     string  `json:"to_status"`
	Name   string  `json:"name"`
	Role   *string `json:"role_required"`
	Guard  *string `json:"guard_description"`
	Active bool    `json:"is_active"`
}

func buildWorkflowGraph(project, team *string, entity string, transitions []json.RawMessage) (map[string]any, error) {
	nodes := []*workflowGraphNode{}
	index := map[string]*workflowGraphNode{}
	edges := []workflowGraphEdge{}
	nodeFor := func(status string) *workflowGraphNode {
		node := index[status]
		if node == nil {
			node = &workflowGraphNode{Status: status, Incoming: []string{}, Outgoing: []string{}}
			index[status] = node
			nodes = append(nodes, node)
		}
		return node
	}
	for _, raw := range transitions {
		var t struct {
			workflowGraphEdge
			Color    *string `json:"node_color"`
			X        *int    `json:"node_position_x"`
			Y        *int    `json:"node_position_y"`
			Terminal bool    `json:"is_terminal"`
		}
		if err := json.Unmarshal(raw, &t); err != nil {
			return nil, err
		}
		from, to := nodeFor(t.From), nodeFor(t.To)
		if !slices.Contains(from.Outgoing, to.Status) {
			from.Outgoing = append(from.Outgoing, to.Status)
		}
		if !slices.Contains(to.Incoming, from.Status) {
			to.Incoming = append(to.Incoming, from.Status)
		}
		to.Terminal = to.Terminal || t.Terminal
		if from.Color == nil || *from.Color == "" {
			from.Color = t.Color
		}
		if from.X == nil && t.X != nil {
			from.X, from.Y = t.X, t.Y
		}
		edges = append(edges, t.workflowGraphEdge)
	}
	for _, node := range nodes {
		slices.Sort(node.Incoming)
		slices.Sort(node.Outgoing)
		node.Entry = len(node.Incoming) == 0
		node.Terminal = node.Terminal || len(node.Outgoing) == 0
	}
	return map[string]any{"project_id": project, "team_id": team, "entity_type": entity, "nodes": nodes, "edges": edges}, nil
}
