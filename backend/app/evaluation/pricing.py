"""Token prices, to turn token counts into dollars.

Prices change: check https://platform.claude.com/docs/en/about-claude/pricing
and update this table if they differ. Thinking tokens are billed as output
tokens and are already included in the API's output token count.
"""

from __future__ import annotations

PRICES_CHECKED_ON = "2026-12-15"

# model -> (USD per million input tokens, USD per million output tokens), standard rates
PRICES_PER_MTOK: dict[str, tuple[float, float]] = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-opus-5": (5.00, 25.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-sonnet-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),  # prompts up to 100K tokens; ours are far smaller
}


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float | None:
    """Dollar cost of the tokens, or None for a model not in the table (e.g. the offline fake)."""
    prices = PRICES_PER_MTOK.get(model)
    if prices is None:
        return None
    input_price, output_price = prices
    return (input_tokens * input_price + output_tokens * output_price) / 1_000_000
