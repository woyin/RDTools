package store

import "testing"

func TestCodeAgentCLIConfig(t *testing.T) {
	t.Setenv("RDTOOLS_CODE_AGENT__DEFAULT_AGENT", "fixture")
	t.Setenv("RDTOOLS_CODE_AGENT__AGENTS", `{"fixture":{"command":"example","enabled":true,"transport":"stdio"},"other":{"command":"example","enabled":true,"transport":"http"}}`)
	t.Setenv("RDTOOLS_CODE_AGENT__ENABLED", "false")
	if agents, _ := CodingCLIConfig(); len(agents) != 0 {
		t.Fatal("catalog exposed when disabled")
	}
	t.Setenv("RDTOOLS_CODE_AGENT__ENABLED", "true")
	agents, name := CodingCLIConfig()
	if name != "fixture" || !agents[name].Available() || agents["other"].Available() {
		t.Fatalf("unexpected catalog: %v, default %q", agents, name)
	}
}
