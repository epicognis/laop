"""Unit tests for the stdlib-only benchmark helpers (no Ollama required)."""

import json

import ollama_baseline as ob
import pytest


def _run(**overrides) -> ob.RunResult:
    base = dict(
        model="m",
        num_ctx=4096,
        workload="short",
        cold=False,
        ttft_s=0.2,
        total_s=3.0,
        load_s=0.0,
        prompt_tokens=20,
        prompt_tok_per_s=500.0,
        gen_tokens=256,
        gen_tok_per_s=80.0,
        size_bytes=100,
        size_vram_bytes=100,
    )
    base.update(overrides)
    return ob.RunResult(**base)


def test_throughput_handles_zero_duration():
    assert ob.throughput(100, 0) == 0.0
    assert ob.throughput(100, 2 * 10**9) == 50.0


@pytest.mark.parametrize(
    ("values", "pct", "expected"),
    [([1.0], 90, 1.0), ([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 90, 9), ([3, 1, 2], 50, 2), ([5, 1], 100, 5)],
)
def test_percentile_nearest_rank(values, pct, expected):
    assert ob.percentile(values, pct) == expected


def test_percentile_rejects_empty():
    with pytest.raises(ValueError):
        ob.percentile([], 50)


def test_fully_on_gpu_detects_offload():
    assert _run().fully_on_gpu
    assert not _run(size_vram_bytes=60).fully_on_gpu
    assert not _run(size_bytes=0, size_vram_bytes=0).fully_on_gpu


def test_summarise_reports_median_and_offload():
    runs = [_run(gen_tok_per_s=v) for v in (70.0, 80.0, 90.0)] + [_run(size_vram_bytes=10)]
    s = ob.summarise(runs)
    assert s["runs"] == 4
    assert s["gen_tok_per_s"]["median"] == 80.0
    assert s["all_fully_on_gpu"] is False


def test_build_prompt_is_unique_per_nonce():
    assert ob.build_prompt(4000, 1) != ob.build_prompt(4000, 2)
    assert ob.build_prompt(32, 1) != ob.build_prompt(32, 2)


def test_build_prompt_scales_with_target():
    short, long = ob.build_prompt(32), ob.build_prompt(4000)
    assert len(short) < 200
    assert 12_000 <= len(long) <= 20_000  # ~4 chars/token


class _FakeResponse:
    def __init__(self, lines):
        self._lines = [json.dumps(x).encode() + b"\n" for x in lines]

    def __iter__(self):
        return iter(self._lines)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_generate_parses_stream(monkeypatch):
    client = ob.Ollama("http://x")
    chunks = [
        {"response": "", "done": False},
        {"response": "Hi", "done": False},
        {"response": "", "done": True, "eval_count": 2, "eval_duration": 10**9},
    ]
    monkeypatch.setattr(client, "_post", lambda path, body: _FakeResponse(chunks))
    ttft, total, final = client.generate("m", "p", 4096, 8)
    assert 0 <= ttft <= total
    assert final["eval_count"] == 2


def test_generate_raises_on_server_error(monkeypatch):
    client = ob.Ollama("http://x")
    monkeypatch.setattr(client, "_post", lambda path, body: _FakeResponse([{"error": "model not found"}]))
    with pytest.raises(RuntimeError, match="model not found"):
        client.generate("m", "p", 4096, 8)
