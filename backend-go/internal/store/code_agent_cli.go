package store

import (
	"encoding/json"
	"os"
)

// CodingCLI describes the operator-configured one-shot stdio process.
type CodingCLI struct {
	Command   string
	Args      []string
	Transport string
	Enabled   bool
}

// CodingCLIConfig carries the configuration for the local coding CLI.
func CodingCLIConfig() (map[string]CodingCLI, string) {
	var agents map[string]CodingCLI
	if json.Unmarshal([]byte(os.Getenv("RDTOOLS_CODE_AGENT__AGENTS")), &agents) != nil || os.Getenv("RDTOOLS_CODE_AGENT__ENABLED") != "true" {
		agents = nil
	}
	name := os.Getenv("RDTOOLS_CODE_AGENT__DEFAULT_AGENT")
	if name == "" {
		name = "claude-code"
	}
	return agents, name
}

// Available reports whether the coding CLI configuration can be used.
func (c CodingCLI) Available() bool {
	return c.Enabled && c.Command != "" && (c.Transport == "" || c.Transport == "stdio")
}
