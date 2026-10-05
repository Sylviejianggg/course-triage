"""The Claude models this project may call: prices and the request options each accepts.

Prices are USD per million tokens, Anthropic first-party API, as of 2026-09-25. A model that
is not listed cannot be called: its cost could not be recorded or checked against the budget.
Cache writes use the 5-minute TTL rate (1.25x input).
"""

from dataclasses import dataclass

PRICES_AS_OF = "2026-09-25"


@dataclass(frozen=True)
class ModelInfo:
    input_per_mtok: float
    output_per_mtok: float
    cache_read_per_mtok: float
    effort: bool  # accepts output_config.effort
    fallbacks: bool  # accepts server-side fallbacks="default"

    @property
    def cache_write_per_mtok(self) -> float:
        return self.input_per_mtok * 1.25


MODELS: dict[str, ModelInfo] = {
    "claude-opus-5-5": ModelInfo(4.00, 20.00, 0.20, effort=True, fallbacks=True),
    "claude-sonnet-5-5": ModelInfo(2.00, 10.00, 0.20, effort=True, fallbacks=True),
    # Not chosen by us, but the server-side fallback for Sonnet 5.5 refusals runs on it.
    "claude-sonnet-5": ModelInfo(2.00, 10.00, 0.20, effort=True, fallbacks=False),
    "claude-haiku-4-5": ModelInfo(1.00, 5.00, 0.10, effort=False, fallbacks=False),
}


def model_info(model: str) -> ModelInfo:
    try:
        return MODELS[model]
    except KeyError:
        raise ValueError(
            f"unknown model {model!r}: add its prices to course_triage.llm.models first"
        ) from None


def cost_usd(
    model: str, input_tokens: int, output_tokens: int, cache_read: int, cache_write: int
) -> float:
    info = model_info(model)
    return (
        input_tokens * info.input_per_mtok
        + output_tokens * info.output_per_mtok
        + cache_read * info.cache_read_per_mtok
        + cache_write * info.cache_write_per_mtok
    ) / 1_000_000
