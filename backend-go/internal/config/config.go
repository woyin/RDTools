// Package config reads the subset of RDTOOLS_* settings the Go service needs.
package config

import (
	"fmt"
	"os"
	"strconv"
	"strings"
)

type Config struct {
	DatabaseURL  string
	Environment  string
	JWTSecret    string
	JWTExpireMin int
	BuildCommit  string
	ListenAddr   string
}

// Load reads environment variables, mapping the nested double-underscore names
// the Python service uses (RDTOOLS_AUTH__JWT_SECRET) onto Go fields.
func Load() (Config, error) {
	cfg := Config{
		DatabaseURL:  env("RDTOOLS_DATABASE__URL", ""),
		Environment:  env("RDTOOLS_APP__ENVIRONMENT", "development"),
		JWTSecret:    env("RDTOOLS_AUTH__JWT_SECRET", ""),
		JWTExpireMin: envInt("RDTOOLS_AUTH__JWT_EXPIRE_MINUTES", 60),
		BuildCommit:  env("RDTOOLS_BUILD_COMMIT", "unknown"),
		ListenAddr:   env("RDTOOLS_LISTEN_ADDR", ":8082"),
	}
	if cfg.DatabaseURL == "" {
		return cfg, fmt.Errorf("RDTOOLS_DATABASE__URL is required")
	}
	if cfg.JWTSecret == "" {
		return cfg, fmt.Errorf("RDTOOLS_AUTH__JWT_SECRET is required")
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
