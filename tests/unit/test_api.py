"""Gateway behaviour with a fake provider (no Ollama needed)."""

import json

import pytest
from fakes import FakeProvider
from fastapi.testclient import TestClient

from laop.api import create_app
from laop.config import Settings
from laop.inference import ProviderUnavailableError

TOKEN = "test-token-0123456789abcdef"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def make(provider=None, **overrides):
    settings = Settings(_env_file=None, api_token=TOKEN, **overrides)
    provider = provider or FakeProvider()
    return TestClient(create_app(settings, provider)), provider


def chat_body(text="hello there world", **kw):
    return {"messages": [{"role": "user", "content": text}], **kw}


def sse(resp) -> list[tuple[str, dict]]:
    events = []
    for block in resp.text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    return events


# ---- public endpoints ---------------------------------------------------------------


def test_health_is_public():
    client, _ = make()
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert len(r.headers["x-request-id"]) == 32


def test_ready_reflects_provider_and_default_model():
    client, _ = make()
    assert client.get("/ready").status_code == 200
    client, _ = make(FakeProvider(healthy=False))
    r = client.get("/ready")
    assert r.status_code == 503 and r.json()["checks"] == {"provider": False, "default_model": False}
    client, _ = make(FakeProvider(models=["other:1b"]))
    assert client.get("/ready").json()["checks"] == {"provider": True, "default_model": False}


def test_api_browser_disabled():
    client, _ = make()
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


def test_web_client_served_with_csp():
    client, _ = make()
    r = client.get("/")
    assert r.status_code == 200 and "<title>LAOP</title>" in r.text
    assert "default-src 'none'" in r.headers["content-security-policy"]
    assert client.get("/app.js").status_code == 200


# ---- authentication -------------------------------------------------------------------


@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Bearer wrong"}, {"Authorization": f"Token {TOKEN}"}]
)
def test_v1_requires_valid_token(headers):
    client, provider = make()
    assert client.get("/v1/models", headers=headers).status_code == 401
    r = client.post("/v1/chat", json=chat_body(), headers=headers)
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthorized"
    assert r.headers["www-authenticate"] == "Bearer"
    assert provider.calls == []


def test_models_lists_default():
    client, _ = make()
    r = client.get("/v1/models", headers=AUTH)
    assert r.status_code == 200
    assert r.json()["default"] == "qwen3:8b"
    assert r.json()["models"][0]["context_length"] == 32768


# ---- chat -----------------------------------------------------------------------------------


def test_chat_non_streaming():
    client, provider = make()
    r = client.post("/v1/chat", json=chat_body(stream=False, max_tokens=2), headers=AUTH)
    assert r.status_code == 200
    body = r.json()
    assert body["message"] == {"role": "assistant", "content": "hello there "}
    assert body["finish_reason"] == "length"
    assert body["usage"]["completion_tokens"] == 2
    assert body["request_id"] == r.headers["x-request-id"]
    model, _, options = provider.calls[0]
    assert model == "qwen3:8b" and options.max_tokens == 2 and options.num_ctx == 8192
    assert options.think is False


def test_chat_streaming_sse():
    client, provider = make()
    with client.stream("POST", "/v1/chat", json=chat_body(), headers=AUTH) as r:
        r.read()
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    events = sse(r)
    assert events[0][0] == "start" and events[0][1]["model"] == "qwen3:8b"
    assert "".join(d["text"] for e, d in events if e == "token") == "hello there world "
    assert events[-1][0] == "done" and events[-1][1]["finish_reason"] == "stop"
    assert provider.closed_streams == 1


def test_client_request_id_is_echoed_and_sanitised():
    client, _ = make()
    rid = "abc12345-trace"
    assert client.get("/health", headers={"X-Request-ID": rid}).headers["x-request-id"] == rid
    bad = client.get("/health", headers={"X-Request-ID": "evil\r\nset-cookie"}).headers["x-request-id"]
    assert bad != "evil\r\nset-cookie" and len(bad) == 32


def test_max_tokens_cap_enforced():
    client, provider = make(max_tokens_cap=100, default_max_tokens=50)
    r = client.post("/v1/chat", json=chat_body(max_tokens=101), headers=AUTH)
    assert r.status_code == 422 and "cap" in r.json()["error"]["message"]
    assert provider.calls == []


def test_validation_errors_do_not_echo_content():
    client, _ = make()
    secret = "my private prompt text"
    r = client.post("/v1/chat", json={"messages": [{"role": "hacker", "content": secret}]}, headers=AUTH)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "invalid_request"
    assert secret not in r.text
    r = client.post("/v1/chat", json={**chat_body(), "unexpected": 1}, headers=AUTH)
    assert r.status_code == 422


def test_body_size_limit_declared_and_chunked():
    client, provider = make(max_request_bytes=2048)
    big = chat_body("x" * 5000)
    r = client.post("/v1/chat", json=big, headers=AUTH)
    assert r.status_code == 413 and r.json()["error"]["code"] == "request_too_large"

    def chunks():
        data = json.dumps(big).encode()
        for i in range(0, len(data), 512):
            yield data[i : i + 512]

    r = client.post("/v1/chat", content=chunks(), headers={**AUTH, "Content-Type": "application/json"})
    assert r.status_code == 413
    assert provider.calls == []


def test_unknown_model():
    client, _ = make()
    r = client.post("/v1/chat", json=chat_body(model="nope:1b", stream=False), headers=AUTH)
    assert r.status_code == 404 and r.json()["error"]["code"] == "model_not_found"
    with client.stream("POST", "/v1/chat", json=chat_body(model="nope:1b"), headers=AUTH) as s:
        s.read()
    assert sse(s)[-1] == (
        "error",
        {
            "code": "model_not_found",
            "message": "model 'nope:1b' is not available",
            "request_id": s.headers["x-request-id"],
        },
    )


def test_model_name_validated():
    client, provider = make()
    for bad in ("a b", "x;rm", "m\nX", "q" * 129):
        assert client.post("/v1/chat", json=chat_body(model=bad), headers=AUTH).status_code == 422
    assert provider.calls == []


def test_provider_unavailable_maps_to_503():
    client, _ = make(FakeProvider(fail_with=ProviderUnavailableError("inference runtime unreachable")))
    r = client.post("/v1/chat", json=chat_body(stream=False), headers=AUTH)
    assert r.status_code == 503 and r.json()["error"]["code"] == "provider_unavailable"


def test_rate_limit():
    client, _ = make(rate_limit_per_minute=2)
    assert client.get("/v1/models", headers=AUTH).status_code == 200
    assert client.get("/v1/models", headers=AUTH).status_code == 200
    r = client.get("/v1/models", headers=AUTH)
    assert r.status_code == 429 and "retry-after" in r.headers


def test_generation_slot_released_after_each_request():
    # With no queue allowed, a leaked slot would make the second request fail with 429.
    client, provider = make(max_concurrent_generations=1, max_queued_generations=0)
    for _ in range(3):
        with client.stream("POST", "/v1/chat", json=chat_body(), headers=AUTH) as r:
            r.read()
        assert r.status_code == 200
        assert client.post("/v1/chat", json=chat_body(stream=False), headers=AUTH).status_code == 200
    client2, _ = make(FakeProvider(models=["qwen3:8b"]), max_queued_generations=0)
    assert (
        client2.post("/v1/chat", json=chat_body(model="nope:1b", stream=False), headers=AUTH).status_code
        == 404
    )
    assert client2.post("/v1/chat", json=chat_body(stream=False), headers=AUTH).status_code == 200
    assert provider.max_active_seen == 1


def test_provider_closed_on_shutdown():
    settings = Settings(_env_file=None, api_token=TOKEN)
    provider = FakeProvider()
    with TestClient(create_app(settings, provider)):
        pass
    assert provider.closed


def test_create_app_refuses_insecure_config():
    with pytest.raises(ValueError):
        create_app(Settings(_env_file=None, api_token=""), FakeProvider())
    with pytest.raises(ValueError):
        create_app(Settings(_env_file=None, api_token=TOKEN, host="0.0.0.0"), FakeProvider())
