package store

import (
	"testing"
	"time"
)

func TestProjectCRUDKeys(t *testing.T) {
	for name, want := range map[string]string{"Supply Chain Management": "SCM", "RDTools": "R", "supply-chain_management/release": "SCMR", "Alpha Beta Gamma Delta Epsilon": "ABGD", "": "PRJ", "___": "PRJ", "研发 工具": "研工", "ßeta tools": "SST"} {
		if got := ProjectCRUDKeyBase(name); got != want {
			t.Fatalf("key(%q)=%q want %q", name, got, want)
		}
	}
}
func TestProjectCRUDTransitions(t *testing.T) {
	rejected := map[string]bool{"planning/completed": true, "archived/completed": true, "completed/archived": true}
	for _, from := range []string{"planning", "active", "archived", "completed"} {
		for _, to := range []string{"planning", "active", "archived", "completed"} {
			if got := ProjectCRUDTransitionAllowed(from, to); got == rejected[from+"/"+to] {
				t.Fatalf("transition %s -> %s=%v", from, to, got)
			}
		}
	}
	if ProjectCRUDTransitionAllowed("unknown", "active") {
		t.Fatal("unknown status allowed")
	}
}
func TestProjectCRUDWorkingCalendar(t *testing.T) {
	start := time.Date(2026, 9, 28, 0, 0, 0, 0, time.UTC)
	end := start.AddDate(0, 0, 6)
	days := map[int]bool{0: true, 1: true, 2: true, 3: true, 4: true}
	unavailable := map[string]bool{"2026-09-29": true}
	dates := ProjectCRUDWorkingDates(start, end, days, unavailable)
	if len(dates) != 4 || dates[0] != start || dates[1].Day() != 30 {
		t.Fatal(dates)
	}
	i := projectCRUDItem{Start: &start, Due: &end}
	if got := projectCRUDSchedule(i, end.AddDate(0, 0, 1), days, unavailable); got == nil || len(got) != 0 {
		t.Fatal("overdue schedule must be known empty")
	}
	if got := projectCRUDSchedule(projectCRUDItem{}, start, days, unavailable); got != nil {
		t.Fatal("missing schedule must remain unknown")
	}
	if n := projectCRUDInWindow(dates, start, start.AddDate(0, 0, 1)); n != 1 {
		t.Fatalf("window count=%d", n)
	}
}
