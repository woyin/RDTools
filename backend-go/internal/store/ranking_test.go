package store

import (
	"errors"
	"testing"
)

func pointer(value string) *string { return &value }

func TestRankMidpointMatchesTheReferenceWalk(t *testing.T) {
	cases := []struct {
		before, after *string
		want          string
	}{
		{nil, nil, "0"},
		{nil, pointer("1"), "0"},
		{pointer("0"), nil, "1"},
		{pointer("0"), pointer("1"), "0U"},
		{pointer("0"), pointer("2"), "1"},
		{pointer("a"), pointer("b"), "aU"},
	}
	for _, testCase := range cases {
		got, err := RankMidpoint(testCase.before, testCase.after)
		if err != nil {
			t.Fatalf("midpoint(%v, %v) failed: %v", testCase.before, testCase.after, err)
		}
		if got != testCase.want {
			t.Fatalf("midpoint(%v, %v) = %q, want %q", testCase.before, testCase.after, got, testCase.want)
		}
		if testCase.before != nil && got <= *testCase.before {
			t.Fatalf("midpoint must be greater than before: %q", got)
		}
		if testCase.after != nil && got >= *testCase.after {
			t.Fatalf("midpoint must be smaller than after: %q", got)
		}
	}
}

func TestRankMidpointRejectsDegeneratePairs(t *testing.T) {
	if _, err := RankMidpoint(pointer("1"), pointer("1")); err == nil {
		t.Fatal("equal bounds must fail")
	}
	if _, err := RankMidpoint(pointer("1"), pointer("0")); err == nil {
		t.Fatal("reversed bounds must fail")
	}
	if _, err := RankMidpoint(pointer("0"), pointer("00")); !errors.Is(err, ErrRankUnavailable) {
		t.Fatalf("no gap between 0 and 00, got %v", err)
	}
}

func TestHeadRankAndIncrement(t *testing.T) {
	if got, err := HeadRank(nil); err != nil || got != "0" {
		t.Fatalf("head insert into an empty project: %q %v", got, err)
	}
	if got, err := HeadRank(pointer("1")); err != nil || got != "0" {
		t.Fatalf("head insert before 1: %q %v", got, err)
	}
	if _, err := HeadRank(pointer("0")); !errors.Is(err, ErrRankUnavailable) {
		t.Fatalf("nothing sorts before 0, got %v", err)
	}
	if got, err := IncrementRank("0"); err != nil || got != "1" {
		t.Fatalf("tail insert after 0: %q %v", got, err)
	}
	if got, err := IncrementRank("zz"); err != nil || got != "zz0" {
		t.Fatalf("tail insert after zz: %q %v", got, err)
	}
}

func TestBackfillRankAtIsFixedWidth(t *testing.T) {
	cases := map[int]string{0: "000000", 61: "00000z", 62: "000010", 3843: "0000zz"}
	for index, want := range cases {
		got, err := BackfillRankAt(index)
		if err != nil {
			t.Fatalf("backfill %d failed: %v", index, err)
		}
		if got != want {
			t.Fatalf("backfill %d = %q, want %q", index, got, want)
		}
	}
	if _, err := BackfillRankAt(-1); err == nil {
		t.Fatal("negative index must fail")
	}
	if _, err := BackfillRankAt(62 * 62 * 62 * 62 * 62 * 62); err == nil {
		t.Fatal("index beyond the width must fail")
	}
}

func TestValidateRankRejectsForeignCharacters(t *testing.T) {
	if err := ValidateRank("0aZ9"); err != nil {
		t.Fatalf("base62 ranks are valid: %v", err)
	}
	for _, invalid := range []string{"~000", "-1", "a b"} {
		if err := ValidateRank(invalid); err == nil {
			t.Fatalf("%q must be rejected", invalid)
		}
	}
}
