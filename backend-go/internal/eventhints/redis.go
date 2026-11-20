// Package eventhints provides optional Redis wakeups; persisted events remain
// authoritative and consumers must continue bounded database polling.
package eventhints

import (
	"context"
	"encoding/json"
	"github.com/redis/go-redis/v9"
	"time"
)

type Client struct{ redis *redis.Client }

func New(rawURL string) (*Client, error) {
	options, err := redis.ParseURL(rawURL)
	if err != nil {
		return nil, err
	}
	options.DialTimeout = 2 * time.Second
	options.ReadTimeout = 2 * time.Second
	options.WriteTimeout = 2 * time.Second
	options.MaxRetries = -1
	options.ContextTimeoutEnabled = true
	return &Client{redis: redis.NewClient(options)}, nil
}
func (c *Client) Close() error { return c.redis.Close() }
func (c *Client) NotifyProject(ctx context.Context, id string) bool {
	return c.publish(ctx, "rdtools:project-events:"+id, map[string]any{"project_id": id})
}
func (c *Client) NotifyRun(ctx context.Context, id string, sequence int64) bool {
	return c.publish(ctx, "rdtools:run-events:"+id, map[string]any{"run_id": id, "seq": sequence})
}
func (c *Client) publish(ctx context.Context, channel string, body map[string]any) bool {
	raw, err := json.Marshal(body)
	if err != nil {
		return false
	}
	bounded, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	return c.redis.Publish(bounded, channel, raw).Err() == nil
}
func ValidHint(raw, kind, id string) bool {
	var body map[string]json.RawMessage
	if json.Unmarshal([]byte(raw), &body) != nil {
		return false
	}
	var actual string
	if json.Unmarshal(body[kind+"_id"], &actual) != nil || actual != id {
		return false
	}
	if kind == "run" {
		var sequence int64
		return json.Unmarshal(body["seq"], &sequence) == nil
	}
	return kind == "project"
}
func (c *Client) Subscribe(ctx context.Context, kind, id string) (<-chan struct{}, func(), error) {
	channel := "rdtools:" + kind + "-events:" + id
	pubsub := c.redis.Subscribe(ctx, channel)
	bounded, cancel := context.WithTimeout(ctx, 2*time.Second)
	_, err := pubsub.Receive(bounded)
	cancel()
	if err != nil {
		pubsub.Close()
		return nil, func() {}, err
	}
	hints := make(chan struct{}, 1)
	messages := pubsub.Channel()
	done, stop := context.WithCancel(ctx)
	go func() {
		defer close(hints)
		defer pubsub.Close()
		for {
			select {
			case <-done.Done():
				return
			case message, open := <-messages:
				if !open {
					return
				}
				if ValidHint(message.Payload, kind, id) {
					select {
					case hints <- struct{}{}:
					default:
					}
				}
			}
		}
	}()
	return hints, func() { stop(); pubsub.Close() }, nil
}
