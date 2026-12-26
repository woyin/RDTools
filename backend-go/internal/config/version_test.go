package config

import "testing"

// The image injects RDTOOLS_APP__VERSION from the APP_VERSION build arg; the
// compiled default must stay a neutral development fallback, never a release
// number that drifts from the tag.
func TestAppVersionDefaultsToDevFallback(t *testing.T) {
	setBaseEnv(t)
	t.Setenv("RDTOOLS_APP__VERSION", "")
	cfg, err := Load()
	if err != nil {
		t.Fatal(err)
	}
	if cfg.AppVersion != "0.0.0-dev" {
		t.Fatalf("expected the neutral fallback, got %q", cfg.AppVersion)
	}
}

func TestAppVersionHonoursInjectedBuildArg(t *testing.T) {
	setBaseEnv(t)
	t.Setenv("RDTOOLS_APP__VERSION", "0.2.0")
	t.Setenv("RDTOOLS_BUILD_COMMIT", "7668bf91ba7eeee037cd9548153f9b783b656135")
	cfg, err := Load()
	if err != nil {
		t.Fatal(err)
	}
	if cfg.AppVersion != "0.2.0" {
		t.Fatalf("expected the injected app version, got %q", cfg.AppVersion)
	}
	if cfg.BuildCommit != "7668bf91ba7eeee037cd9548153f9b783b656135" {
		t.Fatalf("expected the build commit to be preserved, got %q", cfg.BuildCommit)
	}
}
