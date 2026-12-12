"""TriageMinion — a GitHub issue-triage agent built on the OpenMinion SDK.

Workflow (one useful, repeatable loop):
  1. Fetch a public GitHub issue with a READ_ONLY OpenMinion tool.
  2. Check a local memory file for similar past triages (session memory).
  3. Return a schema-validated triage decision (structured output):
     category, severity, labels, duplicate hint, and a maintainer reply draft.
  4. Append the decision to the local memory file so the next run can
     spot duplicates — durable state the application owns.

Run:
    python -m triageminion.agent OpenMinion/openminion#1
    python -m triageminion.agent --text "App crashes on startup ..."
"""

from __future__ import annotations

import argparse
import json
import os
import urllib.request
from pathlib import Path

from pydantic import BaseModel, Field, field_validator

from openminion import Agent, ProviderError, tool

MEMORY_PATH = Path(os.environ.get(
    "TRIAGEMINION_MEMORY", ".triageminion-memory.jsonl"))


# ---------------------------------------------------------------- tools
@tool(min_scope="READ_ONLY", idempotent=True)
def triage_fetch_issue(repo: str, number: int | str) -> str:
    """Fetch title, body, labels and state of a public GitHub issue.

    repo is 'owner/name', number is the issue number.
    """
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/issues/{number}",
        headers={"Accept": "application/vnd.github+json",
                 "User-Agent": "triageminion"})
    print(f"[tool] triage_fetch_issue({repo}, {number})", flush=True)
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.load(resp)
    labels = ", ".join(l["name"] for l in data.get("labels", [])) or "none"
    body = (data.get("body") or "")[:3000]
    return (f"repo={repo} issue=#{number} state={data.get('state')} "
            f"labels=[{labels}]\nTITLE: {data.get('title')}\nBODY:\n{body}")


@tool(min_scope="READ_ONLY", idempotent=True)
def triage_recall_past(keyword: str) -> str:
    """Search TriageMinion's local memory for past triages matching a keyword."""
    if not MEMORY_PATH.exists():
        return "memory is empty (no past triages)"
    hits = []
    for line in MEMORY_PATH.read_text().splitlines():
        if keyword.lower() in line.lower():
            hits.append(line)
    if not hits:
        return f"no past triage mentions '{keyword}'"
    return "past triages:\n" + "\n".join(hits[-5:])


# ------------------------------------------------------- structured output
class Triage(BaseModel):
    category: str = Field(description="bug | feature | question | docs | other")
    severity: str = Field(description="critical | high | medium | low")
    labels: list[str] = Field(description="Suggested GitHub labels")
    summary: str = Field(description="One-sentence summary of the issue")
    likely_duplicate_of: str = Field(
        default="", description="Past issue it may duplicate, or empty")
    reply_draft: str = Field(
        description="Short, friendly maintainer reply draft")

    @field_validator("likely_duplicate_of", "reply_draft", mode="before")
    @classmethod
    def _none_to_empty(cls, v):
        return "" if v is None else v


INSTRUCTIONS = (
    "You are TriageMinion, a GitHub issue triage assistant. "
    "First call triage_fetch_issue (or use the issue text given), then call "
    "triage_recall_past with one keyword from the title to check for "
    "duplicates. Base every claim only on the tool results. "
    "Then produce the triage decision."
)


def triage_issue(repo: str, number: int, agent_id: str | None = None) -> Triage:
    session = f"triageminion-{repo.replace('/', '-')}-{number}"
    with Agent(agent_id=agent_id, instructions=INSTRUCTIONS,
               tools=[triage_fetch_issue, triage_recall_past],
               forced_tools=["triage_fetch_issue"],
               session_id=session) as agent:
        notes = agent.run(
            f"Triage GitHub issue {repo}#{number}. Call triage_fetch_issue "
            f"with repo exactly '{repo}' and number exactly {number}. "
            f"Then recall past "
            f"triages with a keyword from its title, and summarise your "
            f"findings in plain text.")
        print(f"[agent notes] {notes.text}\n[session] {notes.session_id}")
    # Same durable session, now with schema-validated output.
    with Agent(agent_id=agent_id, instructions=INSTRUCTIONS,
               tools=[triage_recall_past], output_type=Triage,
               session_id=session) as agent:
        result = agent.run(
            "Now return ONLY the triage decision as JSON with fields: "
            "category, severity, labels, summary, likely_duplicate_of, "
            "reply_draft.")
    return result.output


def triage_text(text: str, agent_id: str | None = None) -> Triage:
    with Agent(agent_id=agent_id, instructions=INSTRUCTIONS,
               tools=[triage_recall_past], output_type=Triage,
               session_id="triageminion-text") as agent:
        result = agent.run(
            f"Triage this issue text:\n{text}\n"
            "Return ONLY the triage decision as JSON with fields: "
            "category, severity, labels, summary, likely_duplicate_of, "
            "reply_draft.")
    return result.output


def remember(source: str, triage: Triage) -> None:
    record = {"source": source, **triage.model_dump()}
    with MEMORY_PATH.open("a") as fh:
        fh.write(json.dumps(record) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("issue", nargs="?",
                    help="owner/repo#number, e.g. OpenMinion/openminion#1")
    ap.add_argument("--text", help="Triage raw issue text instead")
    ap.add_argument("--agent", default=None,
                    help="Configured OpenMinion agent id")
    args = ap.parse_args()
    try:
        if args.text:
            triage, source = triage_text(args.text, args.agent), "text"
        elif args.issue and "#" in args.issue:
            repo, num = args.issue.rsplit("#", 1)
            triage = triage_issue(repo, int(num), args.agent)
            source = args.issue
        else:
            ap.error("give owner/repo#number or --text")
    except ProviderError as exc:
        print(f"provider failed: {exc.code}: {exc.message}")
        return 1
    print(triage.model_dump_json(indent=2))
    remember(source, triage)
    print(f"[memory] appended to {MEMORY_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
