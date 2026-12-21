"""Live tests against the local Ollama service. Run with: uv run pytest -m live

Uses LAOP_OLLAMA_URL / LAOP_DEFAULT_MODEL if set (default qwen3:8b on 127.0.0.1:11434).
"""

import os
import time

import pytest
from fastapi.testclient import TestClient

from laop.api import create_app
from laop.config import Settings
from laop.inference import ChatMessage, GenerationOptions, ModelNotFoundError, OllamaProvider

pytestmark = pytest.mark.live

URL = os.environ.get("LAOP_OLLAMA_URL", "http://127.0.0.1:11434")
MODEL = os.environ.get("LAOP_DEFAULT_MODEL", "qwen3:8b")
TOKEN = "live-test-token-0123456789"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
SHORT = GenerationOptions(max_tokens=24, temperature=0.0, num_ctx=4096, seed=1)


@pytest.fixture
async def provider():
    p = OllamaProvider(URL, timeout_s=120)
    if not (await p.health()).ok:
        pytest.skip(f"Ollama not reachable at {URL}")
    yield p
    await p.aclose()


async def test_health_and_model_present(provider):
    h = await provider.health()
    assert h.ok and h.version
    info = await provider.capabilities(MODEL)
    assert info.quantization and info.context_length


async def test_stream_generates_bounded_output(provider):
    chunks = [c async for c in provider.stream(MODEL, [ChatMessage("user", "Count from 1 to 100.")], SHORT)]
    final = chunks[-1]
    assert final.done
    assert final.usage.completion_tokens <= SHORT.max_tokens
    assert final.finish_reason == "length"
    assert "".join(c.text for c in chunks).strip()


async def test_unknown_model(provider):
    with pytest.raises(ModelNotFoundError):
        _ = [c async for c in provider.stream("does-not-exist:1b", [ChatMessage("user", "hi")], SHORT)]


def _app():
    settings = Settings(
        _env_file=None, api_token=TOKEN, ollama_url=URL, default_model=MODEL, default_num_ctx=4096
    )
    return TestClient(create_app(settings))


def test_gateway_end_to_end_stream():
    with _app() as client:
        if client.get("/ready").status_code != 200:
            pytest.skip("gateway not ready (Ollama or default model missing)")
        body = {
            "messages": [{"role": "user", "content": "Reply with the single word: pong"}],
            "max_tokens": 16,
        }
        with client.stream("POST", "/v1/chat", json=body, headers=AUTH) as r:
            text = r.read().decode()
        assert r.status_code == 200
        assert "event: token" in text and "event: done" in text


def test_abandoned_stream_frees_the_generation_slot():
    """Closing a long stream early must cancel generation and release the single GPU slot."""
    with _app() as client:
        if client.get("/ready").status_code != 200:
            pytest.skip("gateway not ready")
        long_body = {
            "messages": [{"role": "user", "content": "Write a 2000-word essay on rivers."}],
            "max_tokens": 2000,
        }
        with client.stream("POST", "/v1/chat", json=long_body, headers=AUTH) as r:
            for line in r.iter_lines():
                if line.startswith("event: token"):
                    break  # abandon after the first token
        start = time.perf_counter()
        short = {"messages": [{"role": "user", "content": "Say hi"}], "max_tokens": 8, "stream": False}
        resp = client.post("/v1/chat", json=short, headers=AUTH)
        elapsed = time.perf_counter() - start
        assert resp.status_code == 200
        # 2000 tokens at ~65 tok/s would take ~30 s if the first generation kept running.
        assert elapsed < 10, f"second request waited {elapsed:.1f}s; first generation not cancelled?"
