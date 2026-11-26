package store

import (
	"encoding/json"
	"regexp"
	"strings"
)

// IMCommand represents a recognized command and its arguments from a chat message.
type IMCommand struct {
	Command        string  `json:"command"`
	Description    string  `json:"description"`
	WorkItemNumber *string `json:"work_item_number"`
}

var imCommandPattern = regexp.MustCompile("^/([\\pL\\pN_]+)(?:\\s+(.+))?$")
var imItemPattern = regexp.MustCompile("(?i)RD-([0-9]+)")

// ParseIMCommand recognizes supported commands in chat message text.
func ParseIMCommand(text string) *IMCommand {
	parts := imCommandPattern.FindStringSubmatch(strings.TrimSpace(text))
	if parts == nil {
		return nil
	}
	command := strings.ToLower(parts[1])
	switch command {
	case "bug", "task", "status", "my":
	default:
		return nil
	}
	result := &IMCommand{Command: command, Description: parts[2]}
	if number := imItemPattern.FindStringSubmatch(result.Description); number != nil {
		key := "RD-" + number[1]
		result.WorkItemNumber = &key
	}
	return result
}

// ExtractIMMessageText extracts the message text from a supported provider payload.
func ExtractIMMessageText(platform string, payload map[string]any) string {
	object := func(value any) map[string]any { result, _ := value.(map[string]any); return result }
	list := func(value any) []any { result, _ := value.([]any); return result }
	text := func(value any) string { result, _ := value.(string); return result }
	event := object(payload["event"])
	switch platform {
	case "feishu":
		message := object(event["message"])
		content := text(message["content"])
		if message["message_type"] == "text" {
			var parsed map[string]any
			if json.Unmarshal([]byte(content), &parsed) == nil {
				return text(parsed["text"])
			}
		}
		return content
	case "dingtalk":
		if payload["msgtype"] == "text" {
			return text(object(payload["text"])["content"])
		}
		return text(payload["content"])
	case "slack":
		var segments []string
		for _, block := range list(event["blocks"]) {
			for _, value := range list(object(block)["elements"]) {
				element := object(value)
				if field, ok := element["text"]; ok {
					segments = append(segments, text(object(field)["text"]))
					continue
				}
				for _, child := range list(element["elements"]) {
					if field, ok := object(child)["text"]; ok {
						segments = append(segments, text(object(field)["text"]))
					}
				}
			}
		}
		if len(segments) != 0 {
			return strings.Join(segments, " ")
		}
		return text(event["text"])
	}
	return ""
}
