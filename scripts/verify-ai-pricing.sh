#!/usr/bin/env bash
# Deterministic local checks for B4/B5 (explicit AI pricing + opt-in CPA/.env
# loading). No network, no real provider calls, no secrets required.
set -euo pipefail

cd "$(dirname "$0")/../backend-go"

# Opt-in dotenv and CPA mapping are exercised only with temp files/env vars
# inside tests; clear any ambient values so results are reproducible.
unset RDTOOLS_CONFIG__DOTENV_PATH RDTOOLS_DOTENV_DISABLED \
      RDTOOLS_AI__PRICING RDTOOLS_AI__CPA_ENV_ENABLED \
      RDTOOLS_AI__OPENAI__API_BASE RDTOOLS_AI__OPENAI__API_KEY RDTOOLS_AI__OPENAI__MODEL \
      RDTOOLS_TEST_DATABASE_URL RDTOOLS_DATABASE__URL \
      RDTOOLS_TEST_REDIS_URL RDTOOLS_EVENTS__REDIS_URL \
      E2E_DATABASE_URL E2E_REDIS_URL \
      RDPDB_SRC_PG_URL RDPDB_RESTORE_PG_URL RDPDB_REDIS_URL \
      RDPDB_PG_SRC_PASSWORD RDPDB_PG_RESTORE_PASSWORD RDPDB_REDIS_PASSWORD \
      CPA_BASE_URL CPA_API_KEY CPA_MODELS || true

go vet ./internal/config ./internal/ai

go test ./internal/config -short -count=1 \
  -run 'TestLoadAIPricing|TestLoadDotEnv|TestLoadCPAAliases'

go test ./internal/ai -count=1 -run 'TestExplicitPricing|TestApplyPricingSettings|TestBudgetRejectionIsVerifiable|TestPlanReservation'

# Status endpoint tests need no database.
go test ./internal/api -count=1 -run 'TestAIStatusEndpoint|TestAIStatusReports'

echo "OK: AI pricing and opt-in config checks passed"
