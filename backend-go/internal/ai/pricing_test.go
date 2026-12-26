package ai

import (
	"net/http"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/config"
)

// TestExplicitPricingOverridesCatalogAndKeepsUnknownUnknown proves explicit
// prices price a previously unknown model, while an unlisted model stays
// unpriced (never zero) and a USD-only budget is rejected verifiably.
func TestExplicitPricingOverridesCatalogAndKeepsUnknownUnknown(t *testing.T) {
	t.Cleanup(func() { SetPricingOverrides(nil) })
	SetPricingOverrides(nil)

	if known, source := PricingKnown("deepseek-v4"); known || source != "" {
		t.Fatalf("unknown model must stay unpriced, got known=%v source=%q", known, source)
	}
	if cost, ok := EstimateCostUSD("deepseek-v4", 1_000_000, 1_000_000); ok || cost != 0 {
		t.Fatalf("unknown model must not report a cost, got %v %v", cost, ok)
	}
	usd := 10.0
	used := 0.0
	unknown := BudgetSnapshot{USDLimit: &usd, UsedCostUSD: &used}
	if _, err := PlanReservation(unknown, []Message{{Role: "user", Content: "x"}}, 4096, "deepseek-v4"); asAIError(t, err).Code != CodeBudgetRequiresKnownPricing {
		t.Fatalf("USD-only budget must reject an unknown model, got %v", err)
	}

	SetPricingOverrides([]PricingRule{{Model: "deepseek-v4", InputPerM: 0.5, OutputPerM: 1.5}})
	known, source := PricingKnown("DeepSeek-V4 ")
	if !known || source != "configured" {
		t.Fatalf("explicit rule must price the model, got known=%v source=%q", known, source)
	}
	cost, ok := EstimateCostUSD("deepseek-v4", 1_000_000, 1_000_000)
	if !ok || cost != 2.0 {
		t.Fatalf("expected 0.5+1.5 USD per million tokens, got %v %v", cost, ok)
	}
	reservation, err := PlanReservation(unknown, []Message{{Role: "user", Content: "x"}}, 4096, "deepseek-v4")
	if err != nil {
		t.Fatalf("priced model must pass a USD-only budget: %v", err)
	}
	if reservation == nil || reservation.CostUSD == nil || *reservation.CostUSD <= 0 {
		t.Fatalf("expected a positive cost reservation, got %+v", reservation)
	}
}

// TestExplicitPricingRejectsNonPositiveRates proves a bad rule is dropped
// rather than pricing a model at zero.
func TestExplicitPricingRejectsNonPositiveRates(t *testing.T) {
	t.Cleanup(func() { SetPricingOverrides(nil) })
	SetPricingOverrides([]PricingRule{
		{Model: "free-model", InputPerM: 0, OutputPerM: 0},
		{Model: "", InputPerM: 1, OutputPerM: 2},
	})
	if known, _ := PricingKnown("free-model"); known {
		t.Fatal("zero-rate rule must not price a model as free")
	}
}

// TestApplyPricingSettingsCarriesConfigRules proves config rules reach the
// same lookup used by the budget planner.
func TestApplyPricingSettingsCarriesConfigRules(t *testing.T) {
	t.Cleanup(func() { SetPricingOverrides(nil) })
	ApplyPricingSettings(config.AISettings{Pricing: []config.AIPricingRule{
		{Model: "cpa-model", InputPerM: 1.0, OutputPerM: 2.0},
	}})
	if known, source := PricingKnown("cpa-model"); !known || source != "configured" {
		t.Fatalf("config pricing not applied: known=%v source=%q", known, source)
	}
}

// TestBudgetRejectionIsVerifiable proves an over-limit USD budget returns the
// 429 code with limit/used fields for a priced model.
func TestBudgetRejectionIsVerifiable(t *testing.T) {
	t.Cleanup(func() { SetPricingOverrides(nil) })
	SetPricingOverrides([]PricingRule{{Model: "cpa-model", InputPerM: 1000, OutputPerM: 1000}})
	usd := 0.01
	used := 0.0
	_, err := PlanReservation(BudgetSnapshot{USDLimit: &usd, UsedCostUSD: &used},
		[]Message{{Role: "user", Content: strings.Repeat("a", 100)}}, 4096, "cpa-model")
	aiErr := asAIError(t, err)
	if aiErr.Code != CodeBudgetExceeded || aiErr.StatusCode() != http.StatusTooManyRequests {
		t.Fatalf("expected %s/429, got %s/%d", CodeBudgetExceeded, aiErr.Code, aiErr.StatusCode())
	}
	if aiErr.Fields["budget"] != "usd" || aiErr.Fields["limit"] != usd || aiErr.Fields["used"] != used {
		t.Fatalf("unexpected budget fields: %v", aiErr.Fields)
	}
}
