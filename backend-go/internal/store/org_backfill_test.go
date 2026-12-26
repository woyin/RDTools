package store

import (
	"errors"
	"strings"
	"testing"
)

// TestOrgBackfillNormalizeUnit pins the explicit-mapping rules: nothing may be
// defaulted or inferred, and a record may not carry two different targets.
func TestOrgBackfillNormalizeUnit(t *testing.T) {
	const (
		userID = "11111111-1111-4111-8111-111111111111"
		orgA   = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
		orgB   = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
	)
	cases := []struct {
		name  string
		items []OrgBackfillItem
	}{
		{"empty", nil},
		{"unknown kind", []OrgBackfillItem{{Kind: "team", ID: userID, OrganizationID: orgA}}},
		{"missing organization", []OrgBackfillItem{{Kind: "user", ID: userID}}},
		{"bad record id", []OrgBackfillItem{{Kind: "user", ID: "abc", OrganizationID: orgA}}},
		{"bad organization id", []OrgBackfillItem{{Kind: "user", ID: userID, OrganizationID: "abc"}}},
		{"bad expected organization", []OrgBackfillItem{{Kind: "user", ID: userID, OrganizationID: orgA, ExpectedOrganizationID: strPtr("abc")}}},
		{"two targets for one record", []OrgBackfillItem{
			{Kind: "user", ID: userID, OrganizationID: orgA},
			{Kind: "user", ID: userID, OrganizationID: orgB},
		}},
	}
	for _, tc := range cases {
		if _, err := normalizeOrgBackfillItems(tc.items); err == nil {
			t.Fatalf("%s: expected a validation error", tc.name)
		} else {
			var rule RuleError
			if !errors.As(err, &rule) || rule.Status != 422 {
				t.Fatalf("%s: error=%v", tc.name, err)
			}
		}
	}

	// An explicitly empty original value means "currently unassigned".
	normalized, err := normalizeOrgBackfillItems([]OrgBackfillItem{
		{Kind: " User ", ID: strings.ToUpper(userID), OrganizationID: strings.ToUpper(orgA), ExpectedOrganizationID: strPtr("  ")},
	})
	if err != nil {
		t.Fatal(err)
	}
	if normalized[0].Kind != "user" || normalized[0].ID != userID || normalized[0].OrganizationID != orgA || normalized[0].ExpectedOrganizationID != nil {
		t.Fatalf("normalized=%+v", normalized[0])
	}
}

// TestOrgBackfillDigestUnit pins the digest that an apply must echo: it is
// stable across item order and casing, and any edit invalidates it.
func TestOrgBackfillDigestUnit(t *testing.T) {
	const (
		userID = "11111111-1111-4111-8111-111111111111"
		orgA   = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
		orgB   = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
	)
	first, err := normalizeOrgBackfillItems([]OrgBackfillItem{
		{Kind: "user", ID: userID, OrganizationID: orgA},
		{Kind: "project", ID: userID, OrganizationID: orgB},
	})
	if err != nil {
		t.Fatal(err)
	}
	reordered, err := normalizeOrgBackfillItems([]OrgBackfillItem{
		{Kind: "project", ID: userID, OrganizationID: orgB},
		{Kind: "user", ID: strings.ToUpper(userID), OrganizationID: orgA},
	})
	if err != nil {
		t.Fatal(err)
	}
	base := orgBackfillDigest(first, false)
	if base != orgBackfillDigest(reordered, false) {
		t.Fatal("digest must not depend on item order or casing")
	}
	if base == orgBackfillDigest(first, true) {
		t.Fatal("digest must change when the strict acknowledgement changes")
	}
	changed, err := normalizeOrgBackfillItems([]OrgBackfillItem{
		{Kind: "user", ID: userID, OrganizationID: orgB},
		{Kind: "project", ID: userID, OrganizationID: orgB},
	})
	if err != nil {
		t.Fatal(err)
	}
	if base == orgBackfillDigest(changed, false) {
		t.Fatal("digest must change when a target organization changes")
	}
	expected, err := normalizeOrgBackfillItems([]OrgBackfillItem{
		{Kind: "user", ID: userID, OrganizationID: orgA, ExpectedOrganizationID: strPtr(orgB)},
		{Kind: "project", ID: userID, OrganizationID: orgB},
	})
	if err != nil {
		t.Fatal(err)
	}
	if base == orgBackfillDigest(expected, false) {
		t.Fatal("digest must change when the declared original value changes")
	}
}

func strPtr(value string) *string { return &value }
