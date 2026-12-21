# ADR 0001: Modular monolith with a provider-neutral inference interface

Status: accepted (Phase 0)

## Context
One host, one GPU, one user. Distributed services would add operational cost with no measured benefit.

## Decision
A single Python process (FastAPI) holds the gateway, orchestration, context, retrieval and
tool modules behind typed interfaces. The inference runtime (Ollama) and, later, PostgreSQL
are the only other processes. All model access goes through `InferenceProvider`; model-specific
prompt formatting lives in adapters. Reuse the existing WSL Ollama service rather than install another runtime.

## Consequences
Simple to run and debug. Module boundaries must be enforced by interfaces, not process walls.
A llama.cpp adapter or extra workers can be added later if measurements justify it.
