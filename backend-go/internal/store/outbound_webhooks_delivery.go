package store

import (
	"bytes"
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"io"
	"net/http"
	"slices"
	"strings"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/outboundhttp"
)

// OutboundWebhookSignature returns the hex HMAC-SHA256 of body under secret.
// It is sent in the X-Webhook-Signature header.
func OutboundWebhookSignature(secret string, body []byte) string {
	mac := hmac.New(sha256.New, []byte(secret))
	_, _ = mac.Write(body)
	return hex.EncodeToString(mac.Sum(nil))
}

// VerifyOutboundWebhookSignature reports whether signature matches body, using
// a constant-time comparison.
func VerifyOutboundWebhookSignature(secret string, body []byte, signature string) bool {
	return hmac.Equal([]byte(OutboundWebhookSignature(secret, body)), []byte(signature))
}

// OutboundWebhookResult is the outcome of one delivery attempt: success is a
// 2xx status, and ResponseBody holds the truncated body or the transport error.
type OutboundWebhookResult struct {
	Success      bool   `json:"success"`
	StatusCode   *int   `json:"status_code"`
	ResponseBody string `json:"response_body"`
}

// TryOutboundWebhook POSTs payload to target once and never returns an error:
// transport failures are reported in the result. Headers and the optional
// signature are added to the request. The response body is truncated to maxChars
// characters. It touches no database state.
func TryOutboundWebhook(ctx context.Context, client *http.Client, target, secret string, headers map[string]string, payload []byte, maxChars int) OutboundWebhookResult {
	result := OutboundWebhookResult{}
	request, err := http.NewRequestWithContext(ctx, http.MethodPost, target, bytes.NewReader(payload))
	if err != nil {
		result.ResponseBody = err.Error()
		return result
	}
	request.Header.Set("Content-Type", "application/json")
	for k, v := range headers {
		request.Header.Set(k, v)
	}
	if secret != "" {
		request.Header.Set("X-Webhook-Signature", OutboundWebhookSignature(secret, payload))
	}
	response, err := client.Do(request)
	if err != nil {
		result.ResponseBody = err.Error()
		return result
	}
	defer response.Body.Close()
	body, err := io.ReadAll(io.LimitReader(response.Body, int64(maxChars*4)))
	if err != nil {
		result.ResponseBody = err.Error()
		return result
	}
	chars := []rune(strings.ToValidUTF8(string(body), "�"))
	result.ResponseBody = string(chars[:min(len(chars), maxChars)])
	result.StatusCode = &response.StatusCode
	result.Success = response.StatusCode >= 200 && response.StatusCode < 300
	return result
}

// DeliverToProjectWebhooks sends payload for event to every enabled webhook of
// projectID whose event filter admits it, and returns one delivery log per
// webhook. It stops at the first storage or client error and returns the logs
// collected so far. Delivery runs outside any caller transaction.
func (s *Store) DeliverToProjectWebhooks(ctx context.Context, projectID, event string, payload map[string]any) ([]json.RawMessage, error) {
	targets, err := s.projectOutboundWebhookTargets(ctx, projectID)
	if err != nil {
		return nil, err
	}
	body, err := json.Marshal(payload)
	if err != nil {
		return nil, err
	}
	logs := make([]json.RawMessage, 0, len(targets))
	for _, target := range targets {
		if target.events != nil {
			var subscribed []string
			if json.Unmarshal([]byte(*target.events), &subscribed) == nil && subscribed != nil && !slices.Contains(subscribed, event) {
				continue
			}
		}
		log, err := s.deliverOutboundWebhook(ctx, target, event, body)
		if err != nil {
			return logs, err
		}
		logs = append(logs, log)
	}
	return logs, nil
}

func (s *Store) deliverOutboundWebhook(ctx context.Context, target outboundWebhookTarget, event string, body []byte) (json.RawMessage, error) {
	client, err := outboundhttp.Client(ctx, target.url)
	if err != nil {
		return nil, err
	}
	defer client.CloseIdleConnections()
	client.Timeout = 15 * time.Second
	var headers map[string]string
	if target.headers != nil {
		_ = json.Unmarshal([]byte(*target.headers), &headers)
	}
	secret := ""
	if target.secret != nil {
		secret = *target.secret
	}
	var result OutboundWebhookResult
	for attempt := 1; attempt <= 3; attempt++ {
		result = TryOutboundWebhook(ctx, client, target.url, secret, headers, body, 5000)
		if result.Success || attempt == 3 {
			return s.recordOutboundWebhookDelivery(ctx, target.id, event, string(body), result, attempt)
		}
		if err := ctx.Err(); err != nil {
			return nil, err
		}
	}
	panic("outbound webhook retry loop exited without a result")
}
