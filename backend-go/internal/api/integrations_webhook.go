package api

import (
	"bytes"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
	"unicode/utf8"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// integrationWebhook checks provider input and delegates delivery admission after validating the integration and event.
func (s *Server) integrationWebhook(w http.ResponseWriter, r *http.Request) {
	id, ok := projectCRUDPath(w, r, "integration_id")
	if !ok {
		return
	}
	ctx := r.Context()
	integration, err := s.store.IntegrationWebhook(ctx, id)
	if err != nil {
		s.integrationError(w, err)
		return
	}
	if !integration.Enabled {
		writeDetail(w, 400, "集成已禁用", nil)
		return
	}
	if !hmac.Equal([]byte(integration.Token), []byte(r.PathValue("token"))) {
		writeDetail(w, 403, "Webhook token 验证失败", nil)
		return
	}
	const maximum = 1 << 20
	body, err := io.ReadAll(io.LimitReader(r.Body, maximum+1))
	if len(body) > maximum || r.ContentLength > maximum {
		writeDetail(w, 413, "Webhook payload 超出大小限制", nil)
		return
	}
	if err != nil {
		writeDetail(w, 400, "Webhook payload 必须为 JSON", nil)
		return
	}
	var config map[string]any
	if integration.Config != nil && *integration.Config != "" {
		if json.Unmarshal([]byte(*integration.Config), &config) != nil || config == nil {
			writeDetail(w, 403, "Webhook 签名验证失败", nil)
			return
		}
	}
	if !checkIntegrationSignature(integration.Platform, config["webhook_secret"], body, r.Header) {
		writeDetail(w, 403, "Webhook 签名验证失败", nil)
		return
	}
	var value any
	decoder := json.NewDecoder(bytes.NewReader(body))
	decoder.UseNumber()
	if !utf8.Valid(body) || !json.Valid(body) || decoder.Decode(&value) != nil {
		writeDetail(w, 400, "Webhook payload 必须为 JSON", nil)
		return
	}
	payload, ok := value.(map[string]any)
	if !ok {
		writeDetail(w, 400, "Webhook payload 必须为 JSON object", nil)
		return
	}
	if !integrationRepositoryMatches(config, payload) {
		writeDetail(w, 403, "Webhook repository 不匹配集成配置", nil)
		return
	}
	delivery := firstIntegrationValue(r.Header.Get("X-GitHub-Delivery"), r.Header.Get("X-GitLab-Event-UUID"), r.Header.Get("X-Delivery-ID"), payload["delivery_id"], payload["event_id"], r.Header.Get("X-Request-ID"))
	if delivery == nil {
		writeDetail(w, 400, "缺少稳定的 webhook delivery ID", nil)
		return
	}
	deliveryID, ok := delivery.(string)
	if !ok || utf8.RuneCountInString(deliveryID) > 255 {
		writeDetail(w, 400, "Webhook delivery ID 无效", nil)
		return
	}
	event, _ := firstIntegrationValue(r.Header.Get("X-GitHub-Event"), r.Header.Get("X-GitLab-Event"), payload["object_kind"], payload["event_type"], "unknown").(string)
	chars := []rune(event)
	canonical := integrationCanonicalJSON(payload)
	hash := fmt.Sprintf("%x", sha256.Sum256(canonical))
	legacy := fmt.Sprintf("%x", sha256.Sum256(integrationLegacyJSON(canonical)))
	safe := integrationCanonicalJSON(redactIntegrationPayload(payload))
	status, duplicate, err := s.store.ReceiveIntegrationWebhook(ctx, id, integration.Platform, deliveryID, string(chars[:min(len(chars), 100)]), string(safe), hash, legacy)
	if err != nil {
		s.integrationError(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"status": "accepted", "delivery_id": deliveryID, "delivery_status": status, "processed": status == "processed", "duplicated": duplicate, "replayed": duplicate})
}

func checkIntegrationSignature(platform string, configured any, body []byte, headers http.Header) bool {
	if !integrationTruthy(configured) {
		return true
	}
	secret, ok := configured.(string)
	if !ok {
		return false
	}
	expected := "sha256=" + store.OutboundWebhookSignature(secret, body)
	header := "X-Webhook-Signature"
	switch platform {
	case "github":
		header = "X-Hub-Signature-256"
	case "gitlab":
		header = "X-Gitlab-Token"
		expected = secret
	}
	return hmac.Equal([]byte(expected), []byte(headers.Get(header)))
}

func firstIntegrationValue(values ...any) any {
	for _, value := range values {
		if integrationTruthy(value) {
			return value
		}
	}
	return nil
}

func normalizeIntegrationRepo(value any) string {
	text, _ := value.(string)
	text = strings.TrimSpace(text)
	if strings.HasPrefix(text, "git@") && strings.Contains(text, ":") {
		_, text, _ = strings.Cut(text, ":")
	} else if strings.Contains(text, "://") {
		parsed, err := url.Parse(text)
		if err != nil {
			return ""
		}
		text = parsed.EscapedPath()
	}
	text, _, _ = strings.Cut(text, "?")
	text, _, _ = strings.Cut(text, "#")
	return strings.TrimSuffix(strings.ToLower(strings.Trim(text, "/")), ".git")
}

func integrationRepositoryMatches(config, payload map[string]any) bool {
	configured := firstIntegrationValue(config["repo_url"], config["repository"])
	if obj, ok := configured.(map[string]any); ok {
		configured = firstIntegrationValue(obj["full_name"], obj["url"])
	}
	expected := normalizeIntegrationRepo(configured)
	if expected == "" {
		return true
	}
	for _, key := range []string{"repository", "project"} {
		obj, _ := payload[key].(map[string]any)
		for _, key := range []string{"full_name", "path_with_namespace", "name_with_owner", "url", "html_url", "clone_url", "git_http_url"} {
			if normalizeIntegrationRepo(obj[key]) == expected {
				return true
			}
		}
	}
	build, _ := payload["build"].(map[string]any)
	scm, _ := build["scm"].(map[string]any)
	return normalizeIntegrationRepo(scm["url"]) == expected
}

func integrationCanonicalJSON(value any) []byte {
	var out bytes.Buffer
	encoder := json.NewEncoder(&out)
	encoder.SetEscapeHTML(false)
	_ = encoder.Encode(value)
	return bytes.TrimSuffix(out.Bytes(), []byte{'\n'})
}

func integrationLegacyJSON(data []byte) []byte {
	var out bytes.Buffer
	quoted, escaped := false, false
	for _, b := range data {
		out.WriteByte(b)
		if quoted {
			if escaped {
				escaped = false
			} else if b == '\\' {
				escaped = true
			} else if b == '"' {
				quoted = false
			}
			continue
		}
		if b == '"' {
			quoted = true
		}
		if b == ':' || b == ',' {
			out.WriteByte(' ')
		}
	}
	return out.Bytes()
}

func redactIntegrationPayload(value any) any {
	switch v := value.(type) {
	case map[string]any:
		for key, field := range v {
			normalized := strings.ReplaceAll(strings.ToLower(key), "-", "_")
			redact := false
			for _, marker := range []string{"authorization", "token", "secret", "password", "api_key", "private_key"} {
				redact = redact || strings.Contains(normalized, marker)
			}
			if redact {
				v[key] = "[REDACTED]"
			} else {
				v[key] = redactIntegrationPayload(field)
			}
		}
	case []any:
		for i, entry := range v {
			v[i] = redactIntegrationPayload(entry)
		}
	}
	return value
}
