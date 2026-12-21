"""Ollama adapter for the InferenceProvider contract (uses /api/chat)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import asdict

import httpx

from .base import (
    ChatMessage,
    GenerationOptions,
    GenerationResult,
    InferenceError,
    ModelInfo,
    ModelNotFoundError,
    ProviderHealth,
    ProviderTimeoutError,
    ProviderUnavailableError,
    StreamChunk,
    Usage,
    collect,
)

_NS = 1e9


def _usage(final: dict) -> Usage:
    return Usage(
        prompt_tokens=final.get("prompt_eval_count", 0),
        completion_tokens=final.get("eval_count", 0),
        load_s=final.get("load_duration", 0) / _NS,
        prompt_s=final.get("prompt_eval_duration", 0) / _NS,
        generation_s=final.get("eval_duration", 0) / _NS,
        total_s=final.get("total_duration", 0) / _NS,
    )


def _model_info(entry: dict) -> ModelInfo:
    d = entry.get("details") or {}
    return ModelInfo(
        id=entry.get("name") or entry.get("model", ""),
        family=d.get("family", ""),
        parameter_size=d.get("parameter_size", ""),
        quantization=d.get("quantization_level", ""),
        context_length=d.get("context_length"),
        size_bytes=int(entry.get("size", 0)),
        capabilities=tuple(entry.get("capabilities") or ()),
    )


class OllamaProvider:
    name = "ollama"

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434",
        timeout_s: float = 300.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        # Connect quickly; allow long gaps between streamed tokens up to timeout_s.
        timeout = httpx.Timeout(timeout_s, connect=5.0)
        self._client = httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=timeout, transport=transport)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _get(self, path: str) -> dict:
        try:
            resp = await self._client.get(path)
        except httpx.TimeoutException as e:
            raise ProviderTimeoutError("inference runtime timed out") from e
        except httpx.HTTPError as e:
            raise ProviderUnavailableError("inference runtime unreachable") from e
        if resp.status_code != 200:
            raise InferenceError(f"runtime returned HTTP {resp.status_code}")
        return resp.json()

    async def health(self) -> ProviderHealth:
        try:
            version = (await self._get("/api/version")).get("version", "")
        except InferenceError as e:
            return ProviderHealth(ok=False, provider=self.name, detail=str(e))
        return ProviderHealth(ok=True, provider=self.name, version=version)

    async def list_models(self) -> list[ModelInfo]:
        return [_model_info(m) for m in (await self._get("/api/tags")).get("models", [])]

    async def capabilities(self, model: str) -> ModelInfo:
        for info in await self.list_models():
            if info.id == model:
                return info
        raise ModelNotFoundError(f"model {model!r} is not available")

    def _payload(self, model: str, messages: list[ChatMessage], options: GenerationOptions) -> dict:
        opts: dict = {"num_predict": options.max_tokens, "temperature": options.temperature}
        if options.num_ctx:
            opts["num_ctx"] = options.num_ctx
        if options.seed is not None:
            opts["seed"] = options.seed
        return {
            "model": model,
            "messages": [asdict(m) for m in messages],
            "stream": True,
            "think": options.think,
            "options": opts,
        }

    async def stream(
        self, model: str, messages: list[ChatMessage], options: GenerationOptions
    ) -> AsyncIterator[StreamChunk]:
        """Yield user-visible text chunks. Closing the iterator closes the HTTP
        stream, which makes Ollama stop generating (cancellation)."""
        payload = self._payload(model, messages, options)
        try:
            async with self._client.stream("POST", "/api/chat", json=payload) as resp:
                if resp.status_code != 200:
                    body = (await resp.aread()).decode(errors="replace")
                    if resp.status_code == 404 or "not found" in body:
                        raise ModelNotFoundError(f"model {model!r} is not available")
                    raise InferenceError(f"runtime returned HTTP {resp.status_code}")
                async for line in resp.aiter_lines():
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    if "error" in data:
                        raise InferenceError("runtime reported an error during generation")
                    text = (data.get("message") or {}).get("content", "")
                    if data.get("done"):
                        yield StreamChunk(
                            text=text, done=True, finish_reason=data.get("done_reason"), usage=_usage(data)
                        )
                        return
                    if text:
                        yield StreamChunk(text=text)
        except httpx.TimeoutException as e:
            raise ProviderTimeoutError("inference runtime timed out") from e
        except httpx.HTTPError as e:
            raise ProviderUnavailableError("inference runtime unreachable") from e
        raise InferenceError("stream ended without completion")

    async def generate(
        self, model: str, messages: list[ChatMessage], options: GenerationOptions
    ) -> GenerationResult:
        return await collect(self.stream(model, messages, options), model)
