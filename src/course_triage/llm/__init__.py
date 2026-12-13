"""LLM access for the pipelines: structured output, cost records, budget, cassettes.

Claude through its own API; any other provider through OpenAI-compatible Chat Completions
(ADR 0025, ``compatible``).

Every call goes through ``LlmClient.call(LlmRequest)``:

- **Structured output**: the response is validated against a pydantic model by us.
- **Cassettes**: responses are saved as readable JSON keyed by a hash of the request. In
  ``replay`` mode (tests, CI, the offline demo) no network or API key is needed; ``record``
  calls the API and saves; ``auto`` replays when it can and records otherwise, so re-running
  a pipeline after changing later steps costs nothing.
- **Cost**: every response, live or replayed, is recorded in ``llm_call``. Before a live
  call, this month's live spend is checked against the budget (ADR 0006: $30/month).
- **Refusals**: models that support it get server-side ``fallbacks="default"``. A response
  that still ends in a refusal, or is cut off at ``max_tokens``, is recorded (it was billed)
  and raised, never returned as if it were complete.
"""

from course_triage.llm.client import (
    BudgetExceeded,
    CassetteMissing,
    LlmAuthError,
    LlmClient,
    LlmError,
    LlmOutOfCredit,
    LlmRefused,
    LlmRequest,
    LlmResult,
    LlmTruncated,
    Mode,
)

__all__ = [
    "BudgetExceeded",
    "CassetteMissing",
    "LlmAuthError",
    "LlmClient",
    "LlmError",
    "LlmOutOfCredit",
    "LlmRefused",
    "LlmRequest",
    "LlmResult",
    "LlmTruncated",
    "Mode",
]
