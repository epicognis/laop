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

- Bearer-token authentication on all `/v1` routes; constant-time comparison.
- Request size limits, rate limits, generation timeouts and `max_tokens` caps.
- Structured errors that never echo secrets or stack traces to clients.

## Secrets and data

- Secrets in `.env` (git-ignored) or the environment; `.env.example` holds names only.
- No model weights, corpora, databases, traces or raw qualification output in Git.
- Logs record IDs, timings and sizes, not full prompts, unless debug tracing is explicitly enabled locally.
- No cloud LLM calls by default; any external provider requires explicit opt-in.

## Model and tool safety

- Model output and retrieved documents are untrusted input.
- Tools: schema validation, allowlist, least privilege, approval for consequential actions, read-only first.

## Known host risk

The host runs Windows 10 (build 19045), which is past end of mainstream support.
Keeping the attack surface to loopback + tailnet matters more as a result.
