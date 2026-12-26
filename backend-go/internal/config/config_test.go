package config

import (
	"strings"
	"testing"
)

// setBaseEnv supplies the two settings Load always requires, so a test can
// focus on the AI block.
func setBaseEnv(t *testing.T) {
	t.Helper()
	t.Setenv("RDTOOLS_DATABASE__URL", "postgresql://user:pass@127.0.0.1:5432/db")
	t.Setenv("RDTOOLS_AUTH__JWT_SECRET", "jwt-secret")
	t.Setenv("RDTOOLS_APP__ENVIRONMENT", "development")
	t.Setenv("RDTOOLS_AI_STUB_RESPONSES", "")
	t.Setenv("RDTOOLS_AI__STUB_RESPONSES", "")
	t.Setenv("RDTOOLS_AI__DEFAULT_PROVIDER", "")
	t.Setenv("RDTOOLS_AI__DRAFT_TIMEOUT_SECONDS", "")
	t.Setenv("RDTOOLS_AI__PRICING", "")
	t.Setenv("RDTOOLS_AI__CPA_ENV_ENABLED", "")
	t.Setenv("RDTOOLS_CONFIG__DOTENV_PATH", "")
	t.Setenv("RDTOOLS_DOTENV_DISABLED", "")
	t.Setenv("CPA_BASE_URL", "")
	t.Setenv("CPA_API_KEY", "")
	t.Setenv("CPA_MODELS", "")
	for _, provider := range []string{"OPENAI", "GOOGLE", "ANTHROPIC", "LOCAL"} {
		for _, suffix := range []string{"API_KEY", "MODEL", "API_BASE"} {
			t.Setenv("RDTOOLS_AI__"+provider+"__"+suffix, "")
		}
	}
}

func TestLoadReadsAISettings(t *testing.T) {
	setBaseEnv(t)
	t.Setenv("RDTOOLS_AI__DEFAULT_PROVIDER", "local")
	t.Setenv("RDTOOLS_AI__OPENAI__API_KEY", "sk-test")
	t.Setenv("RDTOOLS_AI__OPENAI__MODEL", "gpt-4o-mini")
	t.Setenv("RDTOOLS_AI__OPENAI__API_BASE", "https://gateway.example/v1")
	t.Setenv("RDTOOLS_AI__DRAFT_TIMEOUT_SECONDS", "20")

	cfg, err := Load()
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if cfg.AI.DefaultProvider != "local" {
		t.Fatalf("expected the configured provider, got %q", cfg.AI.DefaultProvider)
	}
	openai := cfg.AI.Providers["openai"]
	if openai.APIKey != "sk-test" || openai.Model != "gpt-4o-mini" || openai.APIBase != "https://gateway.example/v1" {
		t.Fatalf("unexpected openai block: %+v", openai)
	}
	if cfg.AI.DraftTimeoutSeconds != 20 {
		t.Fatalf("expected the configured draft timeout, got %d", cfg.AI.DraftTimeoutSeconds)
	}
	if cfg.AI.StubResponses {
		t.Fatal("stub responses must default to off")
	}
	if got := cfg.AI.Providers["local"].APIBase; got != localDefaultAPIBase {
		t.Fatalf("expected Python's local default base, got %q", got)
	}
}

func TestLoadAIDraftTimeoutDefaultsToSixty(t *testing.T) {
	setBaseEnv(t)
	cfg, err := Load()
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if cfg.AI.DraftTimeoutSeconds != 60 {
		t.Fatalf("expected the 60 second default, got %d", cfg.AI.DraftTimeoutSeconds)
	}
	if cfg.AI.DefaultProvider != "openai" {
		t.Fatalf("expected openai as the default provider, got %q", cfg.AI.DefaultProvider)
	}
}

// TestLoadRefusesStubResponsesInProduction mirrors config.py's production
// safety rule: the stub answer path is test-only.
func TestLoadRefusesStubResponsesInProduction(t *testing.T) {
	for _, name := range []string{"RDTOOLS_AI_STUB_RESPONSES", "RDTOOLS_AI__STUB_RESPONSES"} {
		t.Run(name, func(t *testing.T) {
			setBaseEnv(t)
			t.Setenv("RDTOOLS_APP__ENVIRONMENT", "production")
			t.Setenv(name, "1")
			_, err := Load()
			if err == nil || !strings.Contains(err.Error(), "ai.stub_responses") {
				t.Fatalf("expected the ai.stub_responses production failure, got %v", err)
			}
		})
	}
}

func TestLoadAllowsStubResponsesOutsideProduction(t *testing.T) {
	setBaseEnv(t)
	t.Setenv("RDTOOLS_AI_STUB_RESPONSES", "1")
	cfg, err := Load()
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if !cfg.AI.StubResponses {
		t.Fatal("expected the stub switch to be on outside production")
	}
}

func TestLoadCanonicalProviderSettings(t *testing.T) {
	setBaseEnv(t)
	t.Setenv("RDTOOLS_AI__OPENAI__MODEL", "legacy")
	t.Setenv("RDTOOLS_AI__PROVIDERS__OPENAI__MODEL", "canonical")
	t.Setenv("RDTOOLS_AI__PROVIDERS__OPENAI__API_KEY", "")
	t.Setenv("RDTOOLS_AI__OPENAI__API_KEY", "legacy-key")
	cfg, err := Load()
	if err != nil {
		t.Fatal(err)
	}
	if cfg.AI.Providers["openai"].Model != "canonical" || cfg.AI.Providers["openai"].APIKey != "" {
		t.Fatal("canonical provider values, including explicit empty, must win")
	}
	if cfg.JWTExpireMin != 1440 {
		t.Fatalf("Python JWT default: %d", cfg.JWTExpireMin)
	}
}
