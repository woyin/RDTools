// Package config reads the subset of RDTOOLS_* settings the Go service needs.
package config

import (
	"fmt"
	"os"
	"strconv"
	"strings"
)

// Config holds runtime settings for the RDTools Go services.
type Config struct {
	MetricsEnabled                 bool
	DeliveryArtifactRoot           string
	EventsRedisURL                 string
	AppVersion                     string
	HealthCheckDB                  bool
	WorkspaceRoot                  string
	ApprovalWindowHours            int
	TerminalObservationWindowHours int
	OAuth                          OAuthSettings
	AllowRegistration              bool
	DatabaseURL                    string
	Environment                    string
	JWTSecret                      string
	JWTExpireMin                   int
	BuildCommit                    string
	ListenAddr                     string
	Email                          EmailSettings
	Features                       map[string]bool
	AI                             AISettings
}

// AIProviderSettings mirrors one RDTOOLS_AI__<PROVIDER>__* block.
type AIProviderSettings struct {
	APIKey  string
	Model   string
	APIBase string
}

// AISettings mirrors the AI settings the Python service reads. Variable names
// and defaults are Python's (backend/app/core/config.py); the Go service adds
// no second naming scheme.
type AISettings struct {
	DefaultProvider     string
	Providers           map[string]AIProviderSettings
	DraftTimeoutSeconds int
	StubResponses       bool
}

// aiProviders lists the providers Python's AIProvidersConfig declares.
var aiProviders = []string{"openai", "google", "anthropic", "local"}

// localDefaultAPIBase matches Python's LocalProviderConfig default.
const localDefaultAPIBase = "http://localhost:11434/v1"

// Load reads environment variables, mapping the nested double-underscore names
// the Python service uses (RDTOOLS_AUTH__JWT_SECRET) onto Go fields.
func Load() (Config, error) {
	cfg := Config{
		DeliveryArtifactRoot:           env("RDTOOLS_DELIVERY__ARTIFACT_STORAGE_ROOT", "./delivery_artifacts"),
		EventsRedisURL:                 strings.TrimSpace(env("RDTOOLS_EVENTS__REDIS_URL", "")),
		AppVersion:                     env("RDTOOLS_APP__VERSION", "0.1.0"),
		MetricsEnabled:                 envBool("RDTOOLS_OBSERVABILITY__METRICS_ENABLED", true),
		HealthCheckDB:                  envBool("RDTOOLS_OBSERVABILITY__HEALTH_CHECK_DB", true),
		WorkspaceRoot:                  env("RDTOOLS_CODE_AGENT__WORKSPACE_ROOT", "./code_agent_workspaces"),
		ApprovalWindowHours:            envInt("RDTOOLS_CODE_AGENT__APPROVAL_WINDOW_HOURS", 24),
		TerminalObservationWindowHours: envInt("RDTOOLS_CODE_AGENT__TERMINAL_OBSERVATION_WINDOW_HOURS", 1),
		OAuth:                          loadOAuth(),
		AllowRegistration:              true,
		DatabaseURL:                    env("RDTOOLS_DATABASE__URL", ""),
		Environment:                    env("RDTOOLS_APP__ENVIRONMENT", "development"),
		JWTSecret:                      env("RDTOOLS_AUTH__JWT_SECRET", ""),
		JWTExpireMin:                   envInt("RDTOOLS_AUTH__JWT_EXPIRE_MINUTES", 1440),
		BuildCommit:                    env("RDTOOLS_BUILD_COMMIT", "unknown"),
		ListenAddr:                     env("RDTOOLS_LISTEN_ADDR", ":8082"),
		AI:                             loadAI(),
	}
	if raw, present := os.LookupEnv("RDTOOLS_AUTH__ALLOW_REGISTRATION"); present {
		switch strings.ToLower(raw) {
		case "1", "true", "t", "yes", "y", "on":
			cfg.AllowRegistration = true
		case "0", "false", "f", "no", "n", "off":
			cfg.AllowRegistration = false
		default:
			return cfg, fmt.Errorf("RDTOOLS_AUTH__ALLOW_REGISTRATION must be a boolean")
		}
	}
	features, err := loadFeatures()
	if err != nil {
		return cfg, err
	}
	cfg.Features = features
	email, err := loadEmail()
	if err != nil {
		return cfg, err
	}
	cfg.Email = email
	if cfg.DatabaseURL == "" {
		return cfg, fmt.Errorf("RDTOOLS_DATABASE__URL is required")
	}
	if cfg.JWTSecret == "" {
		return cfg, fmt.Errorf("RDTOOLS_AUTH__JWT_SECRET is required")
	}
	// Same production rule as config.py's safety checks: the stub answer path
	// is test-only and must never serve a production deployment.
	if cfg.AI.StubResponses && strings.EqualFold(cfg.Environment, "production") {
		return cfg, fmt.Errorf("ai.stub_responses is test-only and must be disabled when RDTOOLS_APP__ENVIRONMENT=production")
	}
	cfg.DatabaseURL = normalizeDatabaseURL(cfg.DatabaseURL)
	return cfg, nil
}

// normalizeDatabaseURL accepts the SQLAlchemy URL the Python service uses and
// returns the libpq form pgx understands.
func normalizeDatabaseURL(raw string) string {
	replaced := strings.Replace(raw, "postgresql+asyncpg://", "postgres://", 1)
	return strings.Replace(replaced, "postgresql://", "postgres://", 1)
}

func env(name, fallback string) string {
	if value, ok := os.LookupEnv(name); ok && value != "" {
		return value
	}
	return fallback
}

// loadAI reads the provider blocks and the draft-only switches. Both the
// native name RDTOOLS_AI_STUB_RESPONSES and Python's nested
// RDTOOLS_AI__STUB_RESPONSES enable the stub path; neither changes Python.
func loadAI() AISettings {
	settings := AISettings{
		DefaultProvider:     env("RDTOOLS_AI__DEFAULT_PROVIDER", "openai"),
		Providers:           make(map[string]AIProviderSettings, len(aiProviders)),
		DraftTimeoutSeconds: envInt("RDTOOLS_AI__DRAFT_TIMEOUT_SECONDS", 60),
		StubResponses: envBool("RDTOOLS_AI_STUB_RESPONSES", false) ||
			envBool("RDTOOLS_AI__STUB_RESPONSES", false),
	}
	for _, name := range aiProviders {
		prefix := "RDTOOLS_AI__" + strings.ToUpper(name) + "__"
		canonical := "RDTOOLS_AI__PROVIDERS__" + strings.ToUpper(name) + "__"
		values := map[string]string{}
		for _, field := range []string{"API_KEY", "MODEL", "API_BASE"} {
			value, present := os.LookupEnv(canonical + field)
			if !present {
				value = env(prefix+field, "")
			}
			values[field] = value
		}
		settings.Providers[name] = AIProviderSettings{APIKey: values["API_KEY"], Model: values["MODEL"], APIBase: values["API_BASE"]}
	}
	local := settings.Providers["local"]
	if local.APIBase == "" {
		local.APIBase = localDefaultAPIBase
		settings.Providers["local"] = local
	}
	return settings
}

func envBool(name string, fallback bool) bool {
	switch strings.ToLower(strings.TrimSpace(env(name, ""))) {
	case "1", "true", "yes", "on":
		return true
	case "0", "false", "no", "off":
		return false
	}
	return fallback
}

func envInt(name string, fallback int) int {
	raw := env(name, "")
	if raw == "" {
		return fallback
	}
	parsed, err := strconv.Atoi(raw)
	if err != nil {
		return fallback
	}
	return parsed
}
