package ai

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"regexp"
	"strings"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/config"
)

type nativeClient struct {
	provider, endpoint, model, key string
	http                           *http.Client
}

var geminiModel = regexp.MustCompile(`^[A-Za-z0-9._-]+$`)

func newNativeClient(settings config.AISettings) (*nativeClient, error) {
	provider := strings.ToLower(strings.TrimSpace(settings.DefaultProvider))
	block := settings.Providers[provider]
	model := strings.TrimSpace(block.Model)
	key := strings.TrimSpace(block.APIKey)
	if model == "" || key == "" {
		return nil, &Error{Code: CodeNotConfigured, Message: "AI model and API key are required"}
	}
	base := strings.TrimSpace(block.APIBase)
	suffix := "/messages"
	if provider == "google" {
		id := strings.TrimPrefix(model, "models/")
		if !geminiModel.MatchString(id) {
			return nil, &Error{Code: CodeNotConfigured, Message: "Invalid Gemini model identifier"}
		}
		suffix = "/models/" + id + ":generateContent"
		if base == "" {
			base = "https://generativelanguage.googleapis.com/v1beta"
		}
	} else if base == "" {
		base = "https://api.anthropic.com/v1"
	}
	endpoint, err := url.Parse(base)
	if err != nil || endpoint.Host == "" || (endpoint.Scheme != "https" && endpoint.Scheme != "http") || endpoint.RawQuery != "" || endpoint.Fragment != "" || endpoint.User != nil {
		return nil, &Error{Code: CodeNotConfigured, Message: "Invalid AI API base URL"}
	}
	timeout := time.Duration(settings.DraftTimeoutSeconds) * time.Second
	if timeout <= 0 {
		timeout = 60 * time.Second
	}
	return &nativeClient{provider: provider, endpoint: strings.TrimRight(base, "/") + suffix, model: model, key: key, http: &http.Client{
		Timeout:       timeout,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}}, nil
}

// Model returns the configured upstream model.
func (c *nativeClient) Model() string { return c.model }

// ChatCompletion requests structured output and rejects truncated responses.
func (c *nativeClient) ChatCompletion(ctx context.Context, messages []Message, maxTokens int) (Completion, error) {
	return c.complete(ctx, messages, maxTokens, true)
}

// ChatText requests plain text from the configured upstream model.
func (c *nativeClient) ChatText(ctx context.Context, messages []Message, maxTokens int) (Completion, error) {
	return c.complete(ctx, messages, maxTokens, false)
}

type textPart struct {
	Type string `json:"type,omitempty"`
	Text string `json:"text"`
}

type geminiMessage struct {
	Role  string     `json:"role,omitempty"`
	Parts []textPart `json:"parts"`
}

// complete validates conversation roles and bounds the upstream response before decoding it.
func (c *nativeClient) complete(ctx context.Context, messages []Message, maxTokens int, structured bool) (Completion, error) {
	if maxTokens <= 0 {
		maxTokens = 4096
	}
	var system []string
	conversation := make([]Message, 0, len(messages))
	for _, message := range messages {
		switch message.Role {
		case "system", "developer":
			system = append(system, message.Content)
		case "user", "assistant":
			conversation = append(conversation, message)
		default:
			return failed("unsupported message role")
		}
	}
	if len(conversation) == 0 {
		return failed("conversation is empty")
	}
	body := c.requestBody(system, conversation, maxTokens, structured)
	payload, err := json.Marshal(body)
	if err != nil {
		return failed("cannot encode request")
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, c.endpoint, bytes.NewReader(payload))
	if err != nil {
		return failed("cannot create request")
	}
	req.Header.Set("Content-Type", "application/json")
	if c.provider == "anthropic" {
		req.Header.Set("x-api-key", c.key)
		req.Header.Set("anthropic-version", "2023-06-01")
	} else {
		req.Header.Set("x-goog-api-key", c.key)
	}
	res, err := c.http.Do(req)
	if err != nil {
		return failed("upstream request failed")
	}
	defer res.Body.Close()
	if res.StatusCode < 200 || res.StatusCode >= 300 {
		return failed(fmt.Sprintf("upstream status %d", res.StatusCode))
	}
	const maxResponse = 1 << 20
	data, err := io.ReadAll(io.LimitReader(res.Body, maxResponse+1))
	if err != nil || len(data) > maxResponse {
		return failed("cannot read upstream response")
	}
	var result Completion
	var truncated bool
	if c.provider == "anthropic" {
		result, truncated, err = parseAnthropic(data)
	} else {
		result, truncated, err = parseGemini(data)
	}
	if err != nil {
		return failed("invalid upstream response")
	}
	if structured && truncated {
		return Completion{}, &Error{Code: CodeTruncatedResponse, Message: "输出预算不足，未采用部分结果。"}
	}
	if strings.TrimSpace(result.Content) == "" {
		return failed("upstream response has no text")
	}
	if result.Usage.RequestID == "" {
		result.Usage.RequestID = res.Header.Get("request-id")
	}
	return result, nil
}

func parseAnthropic(data []byte) (Completion, bool, error) {
	var envelope struct {
		ID         string     `json:"id"`
		StopReason string     `json:"stop_reason"`
		Content    []textPart `json:"content"`
		Usage      struct {
			Input  *int `json:"input_tokens"`
			Output *int `json:"output_tokens"`
		} `json:"usage"`
	}
	if err := json.Unmarshal(data, &envelope); err != nil {
		return Completion{}, false, err
	}
	var text strings.Builder
	for _, part := range envelope.Content {
		if part.Type == "text" {
			text.WriteString(part.Text)
		}
	}
	usage := Usage{RequestID: envelope.ID, PromptTokens: envelope.Usage.Input, CompletionTokens: envelope.Usage.Output}
	if usage.PromptTokens != nil && usage.CompletionTokens != nil {
		total := *usage.PromptTokens + *usage.CompletionTokens
		usage.TotalTokens = &total
	}
	return Completion{Content: text.String(), Usage: usage}, envelope.StopReason == "max_tokens", nil
}

func parseGemini(data []byte) (Completion, bool, error) {
	var envelope struct {
		ID         string `json:"responseId"`
		Candidates []struct {
			FinishReason string `json:"finishReason"`
			Content      struct {
				Parts []struct {
					Text    string `json:"text"`
					Thought bool   `json:"thought"`
				} `json:"parts"`
			} `json:"content"`
		} `json:"candidates"`
		Usage struct {
			Input  *int `json:"promptTokenCount"`
			Output *int `json:"candidatesTokenCount"`
			Total  *int `json:"totalTokenCount"`
		} `json:"usageMetadata"`
	}
	if err := json.Unmarshal(data, &envelope); err != nil {
		return Completion{}, false, err
	}
	if len(envelope.Candidates) == 0 {
		return Completion{}, false, fmt.Errorf("missing Gemini candidate")
	}
	candidate := envelope.Candidates[0]
	if candidate.FinishReason != "STOP" && candidate.FinishReason != "MAX_TOKENS" {
		return Completion{}, false, fmt.Errorf("Gemini candidate did not complete")
	}
	var text strings.Builder
	for _, part := range candidate.Content.Parts {
		if !part.Thought {
			text.WriteString(part.Text)
		}
	}
	usage := Usage{RequestID: envelope.ID, PromptTokens: envelope.Usage.Input, CompletionTokens: envelope.Usage.Output, TotalTokens: envelope.Usage.Total}
	return Completion{Content: text.String(), Usage: usage}, candidate.FinishReason == "MAX_TOKENS", nil
}

func failed(message string) (Completion, error) {
	return Completion{}, &Error{Code: CodeInvalidDraftResponse, Message: message}
}

func (c *nativeClient) requestBody(system []string, conversation []Message, maxTokens int, structured bool) map[string]any {
	var body map[string]any
	if c.provider == "anthropic" {
		body = map[string]any{"model": c.model, "messages": conversation, "max_tokens": maxTokens, "temperature": 0.7}
		if structured {
			system = append(system, "Return a single JSON object without surrounding prose.")
		}
		if len(system) > 0 {
			body["system"] = strings.Join(system, "\n\n")
		}
	} else {
		contents := make([]geminiMessage, 0, len(conversation))
		for _, message := range conversation {
			role := message.Role
			if role == "assistant" {
				role = "model"
			}
			contents = append(contents, geminiMessage{Role: role, Parts: []textPart{{Text: message.Content}}})
		}
		generation := map[string]any{"maxOutputTokens": maxTokens, "temperature": 0.7}
		if structured {
			generation["responseMimeType"] = "application/json"
		}
		body = map[string]any{"contents": contents, "generationConfig": generation}
		if len(system) > 0 {
			body["systemInstruction"] = geminiMessage{Parts: []textPart{{Text: strings.Join(system, "\n\n")}}}
		}
	}
	return body
}
