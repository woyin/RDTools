package migrate

import (
	"strings"
	"testing"
)

func TestBranchUpgradePlan(t *testing.T) {
	g, e := History()
	if e != nil {
		t.Fatal(e)
	}
	p, e := g.Plan([]string{"20260628_0010"}, "ef4a7b890123", "up")
	if e != nil || strings.Join(p, ",") != "ef4a7b890123" {
		t.Fatal(p, e)
	}
	p, e = g.Plan([]string{"20260628_0010", "ef4a7b890123"}, "20260704_0011", "up")
	if e != nil || strings.Join(p, ",") != "20260704_0011" {
		t.Fatal(p, e)
	}
}
