package ai

import "strings"

// ModelRoute defines the provider, model tier, and streaming preference for a task kind.
type ModelRoute struct {
	TaskKind   string `json:"task_kind"`
	Provider   string `json:"provider"`
	Model      string `json:"model"`
	Tier       string `json:"tier"`
	MaxTokens  int    `json:"max_tokens"`
	Streamable bool   `json:"streamable"`
}

// StreamChunk represents one incremental token chunk emitted during SSE streaming completion.
type StreamChunk struct {
	Delta string `json:"delta"`
	Done  bool   `json:"done"`
}

// DefaultModelRoutes builds a tiered routing table (fast triage vs deep review/reasoning)
// using the configured default provider and model as fallback.
func DefaultModelRoutes(defaultProvider, defaultModel string) []ModelRoute {
	prov := strings.TrimSpace(defaultProvider)
	if prov == "" {
		prov = "openai"
	}
	mod := strings.TrimSpace(defaultModel)
	if mod == "" {
		mod = "gpt-4o-mini"
	}
	return []ModelRoute{
		{TaskKind: "fast_triage", Provider: prov, Model: mod, Tier: "fast", MaxTokens: 1024, Streamable: true},
		{TaskKind: "summarization", Provider: prov, Model: mod, Tier: "fast", MaxTokens: 2048, Streamable: true},
		{TaskKind: "spec_review", Provider: prov, Model: mod, Tier: "balanced", MaxTokens: 4096, Streamable: true},
		{TaskKind: "deep_code_review", Provider: prov, Model: mod, Tier: "reasoning", MaxTokens: 8192, Streamable: true},
	}
}

// ResolveModelRoute selects the best matching route for a task kind, falling back to the first route.
func ResolveModelRoute(routes []ModelRoute, taskKind string) ModelRoute {
	for _, r := range routes {
		if r.TaskKind == taskKind {
			return r
		}
	}
	if len(routes) > 0 {
		return routes[0]
	}
	return ModelRoute{TaskKind: taskKind, Provider: "openai", Model: "gpt-4o-mini", Tier: "fast", MaxTokens: 1024, Streamable: true}
}
