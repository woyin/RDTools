"""AI Usage pricing schedules and calculation engine (T10)."""

from __future__ import annotations

from decimal import Decimal

# Price per million tokens (input_per_m, output_per_m)
PRICING_CATALOG_2026_Q1: dict[str, tuple[Decimal, Decimal]] = {
    "claude-3-5-sonnet": (Decimal("3.00"), Decimal("15.00")),
    "claude-3-haiku": (Decimal("0.25"), Decimal("1.25")),
    "gpt-4o": (Decimal("2.50"), Decimal("10.00")),
    "gpt-4o-mini": (Decimal("0.15"), Decimal("0.60")),
    "local": (Decimal("0.00"), Decimal("0.00")),
    "llama3": (Decimal("0.00"), Decimal("0.00")),
}


def calculate_cost_usd(
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    pricing_version: str = "2026-q1",
) -> Decimal | None:
    """Calculate exact USD cost from tokens using pricing catalog."""
    normalized = model.lower()
    pricing = None
    for k, v in PRICING_CATALOG_2026_Q1.items():
        if k in normalized:
            pricing = v
            break

    if pricing is None:
        # Default fallback for unknown model: None (measured token without estimated cost)
        return None

    in_price, out_price = pricing
    prompt_cost = (Decimal(prompt_tokens) / Decimal(1_000_000)) * in_price
    completion_cost = (Decimal(completion_tokens) / Decimal(1_000_000)) * out_price
    return prompt_cost + completion_cost
