"""Minimal OpenAI-compatible chat server backed by a local GGUF model.

Lets OpenMinion's `custom-openai-compatible` provider run fully offline
against llama.cpp — no API key, no cloud. Implements just enough of
POST /v1/chat/completions (plus GET /v1/models) for agent runtimes,
including OpenAI-style tool_calls parsed from the model's reply.

Usage:
    pip install llama-cpp-python
    python -m triageminion.local_model_server --model model.gguf --port 8899
"""

from __future__ import annotations

import argparse
import json
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_llm = None
_model_name = "local-gguf"


def _load(model_path: str, threads: int, ctx: int):
    global _llm
    from llama_cpp import Llama

    _llm = Llama(model_path=model_path, n_ctx=ctx, n_threads=threads,
                 verbose=False)
    return _llm


_TOOL_CALL_RE = re.compile(
    r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.DOTALL)


def _parse_tool_calls(text: str, tools: list | None):
    """Extract tool calls from Gemma/Qwen-style <tool_call>{json}</tool_call>."""
    if not tools:
        return text, None
    names = {t["function"]["name"] for t in tools}
    calls = []
    for i, m in enumerate(_TOOL_CALL_RE.finditer(text)):
        try:
            obj = json.loads(m.group(1))
        except json.JSONDecodeError:
            continue
        name = obj.get("name") or obj.get("function")
        if name not in names:
            continue
        args = obj.get("arguments", obj.get("parameters", {}))
        if not isinstance(args, str):
            args = json.dumps(args)
        calls.append({
            "id": f"call_{i}",
            "type": "function",
            "function": {"name": name, "arguments": args},
        })
    if not calls:
        return text, None
    cleaned = _TOOL_CALL_RE.sub("", text).strip()
    return cleaned, calls


def _tools_system_suffix(tools: list | None, tool_choice) -> str:
    if not tools:
        return ""
    lines = [
        "\n\nYou can call tools. To call one, reply with exactly:",
        '<tool_call>{"name": "<tool_name>", "arguments": {<json args>}}</tool_call>',
        "Available tools:",
    ]
    for t in tools:
        fn = t["function"]
        lines.append(f"- {fn['name']}: {fn.get('description', '')} "
                     f"parameters={json.dumps(fn.get('parameters', {}))}")
    if isinstance(tool_choice, dict):
        forced = tool_choice.get("function", {}).get("name")
        if forced:
            lines.append(f"You MUST call the tool '{forced}' first.")
    return "\n".join(lines)


def _chat(body: dict) -> dict:
    messages = list(body.get("messages", []))
    tools = body.get("tools")
    suffix = _tools_system_suffix(tools, body.get("tool_choice"))
    if suffix:
        if messages and messages[0].get("role") == "system":
            messages[0] = {**messages[0],
                           "content": str(messages[0].get("content", "")) + suffix}
        else:
            messages.insert(0, {"role": "system", "content": suffix.strip()})
    # llama.cpp chat templates dislike the OpenAI 'tool' role name variants;
    # normalise tool results into user turns the model can read.
    norm = []
    for m in messages:
        if m.get("role") == "tool":
            norm.append({"role": "user",
                         "content": f"Tool result: {m.get('content', '')}"})
        elif m.get("role") == "assistant" and m.get("tool_calls"):
            calls = "; ".join(
                f"{c['function']['name']}({c['function']['arguments']})"
                for c in m["tool_calls"])
            norm.append({"role": "assistant",
                         "content": (m.get("content") or "") +
                         f"\n<tool_call>{calls}</tool_call>"})
        else:
            content = m.get("content", "")
            if isinstance(content, list):  # content parts -> plain text
                content = "\n".join(p.get("text", "") for p in content
                                    if isinstance(p, dict))
            norm.append({"role": m.get("role", "user"), "content": content})
    # Gemma templates require strict user/assistant alternation after an
    # optional system turn: merge consecutive same-role messages.
    # Gemma templates have no system role: fold it into the first user turn.
    sys_text = "\n\n".join(m["content"] for m in norm if m["role"] == "system")
    norm = [m for m in norm if m["role"] != "system"]
    if sys_text:
        if norm and norm[0]["role"] == "user":
            norm[0] = {"role": "user",
                       "content": sys_text + "\n\n" + norm[0]["content"]}
        else:
            norm.insert(0, {"role": "user", "content": sys_text})
    merged: list[dict] = []
    for m in norm:
        if merged and merged[-1]["role"] == m["role"] and m["role"] != "system":
            merged[-1]["content"] += "\n\n" + m["content"]
        else:
            merged.append(dict(m))
    if merged and merged[0]["role"] == "assistant":
        merged.insert(0, {"role": "user", "content": "(continue)"})
    norm = merged
    out = _llm.create_chat_completion(
        messages=norm,
        max_tokens=min(body.get("max_tokens") or 512, 512),
        temperature=body.get("temperature", 0.2),
        stop=body.get("stop"),
    )
    choice = out["choices"][0]
    text = choice["message"].get("content") or ""
    text, calls = _parse_tool_calls(text, tools)
    message = {"role": "assistant", "content": text or None}
    if calls:
        message["tool_calls"] = calls
    return {
        "id": "chatcmpl-local",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": _model_name,
        "choices": [{
            "index": 0,
            "message": message,
            "finish_reason": "tool_calls" if calls else
                             choice.get("finish_reason", "stop"),
        }],
        "usage": out.get("usage", {}),
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # keep demo output clean
        pass

    def _send(self, code: int, obj: dict):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.rstrip("/").endswith("/models"):
            self._send(200, {"object": "list", "data": [
                {"id": _model_name, "object": "model", "owned_by": "local"}]})
        else:
            self._send(404, {"error": {"message": "not found"}})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        if "chat/completions" in self.path:
            try:
                self._send(200, _chat(body))
            except Exception as exc:  # surface, don't hang the agent
                self._send(500, {"error": {"message": str(exc)}})
        else:
            self._send(404, {"error": {"message": "not found"}})


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model", required=True, help="Path to a .gguf model")
    ap.add_argument("--port", type=int, default=8899)
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--ctx", type=int, default=8192)
    ap.add_argument("--name", default="local-gguf")
    args = ap.parse_args()
    global _model_name
    _model_name = args.name
    _load(args.model, args.threads, args.ctx)
    print(f"serving {_model_name} on http://127.0.0.1:{args.port}/v1",
          flush=True)
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
