package config

import "testing"

func TestFeatureSettings(t *testing.T) {
	for _, test := range []struct {
		raw     string
		want    bool
		invalid bool
	}{{"true", true, false}, {"Y", true, false}, {"off", false, false}, {"n", false, false}, {"", false, true}, {"enabled", false, true}} {
		t.Run(test.raw, func(t *testing.T) {
			t.Setenv("RDTOOLS_FEATURES__INSIGHTS", test.raw)
			flags, err := loadFeatures()
			if test.invalid {
				if err == nil {
					t.Fatal("invalid boolean must fail startup")
				}
				return
			}
			if err != nil {
				t.Fatal(err)
			}
			if len(flags) != 14 || flags["insights"] != test.want {
				t.Fatalf("flags: %#v", flags)
			}
		})
	}
}
