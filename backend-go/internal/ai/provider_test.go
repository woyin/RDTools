package ai

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/config"
)

func openAISettings(apiKey, model, apiBase string) config.AISettings {
	return config.AISettings{
		DefaultProvider:     "openai",
		DraftTimeoutSeconds: 60,
		Providers: map[string]config.AIProviderSettings{
			"openai": {APIKey: apiKey, Model: model, APIBase: apiBase},
			"local":  {APIBase: "http://localhost:11434/v1"},
		},
	}
}

func asAIError(t *testing.T, err error) *Error {
	t.Helper()
	var aiErr *Error
	if !errors.As(err, &aiErr) {
		t.Fatalf("expected *ai.Error, got %v", err)
	}
	return aiErr
}

func jsonText(t *testing.T, value any) string {
	t.Helper()
	encoded, err := json.Marshal(value)
	if err != nil {
		t.Fatalf("marshal test payload: %v", err)
	}
	return string(encoded)
}

// completionBody renders one OpenAI-compatible completion answer.
func completionBody(t *testing.T, finishReason, content string) string {
	t.Helper()
	return jsonText(t, map[string]any{
		"id": "cmpl-test",
		"choices": []any{map[string]any{
			"finish_reason": finishReason,
			"message":       map[string]any{"content": content},
		}},
		"usage": map[string]any{
			"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18,
		},
	})
}

func TestNewClientNotConfiguredWithoutKeyOrModel(t *testing.T) {
	_, err := NewClient(openAISettings("", "gpt-4o-mini", "https://example.test/v1"))
	if got := asAIError(t, err); got.Code != CodeNotConfigured || got.StatusCode() != http.StatusServiceUnavailable {
		t.Fatalf("missing key must be %s/503, got %s/%d", CodeNotConfigured, got.Code, got.StatusCode())
	}
	_, err = NewClient(openAISettings("sk-test", "", "https://example.test/v1"))
	if got := asAIError(t, err); got.Code != CodeNotConfigured {
		t.Fatalf("missing model must be %s, got %s", CodeNotConfigured, got.Code)
	}
}

func TestNewClientRefusesStubMode(t *testing.T) {
	settings := openAISettings("sk-test", "gpt-4o-mini", "https://example.test/v1")
	settings.StubResponses = true
	if _, err := NewClient(settings); asAIError(t, err).Code != CodeNotConfigured {
		t.Fatalf("stub mode must never build a real client")
	}
}

func TestNewClientUsesOpenAIBaseAndDraftTimeout(t *testing.T) {
	client, err := NewClient(openAISettings("sk-test", "gpt-4o-mini", ""))
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if client.apiBase != openAICompatibleBase {
		t.Fatalf("expected the OpenAI default base, got %q", client.apiBase)
	}
	if client.http.Timeout != 60*time.Second {
		t.Fatalf("expected the configured draft timeout, got %v", client.http.Timeout)
	}
}

func TestChatCompletionSendsJSONModeRequest(t *testing.T) {
	var seen struct {
		method        string
		path          string
		authorization string
		contentType   string
		body          map[string]any
	}
	answer := completionBody(t, "stop", jsonText(t, map[string]any{"suggestions": map[string]any{}}))
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		seen.method = r.Method
		seen.path = r.URL.Path
		seen.authorization = r.Header.Get("Authorization")
		seen.contentType = r.Header.Get("Content-Type")
		if err := json.NewDecoder(r.Body).Decode(&seen.body); err != nil {
			t.Errorf("decode request: %v", err)
		}
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(answer))
	}))
	defer upstream.Close()

	client, err := NewClient(openAISettings("sk-test", "gpt-4o-mini", upstream.URL))
	if err != nil {
		t.Fatalf("client: %v", err)
	}
	completion, err := client.ChatCompletion(context.Background(), []Message{
		{Role: "user", Content: "完善这个需求"},
	}, 0)
	if err != nil {
		t.Fatalf("completion: %v", err)
	}
	if seen.method != http.MethodPost || seen.path != "/chat/completions" {
		t.Fatalf("expected POST /chat/completions, got %s %s", seen.method, seen.path)
	}
	if seen.authorization != "Bearer sk-test" {
		t.Fatalf("expected the bearer key, got %q", seen.authorization)
	}
	if seen.contentType != "application/json" {
		t.Fatalf("expected a JSON body, got %q", seen.contentType)
	}
	if seen.body["model"] != "gpt-4o-mini" || seen.body["stream"] != false {
		t.Fatalf("unexpected request body: %v", seen.body)
	}
	if seen.body["max_tokens"] != float64(defaultMaxTokens) {
		t.Fatalf("expected the default max_tokens, got %v", seen.body["max_tokens"])
	}
	format, ok := seen.body["response_format"].(map[string]any)
	if !ok || format["type"] != "json_object" {
		t.Fatalf("expected json mode, got %v", seen.body["response_format"])
	}
	messages, ok := seen.body["messages"].([]any)
	if !ok || len(messages) != 1 {
		t.Fatalf("expected one forwarded message, got %v", seen.body["messages"])
	}
	if completion.Usage.TotalTokens == nil || *completion.Usage.TotalTokens != 18 {
		t.Fatalf("expected the reported token total, got %v", completion.Usage.TotalTokens)
	}
	if completion.Usage.RequestID != "cmpl-test" {
		t.Fatalf("expected the request id, got %q", completion.Usage.RequestID)
	}
	if _, err := ParseJSONObject(completion.Content); err != nil {
		t.Fatalf("a valid upstream answer must parse: %v", err)
	}
}

// TestChatCompletionUpstreamFailuresAreInvalidDraft keeps every provider
// failure on the single 502 code the Python draft writer returns.
func TestChatCompletionUpstreamFailuresAreInvalidDraft(t *testing.T) {
	cases := []struct {
		name   string
		status int
		body   string
	}{
		{name: "server error", status: http.StatusInternalServerError, body: jsonText(t, map[string]any{"error": "boom"})},
		{name: "not an envelope", status: http.StatusOK, body: "plain text"},
		{name: "no choices", status: http.StatusOK, body: jsonText(t, map[string]any{"choices": []any{}})},
		{name: "empty content", status: http.StatusOK, body: completionBody(t, "stop", "   ")},
	}
	for _, testCase := range cases {
		t.Run(testCase.name, func(t *testing.T) {
			upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
				w.WriteHeader(testCase.status)
				_, _ = w.Write([]byte(testCase.body))
			}))
			defer upstream.Close()
			client, err := NewClient(openAISettings("sk-test", "gpt-4o-mini", upstream.URL))
			if err != nil {
				t.Fatalf("client: %v", err)
			}
			_, err = client.ChatCompletion(context.Background(), []Message{{Role: "user", Content: "x"}}, 100)
			if got := asAIError(t, err); got.Code != CodeInvalidDraftResponse || got.StatusCode() != http.StatusBadGateway {
				t.Fatalf("expected %s/502, got %s/%d", CodeInvalidDraftResponse, got.Code, got.StatusCode())
			}
		})
	}
}

func TestChatCompletionTruncatedOutputIsRejected(t *testing.T) {
	answer := completionBody(t, "length", jsonText(t, map[string]any{"suggestions": map[string]any{}}))
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		_, _ = w.Write([]byte(answer))
	}))
	defer upstream.Close()
	client, err := NewClient(openAISettings("sk-test", "gpt-4o-mini", upstream.URL))
	if err != nil {
		t.Fatalf("client: %v", err)
	}
	_, err = client.ChatCompletion(context.Background(), []Message{{Role: "user", Content: "x"}}, 16)
	if got := asAIError(t, err); got.Code != CodeTruncatedResponse || got.StatusCode() != http.StatusBadGateway {
		t.Fatalf("expected %s/502, got %s/%d", CodeTruncatedResponse, got.Code, got.StatusCode())
	}
}

func TestChatCompletionTimeoutIsInvalidDraft(t *testing.T) {
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		time.Sleep(120 * time.Millisecond)
		_, _ = w.Write([]byte(completionBody(t, "stop", "{}")))
	}))
	defer upstream.Close()
	client, err := NewClient(openAISettings("sk-test", "gpt-4o-mini", upstream.URL))
	if err != nil {
		t.Fatalf("client: %v", err)
	}
	client.http.Timeout = 10 * time.Millisecond
	if _, err := client.ChatCompletion(context.Background(), []Message{{Role: "user", Content: "x"}}, 32); asAIError(t, err).Code != CodeInvalidDraftResponse {
		t.Fatalf("timeout must be %s", CodeInvalidDraftResponse)
	}
}

func TestParseJSONObjectRejectsSurroundingProse(t *testing.T) {
	fence := strings.Repeat("\x60", 3)
	fenced := fence + "json\n" + jsonText(t, map[string]any{"a": 1}) + "\n" + fence + "\n"
	parsed, err := ParseJSONObject(fenced)
	if err != nil || parsed["a"] != float64(1) {
		t.Fatalf("fenced JSON must parse, got %v %v", parsed, err)
	}
	rejected := []string{"not json", "prose " + jsonText(t, map[string]any{"a": 1}), "[1,2]", "\"text\"", "", "null"}
	for _, content := range rejected {
		if _, err := ParseJSONObject(content); asAIError(t, err).Code != CodeInvalidDraftResponse {
			t.Fatalf("content %q must be rejected", content)
		}
	}
}

func TestValidateRefinementSuggestionsMatchesPythonRules(t *testing.T) {
	valid := map[string]any{"suggestions": map[string]any{
		"title":                   map[string]any{"value": "新标题", "certainty": "fact", "reason": "原文"},
		"clarification_questions": map[string]any{"value": []any{}, "certainty": "question", "reason": "x"},
	}}
	if err := ValidateRefinementSuggestions(valid); err != nil {
		t.Fatalf("valid suggestions rejected: %v", err)
	}
	invalid := map[string]map[string]any{
		"empty": {"suggestions": map[string]any{}},
		"unknown field": {"suggestions": map[string]any{
			"priority": map[string]any{"value": "high", "certainty": "fact"},
		}},
		"missing value": {"suggestions": map[string]any{
			"title": map[string]any{"certainty": "fact"},
		}},
		"bad certainty": {"suggestions": map[string]any{
			"title": map[string]any{"value": "x", "certainty": "guess"},
		}},
		"non string value": {"suggestions": map[string]any{
			"title": map[string]any{"value": 5, "certainty": "fact"},
		}},
	}
	for name, payload := range invalid {
		t.Run(name, func(t *testing.T) {
			if err := ValidateRefinementSuggestions(payload); asAIError(t, err).Code != CodeInvalidDraftResponse {
				t.Fatalf("expected %s", CodeInvalidDraftResponse)
			}
		})
	}
}

func TestEstimatePromptAndReserveTokens(t *testing.T) {
	messages := []Message{{Role: "user", Content: strings.Repeat("a", 30)}}
	if got := EstimatePromptTokens(messages); got != 12 {
		t.Fatalf("expected ceil(30/3*1.2)=12, got %d", got)
	}
	if got := ReserveTokens(messages, 4096); got != 12+4096 {
		t.Fatalf("expected prompt+max output, got %d", got)
	}
	if got := ReserveTokens(messages, 0); got != 13 {
		t.Fatalf("a zero max_tokens still reserves one output token, got %d", got)
	}
}

func TestPlanReservationTokenCeiling(t *testing.T) {
	limit := int64(1)
	messages := []Message{{Role: "user", Content: strings.Repeat("a", 30)}}
	reservation, err := PlanReservation(BudgetSnapshot{TokenLimit: &limit}, messages, 4096, "gpt-4o-mini")
	if reservation != nil {
		t.Fatalf("a rejected call must not reserve, got %+v", reservation)
	}
	aiErr := asAIError(t, err)
	if aiErr.Code != CodeBudgetExceeded || aiErr.StatusCode() != http.StatusTooManyRequests {
		t.Fatalf("expected %s/429, got %s/%d", CodeBudgetExceeded, aiErr.Code, aiErr.StatusCode())
	}
	if aiErr.Fields["budget"] != "tokens" || aiErr.Fields["limit"] != limit || aiErr.Fields["used"] != int64(0) {
		t.Fatalf("unexpected budget fields: %v", aiErr.Fields)
	}
}

func TestPlanReservationUSDOnlyNeedsKnownPricing(t *testing.T) {
	usd := 10.0
	unknown := BudgetSnapshot{USDLimit: &usd, CostUnknown: true}
	if _, err := PlanReservation(unknown, []Message{{Role: "user", Content: "x"}}, 4096, "gpt-4o-mini"); asAIError(t, err).Code != CodeBudgetRequiresKnownPricing {
		t.Fatalf("unknown history must need known pricing, got %v", err)
	}
	// A model outside the catalog has no estimated cost, so a USD-only
	// ceiling cannot be enforced either.
	known := 0.0
	if _, err := PlanReservation(BudgetSnapshot{USDLimit: &usd, UsedCostUSD: &known}, []Message{{Role: "user", Content: "x"}}, 4096, "mystery-model"); asAIError(t, err).Code != CodeBudgetRequiresKnownPricing {
		t.Fatalf("unknown model must need known pricing, got %v", err)
	}
}

func TestPlanReservationAllowsWithinBothCeilings(t *testing.T) {
	tokens := int64(1_000_000)
	usd := 10.0
	used := 0.5
	reservation, err := PlanReservation(
		BudgetSnapshot{TokenLimit: &tokens, USDLimit: &usd, UsedCostUSD: &used},
		[]Message{{Role: "user", Content: "完善这个需求"}}, 4096, "gpt-4o-mini",
	)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if reservation == nil || reservation.Tokens <= 4096 {
		t.Fatalf("expected a reservation including the output ceiling, got %+v", reservation)
	}
	if reservation.CostUSD == nil || *reservation.CostUSD <= 0 {
		t.Fatalf("expected an estimated cost for a priced model, got %+v", reservation.CostUSD)
	}
	// No ceiling configured means no reservation row at all.
	if none, err := PlanReservation(BudgetSnapshot{}, []Message{{Role: "user", Content: "x"}}, 4096, "gpt-4o-mini"); none != nil || err != nil {
		t.Fatalf("expected no reservation, got %+v %v", none, err)
	}
}

func TestChatTextDoesNotForceJSON(t *testing.T) {
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var body map[string]any
		if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
			t.Fatal(err)
		}
		if _, present := body["response_format"]; present {
			t.Errorf("prose request must not force structured JSON: %v", body)
		}
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(completionBody(t, "length", "中文分析文本")))
	}))
	defer upstream.Close()
	client, err := NewClient(openAISettings("sk-test", "gpt-4o-mini", upstream.URL))
	if err != nil {
		t.Fatal(err)
	}
	answer, err := client.ChatText(context.Background(), []Message{{Role: "user", Content: "给出分析"}}, 100)
	if err != nil || answer.Content != "中文分析文本" {
		t.Fatalf("prose: %+v %v", answer, err)
	}
}
