"""Inference providers behind a provider-neutral interface."""

from .base import (
    ChatMessage,
    GenerationOptions,
    GenerationResult,
    InferenceError,
    InferenceProvider,
    ModelInfo,
    ModelNotFoundError,
    ProviderHealth,
    ProviderTimeoutError,
    ProviderUnavailableError,
    StreamChunk,
    Usage,
)
from .ollama import OllamaProvider

__all__ = [
    "ChatMessage",
    "GenerationOptions",
    "GenerationResult",
    "InferenceError",
    "InferenceProvider",
    "ModelInfo",
    "ModelNotFoundError",
    "OllamaProvider",
    "ProviderHealth",
    "ProviderTimeoutError",
    "ProviderUnavailableError",
    "StreamChunk",
    "Usage",
]
