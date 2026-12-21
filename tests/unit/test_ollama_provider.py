"""OllamaProvider against a mocked HTTP transport (no Ollama needed)."""

import json

import httpx
import pytest

from laop.inference import (
    ChatMessage,
    GenerationOptions,
    InferenceError,
    ModelNotFoundError,
    OllamaProvider,
    ProviderUnavailableError,
)

MSGS = [ChatMessage("user", "hi")]
OPTS = GenerationOptions(max_tokens=16, temperature=0.0, num_ctx=4096, seed=7)

TAGS = {
    "models": [
        {
            "name": "qwen3:8b",
            "size": 5_225_388_164,
            "details": {
                "family": "qwen3",
                "parameter_size": "8.2B",
                "quantization_level": "Q4_K_M",
                "context_length": 40960,
            },
            "capabilities": ["completion", "tools", "thinking"],
        }
    ]
}


def ndjson(*objs) -> bytes:
    return b"".join(json.dumps(o).encode() + b"\n" for o in objs)


def provider(handler) -> OllamaProvider:
    return OllamaProvider("http://ollama.test", transport=httpx.MockTransport(handler))


async def drain(p, model="qwen3:8b"):
    return [c async for c in p.stream(model, MSGS, OPTS)]


async def test_stream_yields_content_and_final_usage():
    seen = {}

    def handler(req: httpx.Request):
        seen["body"] = json.loads(req.content)
        return httpx.Response(
            200,
            content=ndjson(
                {"message": {"role": "assistant", "content": "", "thinking": "hmm"}, "done": False},
                {"message": {"role": "assistant", "content": "Hel"}, "done": False},
                {"message": {"role": "assistant", "content": "lo"}, "done": False},
                {
                    "message": {"role": "assistant", "content": ""},
                    "done": True,
                    "done_reason": "stop",
                    "prompt_eval_count": 10,
                    "eval_count": 2,
                    "eval_duration": 500_000_000,
                    "total_duration": 1_000_000_000,
                },
            ),
        )

    chunks = await drain(provider(handler))
    assert "".join(c.text for c in chunks) == "Hello"  # thinking text is not user-visible
    final = chunks[-1]
    assert final.done and final.finish_reason == "stop"
    assert final.usage.completion_tokens == 2
    assert final.usage.generation_tok_per_s == pytest.approx(4.0)

    body = seen["body"]
    assert body["model"] == "qwen3:8b" and body["stream"] is True and body["think"] is False
    assert body["options"] == {"num_predict": 16, "temperature": 0.0, "num_ctx": 4096, "seed": 7}
    assert body["messages"] == [{"role": "user", "content": "hi"}]


async def test_generate_collects_text():
    def handler(req):
        return httpx.Response(
            200,
            content=ndjson(
                {"message": {"content": "ok"}, "done": False},
                {"message": {"content": ""}, "done": True, "done_reason": "length", "eval_count": 1},
            ),
        )

    result = await provider(handler).generate("qwen3:8b", MSGS, OPTS)
    assert result.text == "ok" and result.finish_reason == "length" and result.model == "qwen3:8b"


async def test_unknown_model_maps_to_model_not_found():
    p = provider(lambda req: httpx.Response(404, json={"error": "model 'nope' not found"}))
    with pytest.raises(ModelNotFoundError):
        await drain(p, "nope")


async def test_mid_stream_error_raises_without_leaking_detail():
    p = provider(
        lambda req: httpx.Response(
            200,
            content=ndjson({"message": {"content": "a"}, "done": False}, {"error": "CUDA OOM at /secret"}),
        )
    )
    with pytest.raises(InferenceError) as exc:
        await drain(p)
    assert "secret" not in str(exc.value)


async def test_truncated_stream_is_an_error():
    p = provider(
        lambda req: httpx.Response(200, content=ndjson({"message": {"content": "a"}, "done": False}))
    )
    with pytest.raises(InferenceError, match="without completion"):
        await drain(p)


async def test_connection_failure_maps_to_unavailable():
    def handler(req):
        raise httpx.ConnectError("refused")

    p = provider(handler)
    with pytest.raises(ProviderUnavailableError):
        await drain(p)
    health = await p.health()
    assert health.ok is False


async def test_health_and_models():
    def handler(req: httpx.Request):
        if req.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.40.16"})
        if req.url.path == "/api/tags":
            return httpx.Response(200, json=TAGS)
        return httpx.Response(404)

    p = provider(handler)
    assert (await p.health()).version == "0.40.16"
    (m,) = await p.list_models()
    assert (m.id, m.quantization, m.context_length) == ("qwen3:8b", "Q4_K_M", 40960)
    assert "thinking" in m.capabilities
    assert (await p.capabilities("qwen3:8b")).family == "qwen3"
    with pytest.raises(ModelNotFoundError):
        await p.capabilities("missing:1b")
