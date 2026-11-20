package config

import "testing"

func TestLegacyDatabaseAndBuildCommit(t *testing.T) {
	setBaseEnv(t)
	t.Setenv("RDTOOLS_DATABASE__URL", "postgresql+asyncpg://user:pass@postgres:5432/rdtools?sslmode=disable")
	t.Setenv("RDTOOLS_BUILD_COMMIT", "migration-verify")
	t.Setenv("RDTOOLS_LISTEN_ADDR", ":8000")
	cfg, err := Load()
	if err != nil {
		t.Fatal(err)
	}
	if cfg.DatabaseURL != "postgres://user:pass@postgres:5432/rdtools?sslmode=disable" || cfg.BuildCommit != "migration-verify" || cfg.ListenAddr != ":8000" {
		t.Fatalf("legacy settings not preserved: database=%q commit=%q listen=%q", cfg.DatabaseURL, cfg.BuildCommit, cfg.ListenAddr)
	}
}
