// Package ai implements the minimal real AI provider call chain the Go
// service needs for AI draft endpoints (product design §5.2): settings
// resolution, one non-streaming chat completion, response validation and the
// budget arithmetic Python performs in backend/app/ai/budget.py.
//
// The stub answer path is test-only and lives outside this package; a stub
// request never reaches this client.
package ai

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"math"
	"net/http"
	"regexp"
	"strings"
	"sync"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/config"
)

// Error codes carry the JSON "code" the Python service returns, so the two
// implementations cannot drift apart on identifiers.
const (
	CodeNotConfigured              = "ai_not_configured"
	CodeFeatureDisabled            = "ai_feature_disabled"
	CodeInvalidDraftResponse       = "ai_invalid_draft_response"
	CodeInvalidScheduleResponse    = "ai_invalid_schedule_response"
	CodeTruncatedResponse          = "ai_truncated_response"
	CodeBudgetExceeded             = "ai_budget_exceeded"
	CodeBudgetRequiresKnownPricing = "ai_budget_requires_known_pricing"
)

const (
	defaultMaxTokens     = 4096
	defaultDraftTimeout  = 60 * time.Second
	openAICompatibleBase = "https://api.openai.com/v1"
	maxCompletionBytes   = 1 << 20
)

// Error is a client-facing AI failure. Fields are extra body members the
// Python service adds for budget errors (budget/limit/used).
type Error struct {
	Code    string
	Message string
	Fields  map[string]any
}

// Error returns the failure code and its public message, when present.
func (e *Error) Error() string {
	if e.Message == "" {
		return e.Code
	}
	return e.Code + ": " + e.Message
}

// StatusCode is the HTTP status Python returns for the same code today:
// the budget failures raise HTTP 429 in backend/app/ai/budget.py, the not
// configured guard 503 in app/main.py, and the draft failures 502.
func (e *Error) StatusCode() int {
	switch e.Code {
	case CodeNotConfigured:
		return http.StatusServiceUnavailable
	case CodeFeatureDisabled:
		return http.StatusForbidden
	case CodeBudgetExceeded, CodeBudgetRequiresKnownPricing:
		return http.StatusTooManyRequests
	default:
		return http.StatusBadGateway
	}
}

// Message is one chat message forwarded to the upstream provider.
type Message struct {
	Role    string `json:"role"`
	Content string `json:"content"`
}

// Usage is the minimal usage set this port collects (design §5.2: token
// totals only; no per-kind, cache or embedding fields).
type Usage struct {
	PromptTokens     *int
	CompletionTokens *int
	TotalTokens      *int
	RequestID        string
}

// Completion is one parsed provider answer.
type Completion struct {
	Content string
	Usage   Usage
}

// Client implements the configured provider protocol without stub output.
type Client struct {
	native   *nativeClient
	provider string
	model    string
	apiBase  string
	apiKey   string
	http     *http.Client
}

// NewClient resolves the configured provider. A missing key or model is a
// 503 ai_not_configured failure: the caller must not write a draft row.
func NewClient(settings config.AISettings) (*Client, error) {
	ApplyPricingSettings(settings)
	if settings.StubResponses {
		// Fail closed: stub mode must never produce a real upstream call.
		return nil, &Error{
			Code:    CodeNotConfigured,
			Message: "stub responses are enabled; the real provider client is not available",
		}
	}
	provider := strings.ToLower(strings.TrimSpace(settings.DefaultProvider))
	if provider == "" {
		provider = "openai"
	}
	block, known := settings.Providers[provider]
	if !known {
		return nil, notConfigured(fmt.Sprintf("unknown AI provider %q", provider))
	}
	if provider == "anthropic" || provider == "google" {
		native, err := newNativeClient(settings)
		if err != nil {
			return nil, err
		}
		return &Client{provider: provider, model: native.model, native: native}, nil
	}
	if provider != "openai" && provider != "local" {
		return nil, notConfigured(fmt.Sprintf("AI provider %q is not implemented by the Go minimal path", provider))
	}
	model := strings.TrimSpace(block.Model)
	if model == "" {
		return nil, notConfigured("AI model is not configured")
	}
	if provider == "openai" {
		if strings.TrimSpace(block.APIKey) == "" {
			return nil, notConfigured("AI API key is not configured")
		}
	}
	apiBase := strings.TrimSpace(block.APIBase)
	if apiBase == "" {
		if provider != "openai" {
			return nil, notConfigured("AI API base is not configured")
		}
		apiBase = openAICompatibleBase
	}
	timeout := time.Duration(settings.DraftTimeoutSeconds) * time.Second
	if timeout <= 0 {
		timeout = defaultDraftTimeout
	}
	return &Client{
		provider: provider,
		model:    model,
		apiBase:  apiBase,
		apiKey:   strings.TrimSpace(block.APIKey),
		http:     &http.Client{Timeout: timeout},
	}, nil
}

// Model reports the model name the client sends to the provider.
func (c *Client) Model() string { return c.model }

type completionEnvelope struct {
	ID      string `json:"id"`
	Choices []struct {
		FinishReason string `json:"finish_reason"`
		Message      struct {
			Content string `json:"content"`
		} `json:"message"`
	} `json:"choices"`
	Usage struct {
		PromptTokens     *int `json:"prompt_tokens"`
		CompletionTokens *int `json:"completion_tokens"`
		TotalTokens      *int `json:"total_tokens"`
	} `json:"usage"`
}

// ChatCompletion sends one non-streaming JSON-mode completion. Any upstream or
// shape failure becomes ai_invalid_draft_response, so no partial result is
// ever stored as a draft.
func (c *Client) ChatCompletion(ctx context.Context, messages []Message, maxTokens int) (Completion, error) {
	return c.chatCompletion(ctx, messages, maxTokens, true)
}

// ChatText requests ordinary prose without the structured draft response format.
func (c *Client) ChatText(ctx context.Context, messages []Message, maxTokens int) (Completion, error) {
	return c.chatCompletion(ctx, messages, maxTokens, false)
}

// chatCompletion sends a structured or plain-text request through the selected provider and translates upstream failures.
func (c *Client) chatCompletion(ctx context.Context, messages []Message, maxTokens int, structured bool) (Completion, error) {
	if c.native != nil {
		return c.native.complete(ctx, messages, maxTokens, structured)
	}
	if maxTokens <= 0 {
		maxTokens = defaultMaxTokens
	}
	requestBody := map[string]any{
		"model":       c.model,
		"messages":    messages,
		"temperature": 0.7,
		"max_tokens":  maxTokens,
		"stream":      false,
	}
	if structured {
		requestBody["response_format"] = map[string]string{"type": "json_object"}
	}
	body, err := json.Marshal(requestBody)
	if err != nil {
		return Completion{}, upstreamFailure(err)
	}
	request, err := http.NewRequestWithContext(
		ctx, http.MethodPost, strings.TrimRight(c.apiBase, "/")+"/chat/completions", bytes.NewReader(body),
	)
	if err != nil {
		return Completion{}, upstreamFailure(err)
	}
	request.Header.Set("Content-Type", "application/json")
	if c.apiKey != "" {
		request.Header.Set("Authorization", "Bearer "+c.apiKey)
	}
	response, err := c.http.Do(request)
	if err != nil {
		return Completion{}, upstreamFailure(err)
	}
	defer func() { _ = response.Body.Close() }()
	payload, err := io.ReadAll(io.LimitReader(response.Body, maxCompletionBytes))
	if err != nil {
		return Completion{}, upstreamFailure(err)
	}
	if response.StatusCode < 200 || response.StatusCode > 299 {
		return Completion{}, upstreamFailure(fmt.Errorf("upstream status %d", response.StatusCode))
	}
	var envelope completionEnvelope
	if err := json.Unmarshal(payload, &envelope); err != nil {
		return Completion{}, upstreamFailure(err)
	}
	if len(envelope.Choices) == 0 {
		return Completion{}, upstreamFailure(fmt.Errorf("upstream completion has no choices"))
	}
	if structured && envelope.Choices[0].FinishReason == "length" {
		return Completion{}, &Error{
			Code:    CodeTruncatedResponse,
			Message: "输出预算不足，未采用部分结果；原始输入保留。",
		}
	}
	content := envelope.Choices[0].Message.Content
	if strings.TrimSpace(content) == "" {
		return Completion{}, upstreamFailure(fmt.Errorf("upstream completion has empty content"))
	}
	return Completion{
		Content: content,
		Usage: Usage{
			PromptTokens:     envelope.Usage.PromptTokens,
			CompletionTokens: envelope.Usage.CompletionTokens,
			TotalTokens:      envelope.Usage.TotalTokens,
			RequestID:        envelope.ID,
		},
	}, nil
}

var fencedJSON = regexp.MustCompile("(?s)^\\s*\x60\x60\x60(?:json)?\\s*\n(.*?)\n\\s*\x60\x60\x60\\s*$")

// ParseJSONObject accepts a complete JSON code block or bare JSON, mirroring
// Python's BaseAIService._parse_json: surrounding prose is never accepted.
func ParseJSONObject(content string) (map[string]any, error) {
	trimmed := content
	if match := fencedJSON.FindStringSubmatch(content); match != nil {
		trimmed = match[1]
	}
	var parsed map[string]any
	if err := json.Unmarshal([]byte(trimmed), &parsed); err != nil {
		return nil, invalidDraftResponse()
	}
	if parsed == nil {
		return nil, invalidDraftResponse()
	}
	return parsed, nil
}

// InvalidScheduleResponse is the schedule-specific 502 code Python returns.
func InvalidScheduleResponse() error {
	return &Error{
		Code:    CodeInvalidScheduleResponse,
		Message: "上游 AI 未返回结构化排期建议，未保存草稿；原始输入已保留，请重试。",
	}
}

// refinementFields are the fields a requirement refinement may suggest
// (backend/app/work_items/ai_requirement_drafts.py:_REFINEMENT_FIELDS).
var refinementFields = map[string]bool{
	"title":                   true,
	"description":             true,
	"acceptance_criteria":     true,
	"risk":                    true,
	"execution_constraints":   true,
	"clarification_questions": true,
}

var refinementCertainties = map[string]bool{
	"fact":       true,
	"assumption": true,
	"question":   true,
}

// ValidateRefinementSuggestions applies the same field, value and certainty
// rules the Python draft writer applies before it stores a draft.
func ValidateRefinementSuggestions(payload map[string]any) error {
	suggestions, ok := payload["suggestions"].(map[string]any)
	if !ok || len(suggestions) == 0 {
		return invalidDraftResponse()
	}
	return validateRefinementEntries(suggestions)
}

// ValidateRefinementReview checks a human review, which may keep zero fields.
func ValidateRefinementReview(suggestions map[string]any) error {
	return validateRefinementEntries(suggestions)
}

func validateRefinementEntries(suggestions map[string]any) error {
	for field, raw := range suggestions {
		if !refinementFields[field] {
			return invalidDraftResponse()
		}
		candidate, ok := raw.(map[string]any)
		if !ok {
			return invalidDraftResponse()
		}
		value, hasValue := candidate["value"]
		if !hasValue {
			return invalidDraftResponse()
		}
		certainty, _ := candidate["certainty"].(string)
		if !refinementCertainties[certainty] {
			return invalidDraftResponse()
		}
		if field == "clarification_questions" || value == nil {
			continue
		}
		if _, isText := value.(string); !isText {
			return invalidDraftResponse()
		}
	}
	return nil
}

// EstimatePromptTokens is Python's conservative prompt estimate: characters
// over three, with a 20% margin for mixed scripts.
func EstimatePromptTokens(messages []Message) int {
	chars := 0
	for _, message := range messages {
		chars += len(message.Content)
	}
	return int(math.Ceil(float64(chars) / 3 * 1.2))
}

// ReserveTokens is the reservation ceiling for one call.
func ReserveTokens(messages []Message, maxTokens int) int {
	if maxTokens < 1 {
		maxTokens = 1
	}
	return EstimatePromptTokens(messages) + maxTokens
}

// pricingRow mirrors one entry of backend/app/ai/pricing.py.
type pricingRow struct {
	match      string
	inputPerM  float64
	outputPerM float64
}

// PricingRule is an explicit, operator-configured model price (USD per million
// tokens). It is matched against the full model name, case-insensitively and
// trimmed, and takes precedence over the built-in catalog. Rates are never
// invented: a model with no rule and no catalog match stays unpriced.
type PricingRule struct {
	Model      string
	InputPerM  float64
	OutputPerM float64
}

// pricingCatalog keeps Python's order: the first substring match wins, so
// "gpt-4o-mini" is priced by "gpt-4o" exactly as in Python. Python stays the
// source of truth for these numbers.
var pricingCatalog = []pricingRow{
	{"claude-3-5-sonnet", 3.00, 15.00},
	{"claude-3-haiku", 0.25, 1.25},
	{"gpt-4o", 2.50, 10.00},
	{"gpt-4o-mini", 0.15, 0.60},
}

var (
	pricingMu        sync.RWMutex
	pricingOverrides []pricingRow
)

// SetPricingOverrides replaces the explicit price mapping. Only positive
// finite rates for non-empty model names are kept; anything else is dropped so
// a bad rule can never price a model as free.
func SetPricingOverrides(rules []PricingRule) {
	rows := make([]pricingRow, 0, len(rules))
	for _, rule := range rules {
		model := strings.ToLower(strings.TrimSpace(rule.Model))
		if model == "" || math.IsNaN(rule.InputPerM) || math.IsInf(rule.InputPerM, 0) ||
			math.IsNaN(rule.OutputPerM) || math.IsInf(rule.OutputPerM, 0) ||
			rule.InputPerM <= 0 || rule.OutputPerM <= 0 {
			continue
		}
		rows = append(rows, pricingRow{match: model, inputPerM: rule.InputPerM, outputPerM: rule.OutputPerM})
	}
	pricingMu.Lock()
	pricingOverrides = rows
	pricingMu.Unlock()
}

// ApplyPricingSettings maps the configured explicit prices into the pricing
// lookup. Callers pass the same AISettings they build clients from, so the
// effective prices always match the active configuration.
func ApplyPricingSettings(settings config.AISettings) {
	rules := make([]PricingRule, 0, len(settings.Pricing))
	for _, rule := range settings.Pricing {
		rules = append(rules, PricingRule{Model: rule.Model, InputPerM: rule.InputPerM, OutputPerM: rule.OutputPerM})
	}
	SetPricingOverrides(rules)
}

// lookupPricing resolves one model name to a price row and its source
// ("configured" for explicit rules, "catalog" for the built-in list).
func lookupPricing(model string) (pricingRow, string, bool) {
	normalized := strings.ToLower(strings.TrimSpace(model))
	if normalized == "" {
		return pricingRow{}, "", false
	}
	pricingMu.RLock()
	overrides := pricingOverrides
	pricingMu.RUnlock()
	for index := range overrides {
		if overrides[index].match == normalized {
			return overrides[index], "configured", true
		}
	}
	for index := range pricingCatalog {
		if strings.Contains(normalized, pricingCatalog[index].match) {
			return pricingCatalog[index], "catalog", true
		}
	}
	return pricingRow{}, "", false
}

// PricingKnown reports whether a model has an explicit or catalog price and
// where that price came from. An unknown model returns false.
func PricingKnown(model string) (bool, string) {
	_, source, known := lookupPricing(model)
	return known, source
}

// EstimateCostUSD reports a reservation cost only when the model's price is
// known; an unknown model has no estimated cost in Python either.
func EstimateCostUSD(model string, promptTokens, completionTokens int) (float64, bool) {
	pricing, _, known := lookupPricing(model)
	if !known {
		return 0, false
	}
	prompt := float64(promptTokens) / 1_000_000 * pricing.inputPerM
	completion := float64(completionTokens) / 1_000_000 * pricing.outputPerM
	return prompt + completion, true
}

// BudgetSnapshot is one project's month-to-date budget state, assembled by the
// caller from ai_usage_records and ai_budget_reservations exactly as Python's
// _usage_totals does. UsedCostUSD is nil when any contributing row is unpriced.
type BudgetSnapshot struct {
	TokenLimit  *int64
	USDLimit    *float64
	UsedTokens  int64
	UsedCostUSD *float64
	CostUnknown bool
}

// Reservation is what the caller persists as one ai_budget_reservations row.
type Reservation struct {
	Tokens  int
	CostUSD *float64
}

// PlanReservation decides whether the call may run and what to reserve. It
// returns (nil, nil) when the project sets no budget. The checks and their
// order mirror Python's reserve_ai_budget.
func PlanReservation(limits BudgetSnapshot, messages []Message, maxTokens int, model string) (*Reservation, error) {
	if limits.TokenLimit == nil && limits.USDLimit == nil {
		return nil, nil
	}
	if maxTokens < 1 {
		maxTokens = 1
	}
	estimated, priced := EstimateCostUSD(model, EstimatePromptTokens(messages), maxTokens)
	var estimatedCost *float64
	if priced {
		estimatedCost = &estimated
	}
	// A USD-only ceiling cannot treat unknown pricing or history as free.
	if limits.USDLimit != nil && limits.TokenLimit == nil &&
		(limits.CostUnknown || limits.UsedCostUSD == nil || estimatedCost == nil) {
		return nil, &Error{
			Code:    CodeBudgetRequiresKnownPricing,
			Message: "当前价格或历史费用未知，请设置月度 token 上限",
		}
	}
	reserveTokens := ReserveTokens(messages, maxTokens)
	if limits.TokenLimit != nil && limits.UsedTokens+int64(reserveTokens) > *limits.TokenLimit {
		return nil, &Error{
			Code:    CodeBudgetExceeded,
			Message: "本月 AI token 预算不足",
			Fields: map[string]any{
				"budget": "tokens",
				"limit":  *limits.TokenLimit,
				"used":   limits.UsedTokens,
			},
		}
	}
	if limits.USDLimit != nil && !limits.CostUnknown && limits.UsedCostUSD != nil && estimatedCost != nil {
		if *limits.UsedCostUSD+*estimatedCost > *limits.USDLimit {
			return nil, &Error{
				Code:    CodeBudgetExceeded,
				Message: "本月 AI 费用预算不足",
				Fields: map[string]any{
					"budget": "usd",
					"limit":  *limits.USDLimit,
					"used":   *limits.UsedCostUSD,
				},
			}
		}
	}
	return &Reservation{Tokens: reserveTokens, CostUSD: estimatedCost}, nil
}

func notConfigured(message string) error {
	return &Error{Code: CodeNotConfigured, Message: message}
}

func invalidDraftResponse() error {
	return &Error{
		Code:    CodeInvalidDraftResponse,
		Message: "上游 AI 未返回合法草稿，结果已拒绝；原始输入已保留，请重试。",
	}
}

// upstreamFailure keeps the cause out of the response body: the audit shows a
// code, never the provider payload.
func upstreamFailure(cause error) error {
	return &Error{
		Code:    CodeInvalidDraftResponse,
		Message: fmt.Sprintf("上游 AI 调用失败，结果已拒绝；原始输入已保留，请重试。（%s）", cause.Error()),
	}
}
