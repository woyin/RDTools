"""AI Usage pricing schedules and calculation engine (T10)."""

from __future__ import annotations

from decimal import Decimal

# Price per million tokens (input_per_m, output_per_m)
PRICING_CATALOG_2026_Q1: dict[str, tuple[Decimal, Decimal]] = {
    "claude-3-5-sonnet": (Decimal("3.00"), Decimal("15.00")),
    "claude-3-haiku": (Decimal("0.25"), Decimal("1.25")),
    "gpt-4o": (Decimal("2.50"), Decimal("10.00")),
    "gpt-4o-mini": (Decimal("0.15"), Decimal("0.60")),
}


def calculate_cost_usd(
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    pricing_version: str = "2026-q1",
    *,
    cached_tokens: int | None = 0,
) -> Decimal | None:
    """Calculate cost only when the selected price and cache semantics are known."""
    catalogs = {"2026-q1": PRICING_CATALOG_2026_Q1}
    catalog = catalogs.get(pricing_version)
    if (
        catalog is None
        or cached_tokens is None
        or cached_tokens < 0
        or cached_tokens > prompt_tokens
        or cached_tokens > 0
    ):
        return None
    normalized = model.lower()
    pricing = None
    for k, v in catalog.items():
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
