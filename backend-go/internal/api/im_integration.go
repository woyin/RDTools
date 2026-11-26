package api

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"strings"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/outboundhttp"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterIMIntegrationRoutes registers POST /api/v1/im-integration/{integration_id}/send for provider notifications.
func (s *Server) RegisterIMIntegrationRoutes(mux *http.ServeMux) {
	mux.HandleFunc("POST /api/v1/im-integration/{integration_id}/send", s.sendIMIntegrationNotification)
}

type imNotification struct {
	Title    *string  `json:"title"`
	Message  *string  `json:"message"`
	URL      string   `json:"url"`
	Mentions []string `json:"mentions"`
}

func (s *Server) sendIMIntegrationNotification(w http.ResponseWriter, r *http.Request) {
	user, ok := s.projectCRUDUser(w, r)
	if !ok {
		return
	}
	id, ok := projectCRUDPath(w, r, "integration_id")
	if !ok {
		return
	}
	var notification imNotification
	if err := json.NewDecoder(r.Body).Decode(&notification); err != nil {
		var mismatch *json.UnmarshalTypeError
		if errors.As(err, &mismatch) {
			writeFieldErrors(w, fieldError{Type: "string_type", Loc: bodyLoc(mismatch.Field), Msg: "Input should be a valid string"})
			return
		}
		writeFieldErrors(w, fieldError{Type: "model_attributes_type", Loc: []any{"body"}, Msg: "Input should be a valid dictionary or object to extract fields from"})
		return
	}
	var validation []fieldError
	if notification.Title == nil {
		validation = append(validation, missingField("body", "title"))
	}
	if notification.Message == nil {
		validation = append(validation, missingField("body", "message"))
	}
	if len(validation) != 0 {
		writeFieldErrors(w, validation...)
		return
	}
	destination, err := s.store.IMIntegrationDestination(r.Context(), principal(user), id)
	if errors.Is(err, store.ErrNotFound) {
		writeDetail(w, 404, "集成不存在", nil)
		return
	}
	if err != nil {
		s.projectCRUDError(w, err)
		return
	}
	if sendIMNotification(r.Context(), destination, notification) {
		writeJSON(w, 200, map[string]string{"status": "ok", "message": "通知发送成功"})
		return
	}
	writeJSON(w, 200, map[string]string{"status": "error", "message": "通知发送失败"})
}

func sendIMNotification(ctx context.Context, destination store.IMIntegrationDestination, notification imNotification) bool {
	target, payload := imMessagePayload(destination, notification, time.Now())
	if target == "" || payload == nil {
		return false
	}
	client, err := outboundhttp.Client(ctx, target)
	if err != nil {
		return false
	}
	defer client.CloseIdleConnections()
	data, err := json.Marshal(payload)
	if err != nil {
		return false
	}
	request, err := http.NewRequestWithContext(ctx, http.MethodPost, target, bytes.NewReader(data))
	if err != nil {
		return false
	}
	request.Header.Set("Content-Type", "application/json")
	response, err := client.Do(request)
	if err != nil {
		return false
	}
	defer response.Body.Close()
	return response.StatusCode == http.StatusOK
}

type imObject = map[string]any

func imMessagePayload(destination store.IMIntegrationDestination, n imNotification, now time.Time) (string, imObject) {
	title, message := *n.Title, *n.Message
	target := destination.WebhookURL
	switch destination.Platform {
	case "feishu":
		elements := []imObject{{"tag": "markdown", "content": message}}
		if n.URL != "" {
			elements = append(elements, imObject{"tag": "action", "actions": []imObject{{"tag": "button", "text": imObject{"tag": "plain_text", "content": "查看详情"}, "url": n.URL, "type": "primary"}}})
		}
		if len(n.Mentions) != 0 {
			mentions := make([]string, 0, len(n.Mentions))
			for _, m := range n.Mentions {
				mentions = append(mentions, fmt.Sprintf("<at user_id=%s>%s</at>", m, m))
			}
			elements = append(elements, imObject{"tag": "markdown", "content": strings.Join(mentions, " ")})
		}
		return target, imObject{"msg_type": "interactive", "card": imObject{"header": imObject{"title": imObject{"tag": "plain_text", "content": title}}, "elements": elements}}
	case "dingtalk":
		text := "### " + title + "\n\n" + message
		if n.URL != "" {
			text += "\n\n[查看详情](" + n.URL + ")"
		}
		if destination.Secret != "" && target != "" {
			stamp := now.UnixMilli()
			signature := sha256.Sum256([]byte(fmt.Sprintf("%d\n%s", stamp, destination.Secret)))
			target += fmt.Sprintf("&timestamp=%d&sign=%x", stamp, signature)
		}
		return target, imObject{"msgtype": "markdown", "markdown": imObject{"title": title, "text": text}}
	case "slack":
		blocks := []imObject{
			{"type": "header", "text": imObject{"type": "plain_text", "text": title}},
			{"type": "section", "text": imObject{"type": "mrkdwn", "text": message}},
		}
		if n.URL != "" {
			blocks = append(blocks, imObject{"type": "actions", "elements": []imObject{{"type": "button", "text": imObject{"type": "plain_text", "text": "查看详情"}, "url": n.URL}}})
		}
		if len(n.Mentions) != 0 {
			mentions := make([]string, 0, len(n.Mentions))
			for _, m := range n.Mentions {
				mentions = append(mentions, "<@"+m+">")
			}
			blocks = append(blocks, imObject{"type": "section", "text": imObject{"type": "mrkdwn", "text": strings.Join(mentions, " ")}})
		}
		return target, imObject{"blocks": blocks}
	}
	return "", nil
}
