"""Provider-neutral inference contract.

The orchestration layer depends only on these types. Model- and runtime-specific
details (prompt templates, wire formats) stay inside provider adapters.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Literal, Protocol, runtime_checkable

Role = Literal["system", "user", "assistant"]


@dataclass(frozen=True)
class ChatMessage:
    role: Role
    content: str


@dataclass(frozen=True)
class GenerationOptions:
    max_tokens: int
    temperature: float = 0.7
    num_ctx: int | None = None
    seed: int | None = None
    think: bool = False


@dataclass(frozen=True)
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    load_s: float = 0.0
    prompt_s: float = 0.0
    generation_s: float = 0.0
    total_s: float = 0.0

    @property
    def generation_tok_per_s(self) -> float:
        return self.completion_tokens / self.generation_s if self.generation_s > 0 else 0.0


@dataclass(frozen=True)
class StreamChunk:
    """A piece of user-visible output. The final chunk has done=True and carries usage."""

    text: str = ""
    done: bool = False
    finish_reason: str | None = None
    usage: Usage | None = None


@dataclass(frozen=True)
class GenerationResult:
    text: str
    model: str
    finish_reason: str | None
    usage: Usage


@dataclass(frozen=True)
class ModelInfo:
    """Reproducibility record for a model artifact."""

    id: str
    family: str = ""
    parameter_size: str = ""
    quantization: str = ""
    context_length: int | None = None
    size_bytes: int = 0
    capabilities: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class ProviderHealth:
    ok: bool
    provider: str
    version: str = ""
    detail: str = ""


class InferenceError(Exception):
    """Base class for provider failures. `code` is safe to show to clients."""

    code = "inference_error"


class ModelNotFoundError(InferenceError):
    code = "model_not_found"


class ProviderUnavailableError(InferenceError):
    code = "provider_unavailable"


class ProviderTimeoutError(InferenceError):
    code = "provider_timeout"


@runtime_checkable
class InferenceProvider(Protocol):
    name: str

    async def health(self) -> ProviderHealth: ...

    async def list_models(self) -> list[ModelInfo]: ...

    async def capabilities(self, model: str) -> ModelInfo: ...

    def stream(
        self, model: str, messages: list[ChatMessage], options: GenerationOptions
    ) -> AsyncIterator[StreamChunk]: ...

    async def generate(
        self, model: str, messages: list[ChatMessage], options: GenerationOptions
    ) -> GenerationResult: ...

    async def aclose(self) -> None: ...


async def collect(stream: AsyncIterator[StreamChunk], model: str) -> GenerationResult:
    """Drain a stream into a GenerationResult (shared by providers)."""
    parts: list[str] = []
    finish, usage = None, Usage()
    async for chunk in stream:
        parts.append(chunk.text)
        if chunk.done:
            finish, usage = chunk.finish_reason, chunk.usage or Usage()
    return GenerationResult(text="".join(parts), model=model, finish_reason=finish, usage=usage)
