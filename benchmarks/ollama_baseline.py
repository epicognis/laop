"""Phase 0 inference baseline against a local Ollama server.

Standard library only, so it runs before the project environment exists.

Measures per run: client-side time to first token (TTFT), end-to-end latency,
server-reported load time, prompt-processing and generation throughput, and
whether the model was fully resident in VRAM (detects unintended CPU offload).

    python3 benchmarks/ollama_baseline.py --model qwen3:8b
    python3 benchmarks/ollama_baseline.py --model qwen3:8b --ctx 4096 8192 --repeats 5 \
        --out ~/.local/share/laop/benchmarks/qwen3-8b.json

Results contain only synthetic prompts and timings, but write them outside the
repository unless deliberately sanitized for benchmarks/results/.
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import subprocess
import sys
import time
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

NS = 1e9

# Filler text for long-prompt workloads (synthetic, deterministic).
_FILLER = (
    "The archive contains maintenance logs for a fleet of electric buses. "
    "Each entry records the vehicle number, the date, the battery state of health, "
    "and the technician's notes about brakes, tyres, and charging behaviour. "
)


@dataclass
class RunResult:
    model: str
    num_ctx: int
    workload: str
    cold: bool
    ttft_s: float
    total_s: float
    load_s: float
    prompt_tokens: int
    prompt_tok_per_s: float
    gen_tokens: int
    gen_tok_per_s: float
    size_bytes: int
    size_vram_bytes: int

    @property
    def fully_on_gpu(self) -> bool:
        return self.size_bytes > 0 and self.size_vram_bytes >= self.size_bytes


def build_prompt(target_tokens: int, nonce: int = 0) -> str:
    """Return a prompt of roughly target_tokens tokens (about 4 chars per token).

    The nonce prefix makes each run's prompt unique so the runtime cannot reuse a
    cached KV prefix, which would otherwise inflate prompt-processing throughput.
    """
    prefix = f"[run {nonce}] "
    question = "\n\nSummarise the archive above in three sentences."
    if target_tokens <= 64:
        return prefix + "Explain in one paragraph why the sky appears blue."
    repeats = max(1, (target_tokens * 4) // len(_FILLER))
    return prefix + _FILLER * repeats + question


def throughput(count: int, duration_ns: int) -> float:
    return count / (duration_ns / NS) if duration_ns > 0 else 0.0


def percentile(values: list[float], pct: float) -> float:
    """Nearest-rank percentile; pct in [0, 100]."""
    if not values:
        raise ValueError("no values")
    ordered = sorted(values)
    rank = max(1, round(pct / 100 * len(ordered)))
    return ordered[min(rank, len(ordered)) - 1]


def summarise(results: list[RunResult]) -> dict:
    def stats(field: str) -> dict:
        vals = [getattr(r, field) for r in results]
        return {
            "median": round(statistics.median(vals), 3),
            "p90": round(percentile(vals, 90), 3),
            "min": round(min(vals), 3),
            "max": round(max(vals), 3),
        }

    return {
        "runs": len(results),
        "ttft_s": stats("ttft_s"),
        "total_s": stats("total_s"),
        "prompt_tok_per_s": stats("prompt_tok_per_s"),
        "gen_tok_per_s": stats("gen_tok_per_s"),
        "all_fully_on_gpu": all(r.fully_on_gpu for r in results),
    }


class Ollama:
    def __init__(self, base_url: str, timeout: float = 600.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _post(self, path: str, body: dict):
        req = urllib.request.Request(
            self.base_url + path,
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        return urllib.request.urlopen(req, timeout=self.timeout)

    def _get(self, path: str) -> dict:
        with urllib.request.urlopen(self.base_url + path, timeout=30) as resp:
            return json.load(resp)

    def version(self) -> str:
        return self._get("/api/version").get("version", "unknown")

    def unload(self, model: str) -> None:
        with self._post("/api/generate", {"model": model, "keep_alive": 0}) as resp:
            resp.read()

    def residency(self, model: str) -> tuple[int, int]:
        for m in self._get("/api/ps").get("models", []):
            if m.get("name") == model or m.get("model") == model:
                return int(m.get("size", 0)), int(m.get("size_vram", 0))
        return 0, 0

    def generate(self, model: str, prompt: str, num_ctx: int, num_predict: int) -> tuple[float, float, dict]:
        """Stream a generation. Returns (ttft_s, total_s, final_chunk)."""
        body = {
            "model": model,
            "prompt": prompt,
            "stream": True,
            "think": False,
            "keep_alive": "10m",
            "options": {"num_ctx": num_ctx, "num_predict": num_predict, "temperature": 0, "seed": 1},
        }
        start = time.perf_counter()
        ttft = None
        final: dict = {}
        with self._post("/api/generate", body) as resp:
            for line in resp:
                if not line.strip():
                    continue
                chunk = json.loads(line)
                if "error" in chunk:
                    raise RuntimeError(chunk["error"])
                if ttft is None and chunk.get("response"):
                    ttft = time.perf_counter() - start
                if chunk.get("done"):
                    final = chunk
        total = time.perf_counter() - start
        return (ttft if ttft is not None else total), total, final


def gpu_snapshot() -> str:
    try:
        return subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,driver_version,memory.used,memory.total",
                "--format=csv,noheader",
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unavailable"


def run_one(
    client: Ollama, model: str, num_ctx: int, workload: str, prompt: str, num_predict: int, cold: bool
) -> RunResult:
    ttft, total, final = client.generate(model, prompt, num_ctx, num_predict)
    size, size_vram = client.residency(model)
    return RunResult(
        model=model,
        num_ctx=num_ctx,
        workload=workload,
        cold=cold,
        ttft_s=round(ttft, 3),
        total_s=round(total, 3),
        load_s=round(final.get("load_duration", 0) / NS, 3),
        prompt_tokens=final.get("prompt_eval_count", 0),
        prompt_tok_per_s=round(
            throughput(final.get("prompt_eval_count", 0), final.get("prompt_eval_duration", 0)), 1
        ),
        gen_tokens=final.get("eval_count", 0),
        gen_tok_per_s=round(throughput(final.get("eval_count", 0), final.get("eval_duration", 0)), 1),
        size_bytes=size,
        size_vram_bytes=size_vram,
    )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--model", required=True)
    p.add_argument("--url", default="http://127.0.0.1:11434")
    p.add_argument("--ctx", type=int, nargs="+", default=[4096])
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--num-predict", type=int, default=256)
    p.add_argument("--out", type=Path, help="write JSON results here (keep outside the repo)")
    args = p.parse_args(argv)

    client = Ollama(args.url)
    meta = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "ollama_version": client.version(),
        "gpu_before": gpu_snapshot(),
        "python": platform.python_version(),
        "num_predict": args.num_predict,
        "repeats": args.repeats,
    }
    print(f"Ollama {meta['ollama_version']} | GPU {meta['gpu_before']}", file=sys.stderr)

    report: dict = {"meta": meta, "cases": []}
    nonce = int(time.time())
    for num_ctx in args.ctx:
        # Short prompt plus a long prompt filling ~half the context window.
        workloads = {"short": 32, f"long_{num_ctx // 2}": num_ctx // 2}
        client.unload(args.model)
        cold = True
        for name, target_tokens in workloads.items():
            runs: list[RunResult] = []
            cold_run = None
            for _ in range(args.repeats + (1 if cold else 0)):
                nonce += 1
                prompt = build_prompt(target_tokens, nonce)
                r = run_one(client, args.model, num_ctx, name, prompt, args.num_predict, cold)
                print(
                    f"  ctx={num_ctx:<6} {name:<11} {'cold' if cold else 'warm'} "
                    f"ttft={r.ttft_s:6.2f}s pp={r.prompt_tok_per_s:7.1f}t/s "
                    f"gen={r.gen_tok_per_s:5.1f}t/s gpu={'yes' if r.fully_on_gpu else 'NO'}",
                    file=sys.stderr,
                )
                if cold:
                    cold_run, cold = r, False
                else:
                    runs.append(r)
            report["cases"].append(
                {
                    "num_ctx": num_ctx,
                    "workload": name,
                    "cold_run": asdict(cold_run) if cold_run else None,
                    "summary": summarise(runs),
                    "runs": [asdict(r) for r in runs],
                }
            )
    meta["gpu_after"] = gpu_snapshot()

    text = json.dumps(report, indent=2)
    if args.out:
        args.out.expanduser().parent.mkdir(parents=True, exist_ok=True)
        args.out.expanduser().write_text(text)
        print(f"wrote {args.out}", file=sys.stderr)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
