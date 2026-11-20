# Other LLM providers (experimental)

Claude is the only tested option. Any API that speaks OpenAI's Chat Completions also runs: add an
`[llm]` table to `config.local.toml` (see `config.example.toml`), put that provider's key in
`.env`, and give its prices in US dollars per million tokens, converting prices listed in yuan
yourself (a model on your Mac, through Ollama or LM Studio, needs neither key nor prices). There
are presets for OpenAI, DeepSeek, Qwen, Kimi, GLM, Doubao, MiniMax, SiliconFlow, Gemini, xAI,
Mistral, OpenRouter, Ollama and LM Studio, and `custom` takes any address. The presets' addresses
can change; the provider's own documentation wins.

```toml
[llm]
provider = "deepseek"   # key from DEEPSEEK_API_KEY in .env
models = { segment = "deepseek-v4-pro", map = "deepseek-v4-pro", notes = "deepseek-v4-pro" }
prices = { input = 0.30, cached_input = 0.006, output = 1.20 }
```

No other model has passed the [DEMO evaluation](../examples/eval.md) yet, so every run says it
is experimental: check its maps before relying on them. Whatever a provider promises about its
output, the program checks it the same way and rejects what does not fit. For a model on your
Mac, raise its context window first (Ollama's default is 4,000 tokens on most Macs; a two-hour
lecture needs 64,000 or more): a model that read less than half the prompt is an error, but a
smaller cut is not caught. See [ADR 0025](adr/0025-openai-compatible-providers.md).

Before you send course materials to a provider, read what it does with API data: the table in
the README's [Where your data goes](../README.md#where-your-data-goes) covers the common ones.

## Evaluating a model on the fake course

With the config's `[llm]` settings for that provider:

```bash
uv run course-triage demo trial-out --mode record --provider ollama --model qwen3.5:9b
```

Its responses are recorded in your data folder, and `trial-out/eval.md` is its scorecard, to
compare with [`examples/eval.md`](../examples/eval.md).
