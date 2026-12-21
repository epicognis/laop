"""Test doubles for the inference contract."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from laop.inference import (
    ChatMessage,
    GenerationOptions,
    GenerationResult,
    InferenceError,
    ModelInfo,
    ModelNotFoundError,
    ProviderHealth,
    StreamChunk,
    Usage,
)
from laop.inference.base import collect


class FakeProvider:
    """Deterministic provider: echoes the last user message word by word."""

    name = "fake"

    def __init__(
        self,
        models=("qwen3:8b",),
        healthy=True,
        fail_with: InferenceError | None = None,
        delay_s: float = 0.0,
    ):
        self.models = list(models)
        self.healthy = healthy
        self.fail_with = fail_with
        self.delay_s = delay_s
        self.calls: list[tuple[str, list[ChatMessage], GenerationOptions]] = []
        self.active = 0
        self.max_active_seen = 0
        self.closed_streams = 0
        self.closed = False

    async def health(self) -> ProviderHealth:
        return ProviderHealth(ok=self.healthy, provider=self.name, version="test")

    async def list_models(self) -> list[ModelInfo]:
        return [
            ModelInfo(id=m, family="fake", parameter_size="8B", quantization="Q4", context_length=32768)
            for m in self.models
        ]

    async def capabilities(self, model: str) -> ModelInfo:
        for m in await self.list_models():
            if m.id == model:
                return m
        raise ModelNotFoundError(f"model {model!r} is not available")

    async def stream(
        self, model: str, messages: list[ChatMessage], options: GenerationOptions
    ) -> AsyncIterator[StreamChunk]:
        self.calls.append((model, messages, options))
        if model not in self.models:
            raise ModelNotFoundError(f"model {model!r} is not available")
        if self.fail_with:
            raise self.fail_with
        self.active += 1
        self.max_active_seen = max(self.max_active_seen, self.active)
        try:
            words = messages[-1].content.split()[: options.max_tokens]
            for w in words:
                if self.delay_s:
                    await asyncio.sleep(self.delay_s)
                yield StreamChunk(text=w + " ")
            finish = "length" if len(messages[-1].content.split()) > options.max_tokens else "stop"
            yield StreamChunk(
                done=True,
                finish_reason=finish,
                usage=Usage(prompt_tokens=5, completion_tokens=len(words), generation_s=0.5, total_s=0.6),
            )
        finally:
            self.active -= 1
            self.closed_streams += 1

    async def generate(
        self, model: str, messages: list[ChatMessage], options: GenerationOptions
    ) -> GenerationResult:
        return await collect(self.stream(model, messages, options), model)

    async def aclose(self) -> None:
        self.closed = True
