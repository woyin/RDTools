package ai

import (
	"context"
	"encoding/json"
	"fmt"
	"github.com/woyin/RDTools/backend-go/internal/config"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestSharedNativeProviders(t *testing.T) {
	for _, provider := range []string{"anthropic", "google"} {
		for _, structured := range []bool{true, false} {
			t.Run(fmt.Sprintf("%s/structured=%v", provider, structured), func(t *testing.T) {
				upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
					var request map[string]any
					if err := json.NewDecoder(r.Body).Decode(&request); err != nil {
						t.Fatal(err)
					}
					if provider == "anthropic" {
						if r.URL.Path != "/v1/messages" || r.Header.Get("x-api-key") != "test" || r.Header.Get("anthropic-version") != "2023-06-01" {
							t.Error("wrong Anthropic protocol")
						}
						system := request["system"].(string)
						if strings.Contains(system, "Return a single JSON object") != structured {
							t.Errorf("JSON instruction=%q", system)
						}
						fmt.Fprint(w, `{"content":[{"type":"text","text":"answer"}],"stop_reason":"end_turn","usage":{"input_tokens":3,"output_tokens":2}}`)
					} else {
						if r.URL.Path != "/v1/models/model:generateContent" || r.Header.Get("x-goog-api-key") != "test" || r.URL.RawQuery != "" {
							t.Error("wrong Google protocol")
						}
						generation := request["generationConfig"].(map[string]any)
						_, jsonMode := generation["responseMimeType"]
						if jsonMode != structured {
							t.Error("incorrect Gemini text mode")
						}
						fmt.Fprint(w, `{"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":"private","thought":true},{"text":"answer"}]}}],"usageMetadata":{"promptTokenCount":3,"candidatesTokenCount":2,"totalTokenCount":5}}`)
					}
				}))
				defer upstream.Close()
				settings := config.AISettings{DefaultProvider: provider, Providers: map[string]config.AIProviderSettings{provider: {APIBase: upstream.URL + "/v1", Model: "model", APIKey: "test"}}}
				client, err := NewClient(settings)
				if err != nil {
					t.Fatal(err)
				}
				messages := []Message{{Role: "system", Content: "rules"}, {Role: "user", Content: "question"}}
				var result Completion
				if structured {
					result, err = client.ChatCompletion(context.Background(), messages, 32)
				} else {
					result, err = client.ChatText(context.Background(), messages, 32)
				}
				if err != nil || result.Content != "answer" || result.Usage.TotalTokens == nil || *result.Usage.TotalTokens != 5 {
					t.Fatalf("result=%#v error=%v", result, err)
				}
				settings.StubResponses = true
				if _, err := NewClient(settings); err == nil {
					t.Fatal("stub configuration reached real client")
				}
			})
		}
	}
}
func TestSharedNativeTruncationAndRedirect(t *testing.T) {
	for _, provider := range []string{"anthropic", "google"} {
		for _, redirect := range []bool{false, true} {
			upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if redirect {
					w.Header().Set("Location", "http://127.0.0.1:1/leak")
					w.WriteHeader(307)
					return
				}
				if provider == "anthropic" {
					fmt.Fprint(w, `{"content":[{"type":"text","text":"partial"}],"stop_reason":"max_tokens"}`)
				} else {
					fmt.Fprint(w, `{"candidates":[{"finishReason":"MAX_TOKENS","content":{"parts":[{"text":"partial"}]}}]}`)
				}
			}))
			client, err := NewClient(config.AISettings{DefaultProvider: provider, Providers: map[string]config.AIProviderSettings{provider: {APIBase: upstream.URL, APIKey: "test", Model: "model"}}})
			if err != nil {
				t.Fatal(err)
			}
			_, err = client.ChatCompletion(context.Background(), []Message{{Role: "user", Content: "x"}}, 1)
			if err == nil {
				t.Fatal("partial or redirect accepted")
			}
			if !redirect && asAIError(t, err).Code != CodeTruncatedResponse {
				t.Fatal(err)
			}
			upstream.Close()
		}
	}
}
