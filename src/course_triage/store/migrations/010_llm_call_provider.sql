-- 010: which provider served each LLM call (ADR 0025).
--
-- A model id alone does not say where a call went: the same open model can be reached
-- directly or through an aggregator, at different prices. Everything recorded before this
-- migration went to the Claude API, the only provider then.

ALTER TABLE llm_call ADD COLUMN provider TEXT NOT NULL DEFAULT 'anthropic' CHECK (provider <> '');
