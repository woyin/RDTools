package migrate

import (
	"reflect"
	"testing"
)

func TestCoverage(t *testing.T) {
	g, e := History()
	if e != nil {
		t.Fatal(e)
	}
	want := []string{}
	missing := []string{}
	for _, id := range g.Order {
		if _, ok := steps[id]; !ok {
			missing = append(missing, id)
		}
	}
	if !reflect.DeepEqual(missing, want) {
		t.Fatal("update exact implementation coverage", missing)
	}
	if len(Supported()) != 98 {
		t.Fatal(len(Supported()))
	}
	p, e := g.Plan(nil, "head", "up")
	if e != nil || len(p) != 98 {
		t.Fatal(len(p), e)
	}
	t.Logf("implemented=%d, continuous_from_empty=%d, unsupported=%v", len(Supported()), len(p), missing)
}
