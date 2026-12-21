# LAOP — Local AI Orchestration Platform

A privately hosted, remotely reachable AI platform running on a single home workstation.
The LLM is a replaceable inference service; the engineering investment is the
orchestration, retrieval and persistent-context layers around it.

**Current phase: 0 — host qualification and bootstrap (awaiting approval for Phase 1).**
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
uv sync                       # creates .venv with dev tools; no system-wide installs
cp .env.example .env          # then edit; .env is git-ignored
uv run pytest                 # unit tests (no GPU or Ollama needed)
```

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
src/laop/        application package (subpackages added per phase)
tests/           unit / integration / acceptance tests
benchmarks/      reproducible workload scripts; results/ holds sanitized results only
scripts/         read-only host qualification, later operational helpers
docs/            architecture, roadmap, security, ADRs
```

## License

MIT
