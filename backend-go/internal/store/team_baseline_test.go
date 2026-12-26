package store

import "testing"

func TestE14TeamBaselineClassification(t *testing.T) {
	cases := []struct {
		points *float64
		want   string
	}{
		{nil, "unestimated"},
		{e14FloatPtr(0), "unestimated"},
		{e14FloatPtr(1), "small"},
		{e14FloatPtr(2), "small"},
		{e14FloatPtr(3), "medium"},
		{e14FloatPtr(5), "medium"},
		{e14FloatPtr(8), "large"},
	}
	for _, tc := range cases {
		if got := teamBaselineComplexity(tc.points); got != tc.want {
			t.Fatalf("points %v: got %s want %s", tc.points, got, tc.want)
		}
	}
	if teamBaselineDelta(nil, e14FloatPtr(1)) != nil || teamBaselineDelta(e14FloatPtr(1), nil) != nil {
		t.Fatal("delta with missing side must be nil")
	}
	if got := teamBaselineDelta(e14FloatPtr(5), e14FloatPtr(2)); got == nil || *got != 3 {
		t.Fatalf("delta = %v, want 3", got)
	}
	if pct := teamBaselinePct(0, 0); pct != nil {
		t.Fatalf("zero denominator pct = %v, want nil", pct)
	}
}

func e14FloatPtr(v float64) *float64 { return &v }
