package migrate

import (
	"strings"
	"testing"
)

func TestUnknownImplementationRefused(t *testing.T) {
	g, e := NewGraph([]Revision{{ID: "not_an_implemented_revision"}})
	if e != nil {
		t.Fatal(e)
	}
	if _, e = g.Plan(nil, "head", "up"); e == nil || !strings.Contains(e.Error(), "unsupported historical revision") {
		t.Fatal(e)
	}
}
