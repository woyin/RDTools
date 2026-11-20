package store

import "testing"

func TestAISettingsCanonicalBudgetStrings(t *testing.T) {
	settings := decodeAISettings([]byte(`{"enabled_features":{"test.draft":false},"monthly_token_budget":500,"monthly_budget_usd":"2.000000"}`))
	if settings.featureEnabled("test.draft") {
		t.Fatal("a canonical USD string must not erase a disabled feature")
	}
	if settings.MonthlyBudgetUSD == nil || *settings.MonthlyBudgetUSD != 2 || settings.MonthlyTokenBudget == nil || *settings.MonthlyTokenBudget != 500 {
		t.Fatalf("canonical budgets were discarded: %#v", settings)
	}
}
