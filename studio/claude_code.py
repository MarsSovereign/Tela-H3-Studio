"""Answer Studio's OpenAI-style chat requests with the locally installed, logged-in Claude Code CLI.

Selected by using BASE_URL as the LLM base URL. No network endpoint is involved: the host name is
only a marker. Claude runs with every tool, hook, plugin and MCP server disabled, so it can read the
request's text and images and write text back, nothing else.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any
from urllib.parse import urlparse

import requests

HOST = "claude-code.local"  # *.local already counts as a keyless local endpoint in app.py
BASE_URL = f"http://{HOST}"
MODELS = ["sonnet", "opus", "haiku"]
MIN_TIMEOUT = 180  # CLI start-up plus thinking is slower than a bare HTTP completion


def handles(url: str) -> bool:
    return (urlparse(url.strip()).hostname or "").lower() == HOST


def _find_cli() -> str:
    npm = Path(os.environ.get("APPDATA", "")) / "npm/node_modules/@anthropic-ai/claude-code/bin/claude.exe"
    native = Path.home() / ".local/bin/claude.exe"
    for p in (npm, native):
        if p.is_file():
            return str(p)
    return shutil.which("claude") or ""


def _to_blocks(content: Any) -> list[dict[str, Any]]:
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    blocks: list[dict[str, Any]] = []
    for part in content or []:
        if part.get("type") == "text":
            blocks.append({"type": "text", "text": part["text"]})
        elif part.get("type") == "image_url":
            m = re.match(r"data:(image/[\w.+-]+);base64,(.+)", part["image_url"]["url"], flags=re.S)
            if not m:
                raise ValueError("only base64 data: images are supported")
            blocks.append({"type": "image", "source": {"type": "base64", "media_type": m[1], "data": m[2]}})
    return blocks


def _response(status: int, body: dict[str, Any] | str) -> requests.Response:
    resp = requests.Response()
    resp.status_code = status
    resp.encoding = "utf-8"
    resp._content = (body if isinstance(body, str) else json.dumps(body)).encode("utf-8")
    return resp


def complete(payload: dict[str, Any], timeout: float) -> requests.Response:
    """Run one chat-completions payload through `claude -p` and wrap the answer as an OpenAI-style response."""
    cli = _find_cli()
    if not cli:
        raise RuntimeError("Claude Code CLI not found")
    model = str(payload.get("model") or "sonnet")
    system = "\n\n".join(m["content"] for m in payload["messages"] if m["role"] == "system")
    blocks = [b for m in payload["messages"] if m["role"] == "user" for b in _to_blocks(m["content"])]
    cmd = [
        cli, "-p", "--model", model, "--effort", "low",
        "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
        "--system-prompt", system or "Reply to the user.",
        "--tools", "", "--safe-mode", "--strict-mcp-config", "--no-session-persistence",
    ]
    # Drop markers of an enclosing Claude session so this is always a plain, logged-in CLI run.
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE") or k == "CLAUDE_CONFIG_DIR"}
    stdin = json.dumps({"type": "user", "message": {"role": "user", "content": blocks}}) + "\n"
    with tempfile.TemporaryDirectory(prefix="tela_claude_") as cwd:
        try:
            proc = subprocess.run(
                cmd, input=stdin, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=max(timeout, MIN_TIMEOUT),
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        except subprocess.TimeoutExpired as exc:
            raise requests.exceptions.Timeout("Claude Code timed out") from exc
    result: dict[str, Any] = {}
    for line in proc.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("type") == "result":
            result = event
    text = str(result.get("result") or "")
    if not result or result.get("is_error") or proc.returncode != 0:
        return _response(502, text or proc.stderr.strip()[-400:] or f"claude exited with {proc.returncode}")
    used = next(iter(result.get("modelUsage") or {}), model)
    return _response(200, {"model": used, "choices": [{"message": {"role": "assistant", "content": text}}]})
