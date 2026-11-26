package store

import (
	"context"
	"encoding/json"
	"errors"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/aicomplete"
	"github.com/woyin/RDTools/backend-go/internal/config"
	"strings"
	"time"
)

// CompleteScopedAI reserves budget before sending project data to the provider.
func (s *Store) CompleteScopedAI(ctx context.Context, settings config.AISettings, usage AIUsageInput, messages []ai.Message, tokens int, structured bool) (ai.Completion, error) {
	client, err := aicomplete.NewClient(settings)
	if err != nil {
		return ai.Completion{}, err
	}
	if usage.ProjectID != "" {
		reservation, err := s.ReserveAIBudget(ctx, usage.ProjectID, usage.FeatureID, messages, tokens, client.Model())
		if err != nil {
			return ai.Completion{}, err
		}
		if reservation != nil {
			usage.BudgetReservationID = &reservation.ID
		}
	}
	started := time.Now()
	complete := client.ChatText
	if structured {
		complete = client.ChatCompletion
	}
	result, callErr := complete(ctx, messages, tokens)
	if usage.ProjectID == "" {
		return result, callErr
	}
	accounting, cancel := context.WithTimeout(context.WithoutCancel(ctx), 5*time.Second)
	defer cancel()
	if result.Usage.PromptTokens != nil && result.Usage.CompletionTokens != nil {
		if cost, known := ai.EstimateCostUSD(client.Model(), *result.Usage.PromptTokens, *result.Usage.CompletionTokens); known {
			usage.CostUSD = &cost
		}
	}
	if usage.BudgetReservationID != nil {
		if err := s.SettleAIBudget(accounting, *usage.BudgetReservationID, result.Usage.TotalTokens, usage.CostUSD, callErr != nil); err != nil {
			return ai.Completion{}, errors.Join(err, callErr)
		}
	}
	usage.Provider, usage.Model = settings.DefaultProvider, client.Model()
	usage.PromptTokens, usage.CompletionTokens, usage.TotalTokens = result.Usage.PromptTokens, result.Usage.CompletionTokens, result.Usage.TotalTokens
	usage.ProviderRequestID = nullableString(result.Usage.RequestID)
	latency := int(time.Since(started).Milliseconds())
	usage.LatencyMS = &latency
	usage.MeasurementStatus, usage.OutcomeStatus = "unmeasured", "completed"
	if usage.TotalTokens != nil {
		usage.MeasurementStatus = "measured"
	}
	if callErr != nil {
		usage.OutcomeStatus = "failed"
	}
	callID, err := s.WriteAIUsage(accounting, usage)
	if err == nil && usage.TaskType == ProjectReportDraftAction && usage.SubjectID != nil {
		_, err = s.pool.Exec(accounting, `UPDATE ai_usage_records SET job_id=$2::uuid WHERE call_id=$1`, callID, *usage.SubjectID)
	}
	return result, errors.Join(callErr, err)
}

// DecodeScopedAIObject decodes a model response as a JSON object and checks its scope before use.
func DecodeScopedAIObject(content string) (map[string]any, error) {
	content = strings.TrimSpace(content)
	if strings.HasPrefix(content, "```json") && strings.HasSuffix(content, "```") {
		content = strings.TrimSpace(strings.TrimSuffix(strings.TrimPrefix(content, "```json"), "```"))
	}
	var result map[string]any
	if json.Unmarshal([]byte(content), &result) != nil || result == nil {
		return nil, &ai.Error{Code: ai.CodeInvalidDraftResponse, Message: "模型未返回有效 JSON 对象"}
	}
	return result, nil
}
