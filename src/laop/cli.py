"""Streaming terminal client for the LAOP gateway.

    uv run laop-chat                       # interactive; uses LAOP_URL and LAOP_API_TOKEN
    uv run laop-chat "one-shot question"
    uv run laop-chat --models

Commands in interactive mode: /new (clear history), /quit. Ctrl-C stops a reply.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Iterator
from pathlib import Path

import httpx

DEFAULT_URL = "http://127.0.0.1:8000"
USER_ENV_FILE = Path.home() / ".config" / "laop" / "env"


def read_env_file(path: Path) -> dict[str, str]:
    """Minimal KEY=VALUE reader (comments and blank lines ignored)."""
    values: dict[str, str] = {}
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return values
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip("'\"")
    return values


def iter_sse(lines: Iterator[str]) -> Iterator[tuple[str, dict]]:
    """Parse SSE lines into (event, data) pairs."""
    event, data = "message", ""
    for line in lines:
        if line == "":
            if data:
                yield event, json.loads(data)
            event, data = "message", ""
        elif line.startswith("event: "):
            event = line[7:]
        elif line.startswith("data: "):
            data += line[6:]
    if data:
        yield event, json.loads(data)


class Client:
    def __init__(self, url: str, token: str, timeout_s: float = 300.0) -> None:
        self._http = httpx.Client(
            base_url=url.rstrip("/"),
            headers={"Authorization": f"Bearer {token}"},
            timeout=httpx.Timeout(timeout_s, connect=10.0),
        )

    def models(self) -> dict:
        resp = self._http.get("/v1/models")
        _raise_for_error(resp)
        return resp.json()

    def chat_stream(
        self, messages: list[dict], model: str | None, max_tokens: int | None
    ) -> Iterator[tuple[str, dict]]:
        body: dict = {"messages": messages, "stream": True}
        if model:
            body["model"] = model
        if max_tokens:
            body["max_tokens"] = max_tokens
        with self._http.stream("POST", "/v1/chat", json=body) as resp:
            if resp.status_code != 200:
                resp.read()
                _raise_for_error(resp)
            yield from iter_sse(resp.iter_lines())


class ClientError(Exception):
    pass


def _raise_for_error(resp: httpx.Response) -> None:
    if resp.status_code == 200:
        return
    try:
        err = resp.json()["error"]
        msg = f"[{err['code']}] {err['message']}"
    except (ValueError, KeyError, TypeError):
        msg = f"HTTP {resp.status_code}"
    raise ClientError(msg)


def run_turn(client: Client, history: list[dict], model: str | None, max_tokens: int | None) -> str:
    reply: list[str] = []
    try:
        for event, data in client.chat_stream(history, model, max_tokens):
            if event == "token":
                reply.append(data["text"])
                print(data["text"], end="", flush=True)
            elif event == "done":
                u = data["usage"]
                print(
                    f"\n\x1b[2m[{u['completion_tokens']} tok · {u['generation_tok_per_s']} tok/s · "
                    f"{u['total_s']}s · {data['finish_reason']}]\x1b[0m",
                    file=sys.stderr,
                )
            elif event == "error":
                print(f"\n[error {data['code']}] {data['message']}", file=sys.stderr)
    except KeyboardInterrupt:
        print("\n[stopped]", file=sys.stderr)
    return "".join(reply)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="laop-chat", description="Chat with the LAOP gateway.")
    p.add_argument("prompt", nargs="*", help="one-shot prompt; omit for interactive mode")
    p.add_argument("--url", default=os.environ.get("LAOP_URL", DEFAULT_URL))
    p.add_argument("--model")
    p.add_argument("--system", help="system prompt")
    p.add_argument("--max-tokens", type=int)
    p.add_argument("--models", action="store_true", help="list models and exit")
    args = p.parse_args(argv)

    token = os.environ.get("LAOP_API_TOKEN") or read_env_file(USER_ENV_FILE).get("LAOP_API_TOKEN", "")
    if not token:
        print(f"laop-chat: set LAOP_API_TOKEN or add it to {USER_ENV_FILE}", file=sys.stderr)
        return 2
    client = Client(args.url, token)

    try:
        if args.models:
            data = client.models()
            for m in data["models"]:
                mark = "*" if m["id"] == data["default"] else " "
                print(
                    f"{mark} {m['id']:<24} {m['parameter_size']:>6} {m['quantization']:<8} "
                    f"ctx={m['context_length']}"
                )
            return 0

        history: list[dict] = [{"role": "system", "content": args.system}] if args.system else []
        if args.prompt:
            history.append({"role": "user", "content": " ".join(args.prompt)})
            run_turn(client, history, args.model, args.max_tokens)
            print()
            return 0

        print(f"Connected to {args.url}. /new clears history, /quit exits.", file=sys.stderr)
        while True:
            try:
                text = input("\n> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
            if not text:
                continue
            if text == "/quit":
                return 0
            if text == "/new":
                history = history[:1] if args.system else []
                print("[history cleared]", file=sys.stderr)
                continue
            history.append({"role": "user", "content": text})
            reply = run_turn(client, history, args.model, args.max_tokens)
            if reply:
                history.append({"role": "assistant", "content": reply})
            else:
                history.pop()
    except (ClientError, httpx.HTTPError) as e:
        print(f"laop-chat: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
