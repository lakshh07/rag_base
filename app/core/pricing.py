"""USD price per 1M tokens: (input, output). Update when providers change prices."""

import logging
from decimal import Decimal

logger = logging.getLogger(__name__)

PRICES_PER_MILLION: dict[str, tuple[Decimal, Decimal]] = {
    "text-embedding-3-small": (Decimal("0.02"), Decimal("0")),
    "text-embedding-3-large": (Decimal("0.13"), Decimal("0")),
    "gpt-4o-mini": (Decimal("0.15"), Decimal("0.60")),
    "gpt-4o": (Decimal("2.50"), Decimal("10.00")),
}
_MILLION = Decimal(1_000_000)


def cost_usd(model: str | None, input_tokens: int, output_tokens: int) -> Decimal:
    """Cost of one call. Local models (reranker, BM25) and unknown models cost 0."""
    if model is None or (input_tokens == 0 and output_tokens == 0):
        return Decimal(0)
    price = PRICES_PER_MILLION.get(model)
    if price is None:
        logger.warning("No price for model %r: recording cost 0", model)
        return Decimal(0)
    return (input_tokens * price[0] + output_tokens * price[1]) / _MILLION
