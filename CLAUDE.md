# CLAUDE.md

LAOP: a private, remotely reachable local AI platform. The LLM is a replaceable service;
orchestration, retrieval and context management are the core. Single-user pilot.

Design: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · Phases and current status:
[docs/ROADMAP.md](docs/ROADMAP.md) · Security: [docs/SECURITY.md](docs/SECURITY.md) ·
Decisions: [docs/adr/](docs/adr/)

## Commands

```bash
uv sync                          # project venv (.venv); never pip install system-wide
uv run laop                      # gateway on 127.0.0.1:8000 (config: ~/.config/laop/env)
uv run laop-chat                 # streaming CLI
uv run pytest                    # unit tests; live tests excluded by default
uv run pytest -m live            # integration tests against local Ollama
uv run ruff check . && uv run ruff format --check .
scripts/qualify_wsl.sh           # read-only host check
scripts/check_exposure.sh        # loopback-only binding check (args: <host-ip> <serve-url> from another device)
python3 benchmarks/ollama_baseline.py --model qwen3:8b --out ~/.local/share/laop/benchmarks/x.json
```

## Working rules

- Work one phase at a time. At each phase boundary report tests, measurements, changes and risks; wait for owner approval.
- Small, reviewable commits. Do not push without approval.
- Repository is public and holds functional code only: no model weights, corpora, databases,
  traces, raw benchmark output, qualification dumps, archives or personal material.
  Runtime data goes in `~/.local/share/laop` (Linux filesystem).
- Simple, inspectable Python with explicit typed interfaces; no agent frameworks. Add services only when measured need exists.
- Unit tests use mocks; anything touching Ollama/GPU/DB is marked `live`. Never claim a test passed without running it.

## Security constraints

- Ollama and PostgreSQL bind to loopback only; never expose them remotely.
- Remote access only via Tailscale (no Funnel, no port forwarding). Gateway requires a bearer token.
- No secrets in Git, logs or prompts. No cloud LLM calls by default.
- Model output and retrieved text are untrusted. Agents get allowlisted, least-privilege tools; no unrestricted shell/filesystem/network.
- Never, without approval: install system-wide software, change firewall/network/Windows power settings,
  download large models, delete or migrate data.
