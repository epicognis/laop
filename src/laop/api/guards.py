"""Request guards: request IDs, body-size limit, authentication, rate and concurrency limits."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
import time
import uuid
from collections import deque
from collections.abc import Callable

from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = logging.getLogger("laop.access")

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


class ApiError(Exception):
    """An error with a stable code that is safe to return to clients."""

    def __init__(self, status: int, code: str, message: str, headers: dict[str, str] | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.headers = status, code, message, headers


def _json_error(status: int, code: str, message: str, request_id: str | None) -> tuple[dict, bytes]:
    body = json.dumps({"error": {"code": code, "message": message, "request_id": request_id}}).encode()
    return {
        "type": "http.response.start",
        "status": status,
        "headers": [(b"content-type", b"application/json"), (b"x-request-id", (request_id or "").encode())],
    }, body


class RequestContextMiddleware:
    """Assigns a request ID, enforces the body-size limit, sets security headers and
    writes one access-log line per request (no bodies, no headers, no prompts)."""

    def __init__(self, app: ASGIApp, max_body_bytes: int) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers") or [])
        incoming = headers.get(b"x-request-id", b"").decode(errors="ignore")
        request_id = incoming if _REQUEST_ID_RE.match(incoming) else uuid.uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id
        start = time.perf_counter()
        status_holder = {"status": 0}

        declared = headers.get(b"content-length")
        if declared is not None and declared.isdigit() and int(declared) > self.max_body_bytes:
            await self._reject_too_large(send, request_id, status_holder)
            self._log(scope, request_id, status_holder["status"], start)
            return

        # Read the whole body up front (bodies are small and capped), so an oversized
        # chunked upload is rejected before any handler sees it; then replay it.
        chunks: list[bytes] = []
        received = 0
        while True:
            message = await receive()
            if message["type"] != "http.request":  # client disconnected
                self._log(scope, request_id, 499, start)
                return
            body = message.get("body", b"")
            received += len(body)
            if received > self.max_body_bytes:
                await self._reject_too_large(send, request_id, status_holder)
                self._log(scope, request_id, 413, start)
                return
            chunks.append(body)
            if not message.get("more_body", False):
                break

        replayed = False

        async def replay_receive() -> Message:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": b"".join(chunks), "more_body": False}
            return await receive()  # later calls: disconnect detection while streaming

        async def wrapped_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                status_holder["status"] = message["status"]
                hdrs = list(message.get("headers") or [])
                hdrs += [
                    (b"x-request-id", request_id.encode()),
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"cache-control", b"no-store"),
                ]
                message = {**message, "headers": hdrs}
            await send(message)

        try:
            await self.app(scope, replay_receive, wrapped_send)
        finally:
            self._log(scope, request_id, status_holder["status"] or 500, start)

    async def _reject_too_large(self, send: Send, request_id: str, holder: dict) -> None:
        start, body = _json_error(413, "request_too_large", "request body too large", request_id)
        holder["status"] = 413
        await send(start)
        await send({"type": "http.response.body", "body": body})

    @staticmethod
    def _log(scope: Scope, request_id: str, status: int, start: float) -> None:
        log.info(
            "request_id=%s method=%s path=%s status=%s duration_ms=%.0f",
            request_id,
            scope.get("method"),
            scope.get("path"),
            status,
            (time.perf_counter() - start) * 1000,
        )


def check_bearer(authorization: str | None, expected: str) -> None:
    """Constant-time bearer-token check. Raises ApiError(401) on failure."""
    scheme, _, token = (authorization or "").partition(" ")
    if (
        scheme.lower() != "bearer"
        or not token
        or not secrets.compare_digest(token.encode(), expected.encode())
    ):
        raise ApiError(401, "unauthorized", "missing or invalid bearer token", {"WWW-Authenticate": "Bearer"})


class RateLimiter:
    """Sliding-window limiter (single-user pilot: one global window)."""

    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic) -> None:
        self.per_minute = per_minute
        self.clock = clock
        self._hits: deque[float] = deque()

    def check(self) -> None:
        now = self.clock()
        while self._hits and now - self._hits[0] >= 60:
            self._hits.popleft()
        if len(self._hits) >= self.per_minute:
            retry = max(1, int(60 - (now - self._hits[0])))
            raise ApiError(429, "rate_limited", "too many requests", {"Retry-After": str(retry)})
        self._hits.append(now)


class GenerationGate:
    """Bounds concurrent GPU generations and the number of requests waiting for one."""

    def __init__(self, max_active: int, max_waiting: int) -> None:
        self._sem = asyncio.Semaphore(max_active)
        self._max_waiting = max_waiting
        self._waiting = 0

    @property
    def waiting(self) -> int:
        return self._waiting

    def check_capacity(self) -> None:
        if self._sem.locked() and self._waiting >= self._max_waiting:
            raise ApiError(429, "busy", "generation queue is full", {"Retry-After": "5"})

    async def acquire(self, timeout_s: float) -> None:
        self.check_capacity()
        self._waiting += 1
        try:
            await asyncio.wait_for(self._sem.acquire(), timeout_s)
        except TimeoutError as e:
            raise ApiError(503, "queue_timeout", "timed out waiting for a generation slot") from e
        finally:
            self._waiting -= 1

    def release(self) -> None:
        self._sem.release()
