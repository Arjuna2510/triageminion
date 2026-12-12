# TriageMinion

[![CI](https://github.com/Arjuna2510/triageminion/actions/workflows/ci.yml/badge.svg)](https://github.com/Arjuna2510/triageminion/actions/workflows/ci.yml)
![OpenMinion](https://img.shields.io/badge/OpenMinion-0.1_SDK-blue)
![Offline](https://img.shields.io/badge/runs-100%25_offline-green)
![License](https://img.shields.io/badge/license-MIT-lightgrey)

A GitHub issue-triage agent built on the **OpenMinion 0.1 Python SDK** for
Cortensor Hackathon #5. It completes one useful, repeatable workflow:
fetch a public GitHub issue → recall similar past triages from local memory →
return a schema-validated triage decision (category, severity, labels,
duplicate hint, maintainer reply draft) → remember it for next time.

It runs **fully offline** if you want: the included
`triageminion/local_model_server.py` serves any GGUF model (llama.cpp) behind
an OpenAI-compatible endpoint that OpenMinion's `custom-openai-compatible`
provider can talk to — no API key, no cloud. Any hosted provider OpenMinion
supports (OpenAI, Anthropic, OpenRouter, Cortensor Portal, …) works too.

## Quick start

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install openminion pydantic

# Option A: hosted provider
openminion setup --provider openrouter --no-focus   # or openai/anthropic/…

# Option B: local GGUF model, zero keys
pip install llama-cpp-python
python -m triageminion.local_model_server --model model.gguf --port 8899 &
OPENAI_COMPATIBLE_API_KEY=local-no-key openminion setup \
  --provider custom-openai-compatible --api-format openai-compatible \
  --base-url http://127.0.0.1:8899/v1 --model local-gguf \
  --agent triageminion --no-focus
export NO_PROXY=127.0.0.1,localhost   # if your shell has a proxy set

# Triage a real issue
python -m triageminion.agent OpenMinion/openminion#1116 --agent triageminion

# Or raw text
python -m triageminion.agent --text "App crashes on startup after update" \
  --agent triageminion
```

## OpenMinion SDK workflow

- **Tools** — `@tool(min_scope="READ_ONLY", idempotent=True)` decorated
  Python functions: `triage_fetch_issue` (GitHub REST, no auth for public
  repos) and `triage_recall_past` (searches the app-owned memory file).
- **Forced first tool call** — `forced_tools=["triage_fetch_issue"]`
  guarantees the agent grounds itself in the real issue before reasoning.
- **Sessions** — one durable `session_id` per issue; the second turn in the
  same session produces the decision, so context carries over.
- **Structured output** — `output_type=Triage` (Pydantic) validates the
  decision; invalid model JSON raises `AgentOutputValidationError`.
- **Provider switching** — the same code runs on a local GGUF model via
  `custom-openai-compatible`, or any hosted provider, by config only.
- **App-owned state** — triage history lives in
  `.triageminion-memory.jsonl` (override with `TRIAGEMINION_MEMORY`), owned
  by the application, not the runtime — per OpenMinion's guidance on which
  state stays in the app.

## Architecture

```mermaid
flowchart LR
    CLI[CLI: owner/repo#n] --> Agent[OpenMinion Agent<br/>durable session per issue]
    Agent -->|forced first call| Fetch[triage_fetch_issue<br/>READ_ONLY tool]
    Fetch --> GH[GitHub REST API]
    Agent --> Recall[triage_recall_past<br/>READ_ONLY tool]
    Recall --> Mem[(.triageminion-memory.jsonl<br/>app-owned state)]
    Agent --> Out[Structured output<br/>Pydantic Triage]
    Out --> Mem
    Agent -.->|custom-openai-compatible| Local[local_model_server.py<br/>GGUF via llama.cpp]
    Agent -.->|or config only| Hosted[Hosted provider /<br/>Cortensor Portal]
```

## Why this entry

Most hackathon agents stop at "chatbot with a tool". TriageMinion instead
ships the parts judges can verify in minutes: a real workflow on real
GitHub issues, a forced grounding tool call, duplicate detection from
durable app-owned memory, schema-validated output, offline unit tests +
CI, and a genuinely air-gapped runtime path (local GGUF through
OpenMinion's own provider config) that we had to debug end-to-end —
every rough edge found is documented with repro steps in
[BUILDING_BLOCKS.md](BUILDING_BLOCKS.md), which is 25% of the rubric.

## Tests

```bash
pip install pytest && python -m pytest tests/ -q   # 5 passed, offline
```

## Building Blocks Tested

See [BUILDING_BLOCKS.md](BUILDING_BLOCKS.md) — what we used, what worked,
what broke (with repro steps), and what we'd improve.

## Layout

```
triageminion/agent.py               the agent (tools + workflow + CLI)
triageminion/local_model_server.py  offline GGUF → OpenAI-compatible server
examples/demo_issue.json            sample input for --text mode
BUILDING_BLOCKS.md                  hackathon feedback note
```
