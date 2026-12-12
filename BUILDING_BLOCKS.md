# Building Blocks Tested — TriageMinion

OpenMinion `0.1.26` (PyPI), Python 3.12, local Qwen2.5-0.5B GGUF (Gemma 3n E4B also tested) served by
our own OpenAI-compatible shim (`triageminion/local_model_server.py`) via the
`custom-openai-compatible` provider. No hosted keys were available in our
environment, which is exactly why the offline path mattered.

## Used

| Building block | How |
| --- | --- |
| Python SDK facade | `from openminion import Agent, ProviderError, tool` |
| Decorated tools | `@tool(min_scope="READ_ONLY", idempotent=True)` ×2 |
| Forced tool call | `forced_tools=["triage_fetch_issue"]` |
| Sessions | durable `session_id` per issue, two turns (notes → decision) |
| Structured output | `output_type=Triage` (Pydantic), `result.output` |
| Provider config | `openminion setup --provider custom-openai-compatible` |
| Permissions | READ_ONLY tools ran without approval prompts (`allow_read_only_without_prompt`) |

## What worked

- Install + setup is genuinely quick: `pip install openminion`, one
  `openminion setup` command, config lands in `.openminion/agents.json`.
- The SDK examples (`examples/sdk/tool_agent.py`,
  `structured_output.py`) map 1:1 onto a real app; we copied their shape.
- Provider errors are typed and readable (`ProviderError.code/message`) —
  easy to surface to users instead of stack traces.

## What broke / rough edges (repro included)

1. **Custom endpoint still demands a credential.**
   `openminion setup --provider custom-openai-compatible --base-url
   http://127.0.0.1:8899/v1 …` fails with "Missing credential … Export
   OPENAI_COMPATIBLE_API_KEY" even for a keyless localhost server.
   Workaround: export a dummy value. Suggestion: allow `--no-credential`
   for loopback base URLs.
2. **Proxy env vars break loopback providers with a cryptic error.**
   With `http_proxy` set (common in CI/sandboxes) and no `NO_PROXY`, the
   first run died with `InvalidURL: Invalid port: ':1]'` — nothing points
   at the proxy. Workaround: `NO_PROXY=127.0.0.1,localhost`.
   Suggestion: always bypass proxies for loopback, or name the proxy in
   the error.
3. **Default timeouts assume hosted models.** `timeout_seconds: 60` and
   `chat_turn_timeout_seconds: 90` are far too tight for a local 4B model
   on a small CPU; we had to hand-edit `.openminion/agents.json`.
   Suggestion: `openminion setup` could ask/flag local endpoints and raise
   timeouts, or document the two fields next to the custom-endpoint recipe.
4. **Gemma chat templates reject the system role** ("Conversation roles
   must alternate…") — this is llama.cpp-side, but a docs note for
   local-model users would save an hour. Our shim folds system into the
   first user turn and merges consecutive same-role messages.
5. **Tool-call format is provider-dependent.** Local models emit
   `<tool_call>{json}</tool_call>` text; the runtime's hybrid strategy
   needs native `tool_calls` in the response. Our shim parses the text
   form into OpenAI `tool_calls`. A documented "text tool-call" fallback
   mode for local models would make the offline path first-class.

## What We Learned

- The SDK surface is small and honest: Agent + tools + structured output +
  sessions covered a real workflow in ~200 lines.
- The offline/local story is *almost* there — provider config supports it,
  but credential, proxy, and timeout defaults all assume a hosted API.
  Fixing those three defaults would make OpenMinion the easiest agent
  runtime to run air-gapped, which fits Cortensor's decentralised ethos.
- Portal/Gemma4 access wasn't available to us; per the hackathon page that
  isn't penalised, but a self-serve Portal key for hackathon participants
  would let more builders test the hosted path.
6. **Small local models + tool envelopes.** A 0.5B model produced
   `UNEXECUTABLE_TOOL_ENVELOPE` turns and copied placeholder arguments
   (`owner/name`) literally; a 1.5B model with explicit arguments in the
   prompt executed the forced tool correctly. Suggestion: surface the
   raw envelope in diagnostics (target/reason were both "unknown"), and
   document a minimum recommended local model size for tool use.
