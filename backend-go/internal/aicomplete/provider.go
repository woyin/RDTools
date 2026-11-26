// Package aicomplete exposes the AI completion interface used by RDTools.
package aicomplete

import (
	"context"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/config"
)

// Client preserves the existing adapter boundary while all provider protocols
// are implemented by the shared AI client.
type Client interface {
	Model() string
	ChatCompletion(context.Context, []ai.Message, int) (ai.Completion, error)
	ChatText(context.Context, []ai.Message, int) (ai.Completion, error)
}

// NewClient constructs a completion client from the configured provider settings.
func NewClient(settings config.AISettings) (Client, error) { return ai.NewClient(settings) }
