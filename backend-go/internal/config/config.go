// Package config reads the subset of RDTOOLS_* settings the Go service needs.
package config

import (
	"encoding/json"
	"fmt"
	"math"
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
	SCIM                           SCIMSettings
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
	// Pricing carries explicit, operator-supplied model prices. It is the only
	// way to price a model outside the built-in catalog: rates are never
	// invented, and an unlisted model stays unpriced (unknown cost is not 0).
	Pricing []AIPricingRule
}

// AIPricingRule is one explicit model price from RDTOOLS_AI__PRICING. Model
// names match exactly (case-insensitive, trimmed); InputPerM/OutputPerM are
// USD per million tokens and must be positive finite numbers.
type AIPricingRule struct {
	Model      string  `json:"model"`
	InputPerM  float64 `json:"input_per_m"`
	OutputPerM float64 `json:"output_per_m"`
}

// aiProviders lists the providers Python's AIProvidersConfig declares.
var aiProviders = []string{"openai", "google", "anthropic", "local"}

// localDefaultAPIBase matches Python's LocalProviderConfig default.
const localDefaultAPIBase = "http://localhost:11434/v1"

// Load reads environment variables, mapping the nested double-underscore names
// the Python service uses (RDTOOLS_AUTH__JWT_SECRET) onto Go fields.
func Load() (Config, error) {
	if err := loadDotEnv(); err != nil {
		return Config{}, err
	}
	aiSettings, err := loadAI()
	if err != nil {
		return Config{}, err
	}
	cfg := Config{
		DeliveryArtifactRoot:           env("RDTOOLS_DELIVERY__ARTIFACT_STORAGE_ROOT", "./delivery_artifacts"),
		EventsRedisURL:                 strings.TrimSpace(env("RDTOOLS_EVENTS__REDIS_URL", "")),
		AppVersion:                     env("RDTOOLS_APP__VERSION", "0.0.0-dev"),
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
		AI:                             aiSettings,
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
	scim, err := loadSCIM()
	if err != nil {
		return cfg, err
	}
	cfg.SCIM = scim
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
func loadAI() (AISettings, error) {
	settings := AISettings{
		DefaultProvider:     env("RDTOOLS_AI__DEFAULT_PROVIDER", "openai"),
		Providers:           make(map[string]AIProviderSettings, len(aiProviders)),
		DraftTimeoutSeconds: envInt("RDTOOLS_AI__DRAFT_TIMEOUT_SECONDS", 60),
		StubResponses: envBool("RDTOOLS_AI_STUB_RESPONSES", false) ||
			envBool("RDTOOLS_AI__STUB_RESPONSES", false),
	}
	pricing, err := loadAIPricing()
	if err != nil {
		return AISettings{}, err
	}
	settings.Pricing = pricing
	// CPA_* aliases are only a fallback and only when the operator opts in with
	// RDTOOLS_AI__CPA_ENV_ENABLED; the process env may carry CPA_* for other
	// tools, so Go never maps them silently.
	cpaFallback := envBool("RDTOOLS_AI__CPA_ENV_ENABLED", false)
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
		if cpaFallback && name == "openai" {
			if strings.TrimSpace(values["API_BASE"]) == "" {
				values["API_BASE"] = env("CPA_BASE_URL", "")
			}
			if strings.TrimSpace(values["API_KEY"]) == "" {
				values["API_KEY"] = env("CPA_API_KEY", "")
			}
			if strings.TrimSpace(values["MODEL"]) == "" {
				model, err := cpaModelAlias()
				if err != nil {
					return AISettings{}, err
				}
				values["MODEL"] = model
			}
		}
		settings.Providers[name] = AIProviderSettings{APIKey: values["API_KEY"], Model: values["MODEL"], APIBase: values["API_BASE"]}
	}
	local := settings.Providers["local"]
	if local.APIBase == "" {
		local.APIBase = localDefaultAPIBase
		settings.Providers["local"] = local
	}
	return settings, nil
}

// cpaModelAlias resolves CPA_MODELS. A single model is accepted as-is; a
// comma-separated list is ambiguous, so startup fails with an actionable
// message that never echoes credentials.
func cpaModelAlias() (string, error) {
	raw := strings.TrimSpace(env("CPA_MODELS", ""))
	if raw == "" {
		return "", nil
	}
	models := []string{}
	for _, part := range strings.Split(raw, ",") {
		if trimmed := strings.TrimSpace(part); trimmed != "" {
			models = append(models, trimmed)
		}
	}
	if len(models) > 1 {
		return "", fmt.Errorf("CPA_MODELS lists %d models; set RDTOOLS_AI__OPENAI__MODEL (or RDTOOLS_AI__PROVIDERS__OPENAI__MODEL) to one model", len(models))
	}
	if len(models) == 1 {
		return models[0], nil
	}
	return "", nil
}

// loadAIPricing parses RDTOOLS_AI__PRICING, a JSON array of
// {"model","input_per_m","output_per_m"} rules. Empty means no explicit rules;
// malformed input is a startup error so a typo cannot silently unprices a
// model.
func loadAIPricing() ([]AIPricingRule, error) {
	raw := strings.TrimSpace(env("RDTOOLS_AI__PRICING", ""))
	if raw == "" {
		return nil, nil
	}
	decoder := json.NewDecoder(strings.NewReader(raw))
	decoder.DisallowUnknownFields()
	var rules []AIPricingRule
	if err := decoder.Decode(&rules); err != nil {
		return nil, fmt.Errorf("RDTOOLS_AI__PRICING must be a JSON array of {model,input_per_m,output_per_m}: %v", err)
	}
	seen := map[string]bool{}
	for index := range rules {
		rule := &rules[index]
		rule.Model = strings.TrimSpace(rule.Model)
		if rule.Model == "" {
			return nil, fmt.Errorf("RDTOOLS_AI__PRICING[%d]: model is required", index)
		}
		key := strings.ToLower(rule.Model)
		if seen[key] {
			return nil, fmt.Errorf("RDTOOLS_AI__PRICING[%d]: duplicate model %q", index, rule.Model)
		}
		seen[key] = true
		for field, value := range map[string]float64{"input_per_m": rule.InputPerM, "output_per_m": rule.OutputPerM} {
			if math.IsNaN(value) || math.IsInf(value, 0) || value <= 0 {
				return nil, fmt.Errorf("RDTOOLS_AI__PRICING[%d].%s must be a positive finite number (USD per million tokens)", index, field)
			}
		}
	}
	return rules, nil
}

// loadDotEnv loads a local env file only when the operator explicitly names it
// with RDTOOLS_CONFIG__DOTENV_PATH. It is never implicit: with no path, no
// file is read, and RDTOOLS_DOTENV_DISABLED=1 blocks it for tests. Existing
// process environment variables always win, the file is refused in production,
// and parse errors name only the line and key, never values.
func loadDotEnv() error {
	if envBool("RDTOOLS_DOTENV_DISABLED", false) {
		return nil
	}
	path := strings.TrimSpace(env("RDTOOLS_CONFIG__DOTENV_PATH", ""))
	if path == "" {
		return nil
	}
	if strings.EqualFold(strings.TrimSpace(env("RDTOOLS_APP__ENVIRONMENT", "")), "production") {
		return fmt.Errorf("RDTOOLS_CONFIG__DOTENV_PATH is not allowed when RDTOOLS_APP__ENVIRONMENT=production")
	}
	data, err := os.ReadFile(path)
	if err != nil {
		return fmt.Errorf("RDTOOLS_CONFIG__DOTENV_PATH: cannot read %s: %v", path, err)
	}
	lines := strings.Split(string(data), "\n")
	for index, rawLine := range lines {
		line := strings.TrimSpace(strings.TrimSuffix(rawLine, "\r"))
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		line = strings.TrimPrefix(line, "export ")
		line = strings.TrimSpace(line)
		separator := strings.IndexByte(line, '=')
		if separator <= 0 {
			return fmt.Errorf("RDTOOLS_CONFIG__DOTENV_PATH:%d: expected KEY=VALUE", index+1)
		}
		key := strings.TrimSpace(line[:separator])
		if !validEnvKey(key) {
			return fmt.Errorf("RDTOOLS_CONFIG__DOTENV_PATH:%d: invalid key %q", index+1, key)
		}
		value, err := dotEnvValue(strings.TrimSpace(line[separator+1:]))
		if err != nil {
			return fmt.Errorf("RDTOOLS_CONFIG__DOTENV_PATH:%d: %v (key %s)", index+1, err, key)
		}
		// An empty process variable is treated as unset (matching env()), so
		// dotenv may fill it; a non-empty process value always wins.
		if existing, present := os.LookupEnv(key); present && existing != "" {
			continue
		}
		if err := os.Setenv(key, value); err != nil {
			return fmt.Errorf("RDTOOLS_CONFIG__DOTENV_PATH:%d: cannot set %s: %v", index+1, key, err)
		}
	}
	return nil
}

func validEnvKey(key string) bool {
	if key == "" {
		return false
	}
	for index, r := range key {
		switch {
		case r >= 'A' && r <= 'Z', r >= 'a' && r <= 'z', r == '_':
		case index > 0 && r >= '0' && r <= '9':
		default:
			return false
		}
	}
	return true
}

// dotEnvValue accepts bare, single-quoted or double-quoted values without
// running any shell expansion. A trailing inline comment after an unquoted
// value is stripped; quoted values must close on the same line.
func dotEnvValue(raw string) (string, error) {
	if raw == "" {
		return "", nil
	}
	quote := raw[0]
	if quote == '"' || quote == '\'' {
		end := strings.IndexByte(raw[1:], quote)
		if end < 0 {
			return "", fmt.Errorf("unterminated quoted value")
		}
		rest := strings.TrimSpace(raw[2+end:])
		if rest != "" && !strings.HasPrefix(rest, "#") {
			return "", fmt.Errorf("unexpected text after quoted value")
		}
		return raw[1 : 1+end], nil
	}
	if comment := strings.Index(raw, " #"); comment >= 0 {
		raw = raw[:comment]
	}
	return strings.TrimSpace(raw), nil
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
