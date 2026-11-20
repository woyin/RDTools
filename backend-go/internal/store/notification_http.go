package store

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"time"
)

func notificationHTTPPayload(item Notification, kind string) map[string]any {
	payload := map[string]any{"notification_id": item.ID, "project_id": item.ProjectID, "recipient_id": item.RecipientID, "title": item.Title, "message": item.Message, "created_at": pythonTimestamp(item.CreatedAt)}
	if kind == "slack" {
		return map[string]any{"text": "*" + item.Title + "*\n" + item.Message, "metadata": map[string]any{"event_type": "rdtools_notification", "event_payload": payload}}
	}
	return payload
}
func deliverNotificationHTTP(ctx context.Context, item Notification, channel NotificationChannel, factory func(context.Context, string) (*http.Client, error)) (string, string) {
	if channel.Target == nil || *channel.Target == "" {
		return "failed", channel.ChannelType + " channel target is required"
	}
	client, err := factory(ctx, *channel.Target)
	if err != nil {
		return "failed", channel.ChannelType + " delivery failed: " + err.Error()
	}
	defer client.CloseIdleConnections()
	deliveryCtx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	payload, err := json.Marshal(notificationHTTPPayload(item, channel.ChannelType))
	if err != nil {
		return "failed", channel.ChannelType + " delivery failed: " + err.Error()
	}
	request, err := http.NewRequestWithContext(deliveryCtx, "POST", *channel.Target, bytes.NewReader(payload))
	if err != nil {
		return "failed", channel.ChannelType + " delivery failed: " + err.Error()
	}
	request.Header.Set("Content-Type", "application/json")
	response, err := client.Do(request)
	if err != nil {
		return "failed", channel.ChannelType + " delivery failed: " + err.Error()
	}
	defer response.Body.Close()
	if response.StatusCode < 200 || response.StatusCode >= 300 {
		return "failed", fmt.Sprintf("%s delivery failed: HTTP %d", channel.ChannelType, response.StatusCode)
	}
	return "sent", fmt.Sprintf("delivered via %s:%s HTTP %d", channel.ChannelType, channel.Name, response.StatusCode)
}
