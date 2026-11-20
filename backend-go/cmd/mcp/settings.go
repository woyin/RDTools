package main

import (
	"fmt"
	"os"

	"go.yaml.in/yaml/v3"
)

type yamlSettings struct {
	MCP struct {
		Enabled *bool   `yaml:"enabled"`
		Host    *string `yaml:"host"`
		Port    *int    `yaml:"port"`
		Auth    struct {
			RequireAuth *bool `yaml:"require_auth"`
			AllowAPIKey *bool `yaml:"allow_api_key"`
			AllowJWT    *bool `yaml:"allow_jwt"`
		} `yaml:"auth"`
	} `yaml:"mcp"`
}

func loadYAMLSettings(path string) (yamlSettings, error) {
	var settings yamlSettings
	paths := []string{path}
	if path == "" {
		paths = []string{"config.yaml"}
	}
	for _, candidate := range paths {
		data, err := os.ReadFile(candidate)
		if path == "" && os.IsNotExist(err) {
			continue
		}
		if err != nil {
			return settings, err
		}
		if err := yaml.Unmarshal(data, &settings); err != nil {
			return settings, fmt.Errorf("read MCP settings from %s: %w", candidate, err)
		}
		break
	}
	return settings, nil
}

func defaultValue[T any](value *T, fallback T) T {
	if value != nil {
		return *value
	}
	return fallback
}
