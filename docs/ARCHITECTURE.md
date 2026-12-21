# Architecture

Status: v0.1, provisional. Decisions are recorded in [adr/](adr/).

## Goals and constraints

- Private, single-user pilot on existing hardware; no new hardware, no mandatory paid cloud services.
- The LLM is replaceable; orchestration, retrieval and context management are the core.
- Preserve the Windows desktop/gaming use of the host. GPU is shared with Windows sessions.
- Remote access only over a private network (Tailscale); never public ports or Funnel.
- Measurable: every phase produces evidence used for later hardware decisions.

## Logical view

```mermaid
flowchart TD
    C[Phone / laptop / CLI] --> N[Tailscale tailnet]
    N --> A[FastAPI gateway - auth, limits]
    A --> O[Orchestration core]
    O --> I[InferenceProvider]
    I --> L[Ollama - loopback only]
    L --> G[RTX 5060 Ti 16 GB]
    O --> X[ContextManager]
    X --> R[Retriever]
    X --> M[MemoryStore]
    R --> D[(PostgreSQL + pgvector)]
    M --> D
    O --> T[ToolRegistry - allowlisted]
    O --> E[TelemetrySink]
```

Logical boundaries are Python modules in one process (modular monolith), plus the
inference runtime and, from Phase 3, a database. Separate services (Redis, workers)
are added only when measurements justify them.

## Runtime model

- Async I/O throughout; bounded queues, timeouts and cancellation on every request.
- One active GPU generation at a time; logical agents share it through a queue.
- Embeddings on CPU initially, to avoid VRAM contention with the generator.
- Raw inference API and database bind to loopback; only the gateway is reachable over the tailnet.

## Core interfaces (to be typed before each subsystem is implemented)

| Interface | Operations | Phase |
|---|---|---|
| `InferenceProvider` | `generate`, `stream`, `capabilities`, `health` | 1 |
| `Orchestrator` | `run`, `cancel`, `resume` | 2 |
| `TelemetrySink` | `emit(event)` | 2 |
| `Retriever` | `ingest`, `retrieve` | 3 |
| `ContextManager` | `assemble`, `budget` | 4 |
| `MemoryStore` | `write`, `query`, `delete` | 4 |
| `ToolRegistry` | `validate`, `authorize`, `execute` | 5 |

Model-specific prompt formatting stays inside provider adapters. Every generation
records model ID, quantization, context limit and runtime options.

## API surface

`GET /health`, `GET /ready`, `GET /v1/models`, `POST /v1/chat` (SSE streaming),
`POST/GET /v1/sessions`. Later: document ingestion, task status, cancellation.
Versioned, structured errors, request/session/correlation IDs. User-visible output
is separate from diagnostic traces.

## Data model (Phase 2+)

Session, message, task, agent state, document, chunk, embedding, memory record,
tool invocation, execution event. Each carries timestamps, provenance, owner,
schema version and retention policy. Derived indexes (chunks, embeddings,
summaries) are rebuildable and deletable. Authoritative source content is kept
distinct from generated summaries and inferred memories.

## Context and agents

The context window is working memory, not the memory system. Memory categories:
working, episodic, semantic, procedural. Context is assembled under an explicit,
measured token budget (relevance, recency, provenance, importance) with output
tokens reserved. Retrieved text is untrusted data, never instructions. Generated
claims are not silently promoted to facts.

Agents are explicit state machines sharing inference: bounded iterations,
deadlines, cancellation, checkpoints. Tools have schemas, allowlists, least
privilege and approval for consequential actions. No unrestricted shell,
filesystem or network access. Research experiments live outside the core.

## Storage placement

Runtime data under `~/.local/share/laop` on the WSL ext4 filesystem (not `/mnt/c`).
The WSL VHDX itself lives on C:, so its real headroom is C:'s free space.
