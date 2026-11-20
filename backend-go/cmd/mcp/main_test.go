package main

import (
	"os"
	"path/filepath"
	"testing"
)

func TestMCPYAMLSettings(t *testing.T) {
	path := filepath.Join(t.TempDir(), "config.yaml")
	text := []byte("mcp:\n  port: 8181\n  auth:\n    require_auth: false\n")
	if err := os.WriteFile(path, text, 0600); err != nil {
		t.Fatal(err)
	}
	cfg, err := loadYAMLSettings(path)
	if err != nil || defaultValue(cfg.MCP.Port, 8081) != 8181 || defaultValue(cfg.MCP.Auth.RequireAuth, true) || !defaultValue(cfg.MCP.Auth.AllowJWT, true) {
		t.Fatalf("invalid YAML settings: %+v %v", cfg, err)
	}
}
func TestMCPEnvironmentSettings(t *testing.T) {
	t.Setenv("RDTOOLS_MCP__MCP__PORT", "9999")
	t.Setenv("RDTOOLS_MCP__PORT", "8888")
	if value := setting("PORT", "8081"); value != "9999" {
		t.Fatalf("PORT=%q", value)
	}
	t.Setenv("RDTOOLS_MCP__MCP__AUTH__REQUIRE_AUTH", "false")
	if value, err := booleanSetting("AUTH__REQUIRE_AUTH", true); err != nil || value {
		t.Fatalf("REQUIRE_AUTH=%v %v", value, err)
	}
	t.Setenv("RDTOOLS_MCP__MCP__AUTH__REQUIRE_AUTH", "invalid")
	if _, err := booleanSetting("AUTH__REQUIRE_AUTH", true); err == nil {
		t.Fatal("accepted invalid boolean")
	}
}
