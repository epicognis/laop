# LAOP — Local AI Orchestration Platform

A privately hosted, remotely reachable AI platform running on a single home workstation.
The LLM is a replaceable inference service; the engineering investment is the
orchestration, retrieval and persistent-context layers around it.

**Current phase: 1 — local inference gateway, streaming clients, private remote access.**
See [docs/ROADMAP.md](docs/ROADMAP.md).

## Design in one paragraph

A modular-monolith FastAPI gateway (authenticated, loopback-bound) fronts a custom
orchestration core. The core talks to the model through a provider-neutral
`InferenceProvider` interface (Ollama first), assembles context under an explicit
token budget from retrieval and persistent memory (PostgreSQL + pgvector from Phase 3),
and runs agents as bounded state machines with allowlisted tools. Remote clients reach
it only over a private Tailscale network. Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Requirements

- Windows host with WSL2 (Ubuntu 24.04 tested) and an NVIDIA GPU visible in WSL (`nvidia-smi`)
- Python 3.12+, [uv](https://docs.astral.sh/uv/)
- Ollama serving on `127.0.0.1:11434` with at least one model pulled

## Setup

```bash
git clone git@github.com:epicognis/laop.git && cd laop
uv sync                       # creates .venv; no system-wide installs
install -d -m 700 ~/.config/laop
install -m 600 .env.example ~/.config/laop/env
sed -i "s|^LAOP_API_TOKEN=.*|LAOP_API_TOKEN=$(python3 -c 'import secrets;print(secrets.token_urlsafe(32))')|" ~/.config/laop/env
uv run pytest                 # unit tests (no GPU or Ollama needed)
uv run pytest -m live         # integration tests against local Ollama
```

## Run

```bash
uv run laop                   # gateway on http://127.0.0.1:8000 (loopback only)
uv run laop-chat              # interactive streaming CLI (reads the token from ~/.config/laop/env)
uv run laop-chat --models
```

Open `http://127.0.0.1:8000/` in a browser for the web chat; it asks for the API token once
and keeps it in that browser's local storage.

### API

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/health` | no | liveness |
| GET | `/ready` | no | Ollama reachable and default model present |
| GET | `/v1/models` | bearer | installed models with quantization and context length |
| POST | `/v1/chat` | bearer | chat; SSE stream (`start`, `token`, `done`, `error`) or JSON with `"stream": false` |

```bash
curl -N -H "Authorization: Bearer $LAOP_API_TOKEN" -H 'Content-Type: application/json' \
  -d '{"messages":[{"role":"user","content":"hello"}],"max_tokens":64}' http://127.0.0.1:8000/v1/chat
```

## Remote access (Tailscale, tailnet only)

The gateway never binds beyond loopback. Windows forwards `localhost:8000` to WSL, and
Tailscale on Windows publishes it to your tailnet over HTTPS:

```powershell
tailscale serve --bg http://127.0.0.1:8000     # tailnet-only HTTPS; never use `funnel`
tailscale serve status
tailscale serve reset                           # rollback
```

Then open `https://<machine>.<tailnet>.ts.net/` on a phone or laptop signed in to the same tailnet.
Verify exposure from another device with `scripts/check_exposure.sh <host-ip> <serve-url>`.

## Host qualification (read-only)

```bash
scripts/qualify_wsl.sh ~/.local/share/laop/qualification       # WSL side
```
```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\qualify_host.ps1   # Windows side
```

## Inference baseline

```bash
python3 benchmarks/ollama_baseline.py --model qwen3:8b --ctx 4096 8192 --repeats 3 \
    --out ~/.local/share/laop/benchmarks/qwen3-8b.json
```

Runtime data (databases, traces, raw benchmark output, models) lives outside the
repository under `~/.local/share/laop` on the Linux filesystem.

## Layout

```text
src/laop/        application package: config, inference/, api/ (incl. static web client), cli
tests/           unit / integration / acceptance tests
benchmarks/      reproducible workload scripts; results/ holds sanitized results only
scripts/         read-only host qualification, later operational helpers
docs/            architecture, roadmap, security, ADRs
```

## License

MIT
