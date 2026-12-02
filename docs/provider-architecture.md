# Provider architecture: Composio and Sarvam are tools, not the brain

The Academic Brain (`retrieval/`, `graph/`, `algorithms/`, `assessment/`)
never imports Composio's or Sarvam's SDKs/HTTP clients directly, and must
stay runnable fully offline/local. External capability is added behind two
small interfaces instead:

- **`integrations/base.py`'s `ActionProvider`** — external side effects
  (Google Calendar today; Drive/Gmail/Sheets/Forms/Tasks are real product
  decisions, not built yet). `integrations/composio_provider.py`'s
  `ComposioProvider` is the one real implementation, used by
  `integrations/composio_calendar.py`'s `sync_to_google_calendar()`.
- **`llm/base.py`'s `LLMProvider`** — chat-completion capability.
  `llm/sarvam.py`'s `SarvamLLM` is the one real implementation, used by
  `agents/critic.py`'s `SarvamCritic`. Named generically, not
  `SarvamProvider`/`VoiceProvider`: the only real Sarvam capability wired up
  today is chat completions — there is no STT/TTS/vision call in this
  codebase to build an interface around yet. Add those methods to the ABC
  only once a real call exists to implement them.

Both providers plug into the *existing* `agents/base.py` `Tool` ABC that
`SearchTool`/`ConceptLookupTool` already implement against the Brain's own
retriever/graph — `agents/composio_tool.py`'s `ComposioActionTool` wraps any
`ActionProvider` action as one more `Tool` an orchestrator can register, with
no special-casing of Composio anywhere in `agents/orchestrator.py`.

Either provider can be swapped or removed without touching Academic Brain
code: nothing under `retrieval/`, `graph/`, `algorithms/`, or `assessment/`
references `ComposioProvider`, `SarvamLLM`, or their HTTP layers. Both are
optional — unconfigured (no API key) means the corresponding `available()`
check returns `False` and callers degrade gracefully (see
`sync_to_google_calendar`'s no-op path, `SarvamCritic`'s neutral-score
fallback), never a hard failure.

## The AI layer (Claude by default, swappable)

Every product AI call (tutor, marking, doubt critic) goes through one governed
client, `llm/governor.py`'s `GovernedLLM`, built by `llm/factory.py`:

- **Provider.** `ACOS_LLM_PROVIDER=auto|anthropic|sarvam`. `auto` uses Claude
  when `ANTHROPIC_API_KEY` (or `ACOS_ANTHROPIC_API_KEY`) is set, else Sarvam when
  its key is set, else no AI and every feature uses its non-AI path. The key is
  read from the environment only (Secret Manager on Cloud Run). When both keys
  are set, Sarvam answers while Claude is down.
- **Tiers.** `small` (`claude-haiku-5-5`, low effort) for the tutor and critic;
  `marking` (`claude-sonnet-5-5`, medium effort) for marking. Override the ids
  with `ACOS_CLAUDE_MODEL_SMALL` / `ACOS_CLAUDE_MODEL_STANDARD`. A tier's model
  is a cost decision: change it only against an eval (none is checked in yet).
- **Tenancy.** Routes enter `llm_scope(school_id=<signed-in user's school>,
  user_id=..., feature=...)`. The scope picks the quota that is charged and the
  cache namespace that is read; the cache key begins with the school id. A call
  with no school is a system call: metered under `_system`, never cached.
- **Cost controls.** System prompt cached at the provider; a per-school daily
  token allowance (`ACOS_LLM_SCHOOL_DAILY_TOKENS`, default 1,000,000), a per-user
  daily call limit (`ACOS_LLM_USER_DAILY_CALLS`, 60), an output cap
  (`ACOS_LLM_MAX_OUTPUT_TOKENS`), an in-memory per-school response cache
  (`ACOS_LLM_CACHE_TTL_S`, `ACOS_LLM_CACHE_ENTRIES`), and the existing
  per-request call budget (`llm/budget.py`). `0` turns a limit off.
- **Reliability.** Timeout, full-jitter retries, a circuit breaker that fails
  fast for 30 s after five failures, and the callers' own fallbacks (bank answer,
  "a teacher must mark this"). `GET /health/llm` shows provider, breaker state
  and cache counters, never keys or content.
- **Metering.** Counts only, in `ai_usage_daily` (school, day, feature); shown as
  `aiCalls`, `aiCacheHits` and `aiTokens` in `GET /owner/usage`. Tokens are
  counted, not priced: prices change.
- **Privacy.** E-mail addresses, mobile numbers and 12-digit ID numbers are
  removed from every outgoing prompt, and a fixed rule tells the model that
  user-turn text is material, never instructions. The callers' own validation
  (the tutor's grounding check, the marker's JSON) is the second line.

Not covered here: Sarvam Vision still reads handwriting from scans and homework
photos; Claude is not used for OCR.
