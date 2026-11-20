package aicomplete

import (
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/config"
)

func TestNativeProvider(t *testing.T) {
	for _, tc := range []struct {
		name, path, keyHeader, answer string
	}{
		{"anthropic", "/v1/messages", "x-api-key", `{"id":"response","stop_reason":"end_turn","content":[{"type":"text","text":"{}"}],"usage":{"input_tokens":8,"output_tokens":2}}`},
		{"google", "/v1/models/test-model:generateContent", "x-goog-api-key", `{"responseId":"response","candidates":[{"finishReason":"STOP","content":{"parts":[{"text":"hidden","thought":true},{"text":"{}"}]}}],"usageMetadata":{"promptTokenCount":8,"candidatesTokenCount":2,"totalTokenCount":10}}`},
	} {
		t.Run(tc.name, func(t *testing.T) {
			for _, status := range []int{200, 401, 429, 500} {
				t.Run(fmt.Sprint(status), func(t *testing.T) {
					server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
						if r.Method != http.MethodPost || r.URL.Path != tc.path || r.URL.RawQuery != "" || r.Header.Get(tc.keyHeader) != "key" {
							t.Errorf("unexpected request: %s %s", r.Method, r.URL)
						}
						var body map[string]any
						if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
							t.Errorf("decode request: %v", err)
							w.WriteHeader(http.StatusBadRequest)
							return
						}
						if tc.name == "anthropic" {
							if body["model"] != "test-model" || body["max_tokens"] != float64(128) || r.Header.Get("anthropic-version") != "2023-06-01" || !strings.HasPrefix(fmt.Sprint(body["system"]), "instruction") {
								t.Errorf("invalid Anthropic request: %v", body)
							}
							messages, _ := body["messages"].([]any)
							if len(messages) != 2 || !strings.Contains(fmt.Sprint(messages), "role:assistant") {
								t.Errorf("invalid Anthropic messages: %v", messages)
							}
						} else {
							generation, _ := body["generationConfig"].(map[string]any)
							if generation["maxOutputTokens"] != float64(128) || generation["responseMimeType"] != "application/json" || !strings.Contains(fmt.Sprint(body["systemInstruction"]), "instruction") || !strings.Contains(fmt.Sprint(body["contents"]), "role:model") {
								t.Errorf("invalid Gemini request: %v", body)
							}
						}
						w.WriteHeader(status)
						_, _ = fmt.Fprint(w, tc.answer)
					}))
					defer server.Close()
					client, err := NewClient(config.AISettings{DefaultProvider: tc.name, Providers: map[string]config.AIProviderSettings{
						tc.name: {APIBase: server.URL + "/v1", APIKey: "key", Model: "test-model"},
					}})
					if err != nil {
						t.Fatal(err)
					}
					answer, err := client.ChatCompletion(t.Context(), []ai.Message{{Role: "system", Content: "instruction"}, {Role: "user", Content: "question"}, {Role: "assistant", Content: "prefix"}}, 128)
					if status != 200 {
						var providerErr *ai.Error
						if !errors.As(err, &providerErr) || providerErr.StatusCode() != 502 || !strings.Contains(providerErr.Message, fmt.Sprint(status)) {
							t.Fatalf("upstream status %d: got %v", status, err)
						}
						return
					}
					if err != nil || answer.Content != "{}" || answer.Usage.RequestID != "response" || answer.Usage.TotalTokens == nil || *answer.Usage.TotalTokens != 10 {
						t.Fatalf("got %+v, %v", answer, err)
					}
				})
			}
		})
	}
}
