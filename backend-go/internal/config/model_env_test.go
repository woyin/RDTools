package config

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// TestLoadAIPricingExplicitMapping proves RDTOOLS_AI__PRICING adds explicit
// prices without inventing rates: only listed models are priced, and the
// mapping is carried into AISettings.
func TestLoadAIPricingExplicitMapping(t *testing.T) {
	setBaseEnv(t)
	t.Setenv("RDTOOLS_AI__PRICING", `[{"model":"deepseek-v4","input_per_m":0.5,"output_per_m":1.5}]`)
	cfg, err := Load()
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if len(cfg.AI.Pricing) != 1 || cfg.AI.Pricing[0].Model != "deepseek-v4" ||
		cfg.AI.Pricing[0].InputPerM != 0.5 || cfg.AI.Pricing[0].OutputPerM != 1.5 {
		t.Fatalf("unexpected pricing rules: %+v", cfg.AI.Pricing)
	}
}

func TestLoadAIPricingRejectsInvalidRules(t *testing.T) {
	cases := map[string]string{
		"malformed json":  `[{"model":`,
		"unknown field":   `[{"model":"m","input_per_m":1,"output_per_m":2,"currency":"USD"}]`,
		"missing model":   `[{"input_per_m":1,"output_per_m":2}]`,
		"zero price":      `[{"model":"m","input_per_m":0,"output_per_m":2}]`,
		"negative price":  `[{"model":"m","input_per_m":-1,"output_per_m":2}]`,
		"duplicate model": `[{"model":"m","input_per_m":1,"output_per_m":2},{"model":"M","input_per_m":1,"output_per_m":2}]`,
	}
	for name, raw := range cases {
		t.Run(name, func(t *testing.T) {
			setBaseEnv(t)
			t.Setenv("RDTOOLS_AI__PRICING", raw)
			if _, err := Load(); err == nil || !strings.Contains(err.Error(), "RDTOOLS_AI__PRICING") {
				t.Fatalf("expected a pricing error, got %v", err)
			}
		})
	}
}

// TestLoadDotEnvRequiresOptIn proves .env is never read silently: without
// RDTOOLS_CONFIG__DOTENV_PATH the file is ignored, and even with the path an
// existing process variable wins.
func TestLoadDotEnvRequiresOptIn(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, ".env")
	content := "RDTOOLS_DATABASE__URL=postgresql://from-dotenv@127.0.0.1:5432/db\n" +
		"RDTOOLS_AUTH__JWT_SECRET=dotenv-secret\n" +
		"RDTOOLS_AI__OPENAI__API_KEY=dotenv-key\n"
	if err := os.WriteFile(path, []byte(content), 0o600); err != nil {
		t.Fatal(err)
	}

	// No opt-in path: the file must not be read. Missing required vars still
	// fail Load, proving nothing was pulled from the file.
	setBaseEnv(t)
	t.Setenv("RDTOOLS_DATABASE__URL", "")
	t.Setenv("RDTOOLS_AUTH__JWT_SECRET", "")
	t.Setenv("RDTOOLS_AI__OPENAI__API_KEY", "")
	t.Setenv("RDTOOLS_CONFIG__DOTENV_PATH", "")
	if _, err := Load(); err == nil {
		t.Fatal("expected Load to fail without the required env vars")
	}
	if os.Getenv("RDTOOLS_AI__OPENAI__API_KEY") != "" {
		t.Fatal("dotenv leaked into the process environment without opt-in")
	}

	// Explicit opt-in loads the file, but process env still wins.
	setBaseEnv(t)
	t.Setenv("RDTOOLS_CONFIG__DOTENV_PATH", path)
	t.Setenv("RDTOOLS_AUTH__JWT_SECRET", "process-secret")
	cfg, err := Load()
	if err != nil {
		t.Fatalf("load with opt-in dotenv: %v", err)
	}
	if cfg.JWTSecret != "process-secret" {
		t.Fatalf("process env must win over dotenv, got %q", cfg.JWTSecret)
	}
	if cfg.AI.Providers["openai"].APIKey != "dotenv-key" {
		t.Fatalf("expected dotenv key to fill the openai block, got %q", cfg.AI.Providers["openai"].APIKey)
	}
}

func TestLoadDotEnvRefusedInProduction(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, ".env")
	if err := os.WriteFile(path, []byte("RDTOOLS_AI__OPENAI__API_KEY=dotenv-key\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	setBaseEnv(t)
	t.Setenv("RDTOOLS_APP__ENVIRONMENT", "production")
	t.Setenv("RDTOOLS_CONFIG__DOTENV_PATH", path)
	_, err := Load()
	if err == nil || !strings.Contains(err.Error(), "RDTOOLS_CONFIG__DOTENV_PATH") {
		t.Fatalf("expected production refusal, got %v", err)
	}
	if os.Getenv("RDTOOLS_AI__OPENAI__API_KEY") != "" {
		t.Fatal("production must not load dotenv values")
	}
}

func TestLoadDotEnvDisabledSwitchAndParseErrors(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, ".env")
	if err := os.WriteFile(path, []byte("RDTOOLS_AI__OPENAI__API_KEY=dotenv-key\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	setBaseEnv(t)
	t.Setenv("RDTOOLS_CONFIG__DOTENV_PATH", path)
	t.Setenv("RDTOOLS_DOTENV_DISABLED", "1")
	if _, err := Load(); err != nil {
		t.Fatalf("load with dotenv disabled: %v", err)
	}
	if os.Getenv("RDTOOLS_AI__OPENAI__API_KEY") != "" {
		t.Fatal("disabled dotenv must not set variables")
	}

	bad := filepath.Join(dir, "bad.env")
	if err := os.WriteFile(bad, []byte("NOT A VALID LINE\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	setBaseEnv(t)
	t.Setenv("RDTOOLS_CONFIG__DOTENV_PATH", bad)
	_, err := Load()
	if err == nil || !strings.Contains(err.Error(), "KEY=VALUE") {
		t.Fatalf("expected a parse error, got %v", err)
	}
	if strings.Contains(err.Error(), "NOT A VALID LINE") {
		t.Fatalf("parse error must not echo file contents: %v", err)
	}
}

// TestLoadCPAAliasesRequireOptIn proves CPA_* values are only used when
// RDTOOLS_AI__CPA_ENV_ENABLED is set, and a multi-model CPA_MODELS fails with
// an actionable error that never echoes the API key.
func TestLoadCPAAliasesRequireOptIn(t *testing.T) {
	setBaseEnv(t)
	t.Setenv("CPA_BASE_URL", "https://cpa.example/v1")
	t.Setenv("CPA_API_KEY", "sk-cpa-secret")
	t.Setenv("CPA_MODELS", "deepseek-v4")
	cfg, err := Load()
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if cfg.AI.Providers["openai"].APIKey != "" || cfg.AI.Providers["openai"].Model != "" {
		t.Fatalf("CPA_* must not be mapped without opt-in: %+v", cfg.AI.Providers["openai"])
	}

	setBaseEnv(t)
	t.Setenv("RDTOOLS_AI__CPA_ENV_ENABLED", "1")
	t.Setenv("CPA_BASE_URL", "https://cpa.example/v1")
	t.Setenv("CPA_API_KEY", "sk-cpa-secret")
	t.Setenv("CPA_MODELS", "deepseek-v4")
	cfg, err = Load()
	if err != nil {
		t.Fatalf("load with CPA opt-in: %v", err)
	}
	openai := cfg.AI.Providers["openai"]
	if openai.APIBase != "https://cpa.example/v1" || openai.APIKey != "sk-cpa-secret" || openai.Model != "deepseek-v4" {
		t.Fatalf("unexpected CPA mapping: %+v", openai)
	}

	setBaseEnv(t)
	t.Setenv("RDTOOLS_AI__CPA_ENV_ENABLED", "1")
	t.Setenv("CPA_API_KEY", "sk-cpa-secret")
	t.Setenv("CPA_MODELS", "model-a,model-b")
	_, err = Load()
	if err == nil || !strings.Contains(err.Error(), "RDTOOLS_AI__OPENAI__MODEL") {
		t.Fatalf("expected a multi-model error, got %v", err)
	}
	if strings.Contains(err.Error(), "sk-cpa-secret") {
		t.Fatalf("error must not echo the API key: %v", err)
	}
}
