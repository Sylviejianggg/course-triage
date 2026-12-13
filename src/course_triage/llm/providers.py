"""The LLM providers a user may choose (ADR 0025): Claude, or any OpenAI-compatible API.

A preset only saves typing: the address of a provider's Chat Completions API, the variable
its key is read from (the name its own docs use), and how strictly it can be asked for JSON.
Any other compatible API works as ``custom`` with these filled in by hand. Addresses were
checked against each provider's docs on 2026-11-14 (GLM, SiliconFlow, DeepSeek, Qwen, Gemini
and OpenRouter again on 2026-11-21, when Groq, Cerebras, Together and llama.cpp were added); a
provider can move them, and the config can override every field.

Running on a provider says nothing about quality: only models that pass the DEMO evaluation
are supported (ADR 0025, decision 10). Everything else runs as experimental.
"""

from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

ANTHROPIC = "anthropic"
CUSTOM = "custom"

# How a request asks for JSON (ADR 0025, decision 3). Whatever comes back is validated by us.
# json_schema: response_format json_schema with strict; the provider enforces the schema.
# json_object: response_format json_object; the schema goes after the system prompt.
# prompt: no response_format at all; the schema goes after the system prompt.
Structured = Literal["json_schema", "json_object", "prompt"]
STRUCTURED: tuple[Structured, ...] = ("json_schema", "json_object", "prompt")

LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


@dataclass(frozen=True)
class Prices:
    """USD per million tokens. Prompt tokens a service reports as cache writes pay ``input``:
    Chat Completions prices no separate write fee (ADR 0025, decision 7)."""

    input: float
    cached_input: float
    output: float

    def cost(self, uncached: int, cached: int, output: int) -> float:
        return (
            uncached * self.input + cached * self.cached_input + output * self.output
        ) / 1_000_000


@dataclass(frozen=True)
class Preset:
    base_url: str | None  # None: the config must give it (it holds something of the user's)
    key_env: str | None  # None: no key (a model on this machine)
    structured: Structured
    prices: Prices | None = None  # what every model costs here, unless the config says


FREE = Prices(0.0, 0.0, 0.0)  # a model on this machine


PRESETS: dict[str, Preset] = {
    "openai": Preset("https://api.openai.com/v1", "OPENAI_API_KEY", "json_schema"),
    "deepseek": Preset("https://api.deepseek.com", "DEEPSEEK_API_KEY", "json_object"),
    # Alibaba Model Studio: no default address. Alibaba recommends the one holding the user's
    # workspace id (Tokyo and Frankfurt have only that); the shared ones (Beijing, Singapore,
    # Virginia, Hong Kong) still work. Each region issues its own keys. Beijing has json_schema
    # on Qwen3.7 and later; the Singapore region has only json_object.
    "qwen": Preset(None, "DASHSCOPE_API_KEY", "json_schema"),
    "qwen-intl": Preset(None, "DASHSCOPE_API_KEY", "json_object"),
    "kimi": Preset("https://api.moonshot.ai/v1", "MOONSHOT_API_KEY", "json_schema"),
    "glm": Preset("https://api.z.ai/api/paas/v4", "ZAI_API_KEY", "json_object"),
    # Volcano Engine Ark: json_schema is in beta there.
    "doubao": Preset("https://ark.cn-beijing.volces.com/api/v3", "ARK_API_KEY", "json_schema"),
    "minimax": Preset("https://api.minimax.io/v1", "MINIMAX_API_KEY", "prompt"),
    "siliconflow": Preset("https://api.siliconflow.com/v1", "SILICONFLOW_API_KEY", "json_object"),
    # Google's compatibility layer is in beta. Its docs show structured output only through the
    # SDK's parse() and do not say the schema is enforced. Its free tier uses the content to
    # improve Google's products: paid keys only (README).
    "gemini": Preset(
        "https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY", "prompt"
    ),
    "xai": Preset("https://api.x.ai/v1", "XAI_API_KEY", "json_schema"),
    "mistral": Preset("https://api.mistral.ai/v1", "MISTRAL_API_KEY", "prompt"),
    "openrouter": Preset("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", "json_schema"),
    # Groq enforces a strict schema only on some models (gpt-oss-20b and -120b, qwen3.8-27b):
    # for the others set structured = "json_object".
    "groq": Preset("https://api.groq.com/openai/v1", "GROQ_API_KEY", "json_schema"),
    # Cerebras charges cached input at the full input price: cached_input = input.
    "cerebras": Preset("https://api.cerebras.ai/v1", "CEREBRAS_API_KEY", "json_schema"),
    # Together stores prompts and responses unless the organisation turns that off in its
    # privacy settings. Its API reference names max_tokens only, not max_completion_tokens.
    "together": Preset("https://api.together.ai/v1", "TOGETHER_API_KEY", "json_schema"),
    # On this machine. Ollama's default context is 4k tokens below 24 GiB of VRAM: a lecture
    # does not fit until it is raised.
    # Ollama's "-cloud" models run on Ollama's servers, not here (README).
    "ollama": Preset("http://localhost:11434/v1", None, "prompt", FREE),
    "lmstudio": Preset("http://localhost:1234/v1", None, "json_schema", FREE),
    # llama.cpp's llama-server listens on 9931 unless started with --port (its Docker examples
    # map 8080). It reads max_completion_tokens from release b8144; start it with -c large
    # enough for a lecture.
    "llamacpp": Preset("http://localhost:9931/v1", None, "json_schema", FREE),
    CUSTOM: Preset(None, "LLM_API_KEY", "prompt"),
}

PROVIDERS: tuple[str, ...] = (ANTHROPIC, *PRESETS)

# Every variable a key may be read from by default; an exported one overrides .env.
KEY_NAMES: tuple[str, ...] = tuple(
    dict.fromkeys(p.key_env for p in PRESETS.values() if p.key_env is not None)
)


# The models that passed the DEMO evaluation (ADR 0025, decision 10) and what they are billed,
# keyed by (provider, model), each with the date its price was checked. None yet. Any other
# model runs as experimental and needs [llm] prices in the config.
EVALUATED: dict[tuple[str, str], Prices] = {}


def is_evaluated(provider: str, model: str) -> bool:
    return (provider, model) in EVALUATED


def prices_for(provider: str, model: str, configured: Prices | None) -> Prices:
    """What a call to ``model`` costs: the config's prices if it gives any (the user knows
    their own bill), else the evaluated price. Neither: refused, since the cost could be
    neither recorded nor checked against the budget."""
    if configured is not None:
        return configured
    try:
        return EVALUATED[(provider, model)]
    except KeyError:
        raise ValueError(
            f"no prices for {model!r} on {provider!r}: set [llm] prices = "
            "{ input = ..., cached_input = ..., output = ... } in the config "
            "(USD per million tokens; 0 for a model on this machine)"
        ) from None


def base_url_problem(url: str) -> str | None:
    """Why ``url`` cannot be an LLM address, or None: https, or plain http on this machine."""
    parts = urlsplit(url)
    if not parts.netloc or not parts.hostname:
        return f"{url!r} is not a full address (https://...)"
    if parts.scheme == "https":
        return None
    if parts.scheme == "http" and parts.hostname in LOCAL_HOSTS:
        return None
    return f"{url!r} must use https (plain http only for localhost)"
