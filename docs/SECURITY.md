# Security

Scope: private single-user pilot, not a public or multi-tenant service.

## Network exposure

| Component | Bind | Reachable from |
|---|---|---|
| Ollama API | `127.0.0.1:11434` (WSL) | local processes only |
| PostgreSQL (Phase 3) | `127.0.0.1:5432` | local processes only |
| LAOP gateway | `127.0.0.1:8000` | tailnet devices via a private proxy |

- No router port forwarding. No Tailscale Funnel. Tailnet ACLs restrict which devices reach the gateway.
- Every exposure claim is verified by a test from an unauthorized client (Phase 1 exit gate).

## Application controls

- Bearer-token authentication on all `/v1` routes; constant-time comparison. The gateway refuses to
  start without a token of at least 16 characters, or on a non-loopback address unless explicitly overridden.
- Body-size limit (enforced before parsing, including chunked uploads), global rate limit,
  `max_tokens` cap, one active generation with a bounded wait queue, provider timeouts.
- Structured errors that never echo secrets, submitted values or stack traces to clients.
- OpenAPI/docs endpoints disabled. Web client served with a strict CSP (`default-src 'none'`, scripts from self only).
- Access log: request ID, method, path, status, duration. No headers, query strings, bodies or prompts.
- Client disconnects cancel the upstream generation (verified: GPU idle within 1 s, slot released).

## Secrets and data

- Secrets in `~/.config/laop/env` (Linux filesystem, mode 600) or the environment; `.env.example` holds names only.
  Avoid `.env` files under `/mnt/c`: they are world-readable from WSL and readable by Windows processes.
- No model weights, corpora, databases, traces or raw qualification output in Git.
- Logs record IDs, timings and sizes, not full prompts, unless debug tracing is explicitly enabled locally.
- No cloud LLM calls by default; any external provider requires explicit opt-in.

## Model and tool safety

- Model output and retrieved documents are untrusted input.
- Tools: schema validation, allowlist, least privilege, approval for consequential actions, read-only first.

## Known host risk

The host runs Windows 10 (build 19045), which is past end of mainstream support.
Keeping the attack surface to loopback + tailnet matters more as a result.
