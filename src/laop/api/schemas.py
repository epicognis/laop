"""Versioned request/response contracts for the HTTP API (v1)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    messages: list[Message] = Field(min_length=1, max_length=200)
    model: str | None = Field(default=None, max_length=128, pattern=r"^[A-Za-z0-9._:/-]+$")
    stream: bool = True
    max_tokens: int | None = Field(default=None, ge=1)
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    num_ctx: int | None = Field(default=None, ge=512, le=131072)
    seed: int | None = None


class UsageOut(BaseModel):
    prompt_tokens: int
    completion_tokens: int
    load_s: float
    prompt_s: float
    generation_s: float
    total_s: float
    generation_tok_per_s: float


class ChatResponse(BaseModel):
    request_id: str
    model: str
    message: Message
    finish_reason: str | None
    usage: UsageOut


class ModelOut(BaseModel):
    id: str
    family: str
    parameter_size: str
    quantization: str
    context_length: int | None
    size_bytes: int
    capabilities: list[str]


class ModelsResponse(BaseModel):
    default: str
    models: list[ModelOut]


class ErrorBody(BaseModel):
    code: str
    message: str
    request_id: str | None = None


class ErrorResponse(BaseModel):
    error: ErrorBody
