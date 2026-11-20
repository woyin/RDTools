// Package migrate implements PostgreSQL historical Alembic migrations without Python.
package migrate

import (
	"embed"
	"encoding/json"
	"fmt"
	"sort"
)

//go:embed graph.json
var graphFiles embed.FS

type Revision struct {
	ID      string   `json:"id"`
	Parents []string `json:"parents"`
}
type Graph struct {
	Revisions map[string]Revision
	Order     []string
}

func History() (*Graph, error) {
	b, e := graphFiles.ReadFile("graph.json")
	if e != nil {
		return nil, e
	}
	var rs []Revision
	if e = json.Unmarshal(b, &rs); e != nil {
		return nil, e
	}
	return NewGraph(rs)
}
func NewGraph(rs []Revision) (*Graph, error) {
	g := &Graph{Revisions: map[string]Revision{}}
	for _, r := range rs {
		if r.ID == "" {
			return nil, fmt.Errorf("empty revision")
		}
		if _, ok := g.Revisions[r.ID]; ok {
			return nil, fmt.Errorf("duplicate revision %s", r.ID)
		}
		g.Revisions[r.ID] = r
	}
	state := map[string]int{}
	var visit func(string) error
	visit = func(id string) error {
		r, ok := g.Revisions[id]
		if !ok {
			return fmt.Errorf("unknown revision %s", id)
		}
		if state[id] == 1 {
			return fmt.Errorf("cycle at %s", id)
		}
		if state[id] == 2 {
			return nil
		}
		state[id] = 1
		seen := map[string]bool{}
		for _, p := range r.Parents {
			if seen[p] {
				return fmt.Errorf("duplicate parent %s", p)
			}
			seen[p] = true
			if e := visit(p); e != nil {
				return e
			}
		}
		state[id] = 2
		g.Order = append(g.Order, id)
		return nil
	}
	ids := make([]string, 0, len(rs))
	for id := range g.Revisions {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	for _, id := range ids {
		if e := visit(id); e != nil {
			return nil, e
		}
	}
	return g, nil
}
func (g *Graph) closure(heads []string) (map[string]bool, error) {
	s := map[string]bool{}
	var add func(string) error
	add = func(id string) error {
		r, ok := g.Revisions[id]
		if !ok {
			return fmt.Errorf("unknown revision %s", id)
		}
		if s[id] {
			return nil
		}
		s[id] = true
		for _, p := range r.Parents {
			if e := add(p); e != nil {
				return e
			}
		}
		return nil
	}
	for _, h := range heads {
		if e := add(h); e != nil {
			return nil, e
		}
	}
	if len(g.heads(s)) != len(heads) {
		return nil, fmt.Errorf("version rows are not a unique frontier")
	}
	return s, nil
}
func (g *Graph) heads(s map[string]bool) []string {
	h := map[string]bool{}
	for id := range s {
		h[id] = true
	}
	for id := range s {
		for _, p := range g.Revisions[id].Parents {
			delete(h, p)
		}
	}
	out := []string{}
	for id := range h {
		out = append(out, id)
	}
	sort.Strings(out)
	return out
}
func (g *Graph) Heads() []string {
	s := map[string]bool{}
	for id := range g.Revisions {
		s[id] = true
	}
	return g.heads(s)
}

// Plan validates the complete route before any database mutation.
func (g *Graph) Plan(current []string, target, direction string) ([]string, error) {
	a, e := g.closure(current)
	if e != nil {
		return nil, e
	}
	var hs []string
	switch target {
	case "base":
	case "head":
		hs = g.Heads()
	default:
		hs = []string{target}
	}
	b, e := g.closure(hs)
	if e != nil {
		return nil, e
	}
	if direction != "up" && direction != "down" {
		return nil, fmt.Errorf("invalid direction %s", direction)
	}
	// Upgrading one branch preserves already-applied sibling branches.
	if direction == "up" {
		for id := range a {
			b[id] = true
		}
	}
	for id := range b {
		if direction == "down" && !a[id] {
			return nil, fmt.Errorf("target would add %s", id)
		}
	}
	out := []string{}
	for _, id := range g.Order {
		if (direction == "up" && b[id] && !a[id]) || (direction == "down" && a[id] && !b[id]) {
			out = append(out, id)
		}
	}
	if direction == "down" {
		for i, j := 0, len(out)-1; i < j; i, j = i+1, j-1 {
			out[i], out[j] = out[j], out[i]
		}
	}
	for _, id := range out {
		if _, ok := steps[id]; !ok {
			return nil, fmt.Errorf("unsupported historical revision %s (%s); no migrations executed", id, direction)
		}
	}
	return out, nil
}
