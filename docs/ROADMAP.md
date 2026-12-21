# Roadmap

Each phase ends with a demo, a test report, rollback instructions and owner approval.

| Phase | Work | Exit gate | Status |
|---|---|---|---|
| 0 | Host qualification, repo bootstrap, baseline measurements | Inventory, GPU in WSL, disk/network findings, approved design | done (approved 2026-12-20) |
| 1 | Inference adapter, FastAPI, streaming, minimal client, private remote access | Local + remote phone/laptop request succeeds; unauthorized access fails; no public ports | **local complete; remote pending Tailscale** |
| 2 | Orchestration, session state, queue, cancellation, structured traces | Reproducible multi-session tests, bounded generation, failure recovery | |
| 3 | Ingestion, CPU embeddings, PostgreSQL/pgvector, hybrid retrieval, citations | Known-answer corpus tests, attribution, deletion/reindex tests | |
| 4 | Persistent context and memory policies | Budget enforced, recovery after restart, provenance and deletion tests | |
| 5 | Agent state machines, restricted tools, approval, recovery | Multi-agent demo, denied unauthorized tool calls, bounded execution | |
| 6 | Performance, reliability, operating-cost qualification | Benchmark report, 24 h unattended run, evidence-based hardware recommendation | |

## Phase 0 — findings (2026-12-20)

### Host

| Item | Finding |
|---|---|
| CPU | Xeon E5-1620 v4, 4C/8T, 3.5 GHz, AVX2/FMA (no AVX-512) |
| RAM | 64 GB DDR4-2133, 4×16 GB (quad channel); WSL limited to 56 GB by `.wslconfig` |
| GPU | RTX 5060 Ti 16 GB, driver 595.97, CUDA 13.2 visible in WSL; ~1.4 GB used by Windows desktop at idle |
| OS | **Windows 10 Pro 19045** (brief assumed Windows 11); WSL 3.0.5, kernel 6.18, Ubuntu 24.04, NAT networking |
| Storage | C: SSD 1 TB (253 GB free, hosts the WSL VHDX), D: SSD 1 TB (99 GB free), E: HDD 3 TB (1.3 TB free), USB SSD 1 TB; all report Healthy |
| Power | AC standby = never; S3 and hibernate available |
| Tooling | Python 3.12.3, uv 0.9.5, git 2.43; **missing**: docker, psql, tailscale (Windows and WSL), nvcc (not needed) |
| Inference | Ollama 0.40.16 as a WSL systemd service on `127.0.0.1:11434`, models in `~/models/ollama`: qwen3:8b, llama3.1:8b, gemma4:12b, gpt-oss:20b |

### Baseline: qwen3:8b Q4_K_M, Ollama 0.40.16, 256 output tokens, 3 warm runs (medians)

| num_ctx | Prompt tokens | TTFT median (p90) | Prompt processing | Generation | Fully on GPU |
|---|---|---|---|---|---|
| 4096 | 40 | 0.05 s (0.06) | ~1.5k tok/s | 68 tok/s | yes |
| 4096 | 1.6k | 0.75 s (0.82) | 3.6k tok/s | 68 tok/s | yes |
| 8192 | 3.1k | 1.48 s (1.54) | 3.6k tok/s | 65 tok/s | yes |
| 16384 | 6.3k | 2.83 s (3.46) | 3.4k tok/s | 65 tok/s | yes |
| 32768 | 12.6k | 6.19 s (6.85) | 2.9k tok/s | 54 tok/s | yes |

Cold load (model from page cache) ~4 s; from disk after idle ~14 s. VRAM used with the
model loaded at 32K context: ~11.2 GB of 16.3 GB (includes the desktop's share).

Against the provisional targets: generation ≥25 tok/s ✔ (54–74), warm short-prompt
TTFT <3 s ✔, no CPU offload ✔ through 32K context.

### Risks and open items

1. **Duplicate Ollama.** A Windows Ollama app (`ollama.exe`) also runs and listens on Windows
   `127.0.0.1:11434`. It is idle but would compete for VRAM if used, and it shadows WSL's
   localhost forwarding for that port. Recommendation: owner disables its autostart; LAOP uses only the WSL service.
2. **Windows 10 is out of mainstream support.** Keep exposure to loopback + tailnet only.
3. **WSL disk headroom is C:'s 253 GB**, not the 919 GB the VHDX reports. Adequate for Phase 1–3; monitor.
4. **Tailscale is not installed.** Installing it (Windows) is required for Phase 1 remote access and needs approval.
5. Not yet validated: behaviour after Windows reboot (does WSL + Ollama start without login?), network loss, GPU contention while gaming.

## Phase 1 — status

### Implemented

- `laop.config`: settings from env / `~/.config/laop/env`; refuses to start without a token or on a non-loopback bind.
- `laop.inference`: `InferenceProvider` protocol and `OllamaProvider` (`/api/chat` streaming, health, models,
  capabilities; error mapping; closing the stream cancels generation; reasoning "thinking" text not exposed).
- `laop.api`: `/health`, `/ready`, `/v1/models`, `/v1/chat` (SSE or JSON); bearer auth, body-size limit,
  rate limit, `max_tokens` cap, single-slot generation gate with bounded queue, request IDs, structured errors.
- Clients: `laop-chat` CLI; single-page web chat served at `/`.
- `scripts/check_exposure.sh` for binding and remote-exposure checks.

Deviation: clients live in the package (`laop.cli`, `laop/api/static`) rather than a top-level `clients/`
directory, so they install with the project and share its pinned dependencies.

### Verified (2026-12-20)

| Check | Result |
|---|---|
| Unit tests (mocked provider and HTTP transport) | 63 passed |
| Live tests against Ollama (`-m live`) | 5 passed |
| Gateway, Ollama bind | `127.0.0.1` only (`check_exposure.sh`) |
| Host LAN IP `:8000` / `:11434` | unreachable |
| Windows `localhost:8000` → WSL gateway | works (basis for `tailscale serve`) |
| No / wrong token | 401; `/docs`, `/openapi.json` → 404 |
| CLI streaming, one-shot and `--models` | works; 48 tok/s on a 31-token reply incl. overhead |
| Real client disconnect mid-generation | GPU idle within 1 s; next request served in 0.18 s |
| Access log contains prompt text | no |

### Remaining for the exit gate (owner actions)

1. Install Tailscale for Windows (<https://tailscale.com/download/windows> or `winget install tailscale.tailscale`)
   and sign in. Install the Tailscale app on the phone and laptop with the same account.
2. In the tailnet admin console, enable MagicDNS and HTTPS certificates (needed by `tailscale serve`).
3. Start the gateway in WSL: `cd /mnt/c/home/laop && uv run laop`.
4. In Windows PowerShell: `tailscale serve --bg http://127.0.0.1:8000`, then `tailscale serve status` for the URL.
5. Phone (on mobile data, Tailscale on): open the URL, enter the token from `~/.config/laop/env`, chat.
6. Laptop: `scripts/check_exposure.sh <host-tailscale-ip> https://<machine>.<tailnet>.ts.net` → all PASS.
7. Phone with Tailscale **off**: the URL must not load.

Rollback: `tailscale serve reset`; stop `uv run laop`; optionally uninstall Tailscale. No other host changes were made.

### Not in Phase 1

Session persistence, server-side history and multi-request orchestration are Phase 2.
Startup on boot is manual until approved (Phase 1 operation: start `uv run laop` by hand).
