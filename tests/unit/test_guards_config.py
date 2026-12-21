import asyncio

import pytest

from laop.api.guards import ApiError, GenerationGate, RateLimiter, check_bearer
from laop.config import Settings

TOKEN = "t" * 32


def test_settings_require_token():
    with pytest.raises(ValueError, match="LAOP_API_TOKEN"):
        Settings(_env_file=None, api_token="").check_startup()
    with pytest.raises(ValueError, match="LAOP_API_TOKEN"):
        Settings(_env_file=None, api_token="short").check_startup()
    Settings(_env_file=None, api_token=TOKEN).check_startup()


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "100.64.0.1", "example.com"])
def test_settings_refuse_non_loopback(host):
    with pytest.raises(ValueError, match="non-loopback"):
        Settings(_env_file=None, api_token=TOKEN, host=host).check_startup()
    Settings(_env_file=None, api_token=TOKEN, host=host, allow_non_loopback=True).check_startup()


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1"])
def test_settings_accept_loopback(host):
    Settings(_env_file=None, api_token=TOKEN, host=host).check_startup()


def test_settings_default_tokens_within_cap():
    with pytest.raises(ValueError, match="CAP"):
        Settings(_env_file=None, api_token=TOKEN, default_max_tokens=10, max_tokens_cap=5).check_startup()


def test_token_not_in_repr():
    assert TOKEN not in repr(Settings(_env_file=None, api_token=TOKEN))


@pytest.mark.parametrize(
    "header", [None, "", "Bearer", "Bearer ", f"Basic {TOKEN}", "Bearer wrong", f"Bearer {TOKEN}x"]
)
def test_check_bearer_rejects(header):
    with pytest.raises(ApiError) as exc:
        check_bearer(header, TOKEN)
    assert exc.value.status == 401


def test_check_bearer_accepts_case_insensitive_scheme():
    check_bearer(f"Bearer {TOKEN}", TOKEN)
    check_bearer(f"bearer {TOKEN}", TOKEN)


def test_rate_limiter_window():
    now = [0.0]
    rl = RateLimiter(2, clock=lambda: now[0])
    rl.check()
    rl.check()
    with pytest.raises(ApiError) as exc:
        rl.check()
    assert exc.value.status == 429 and exc.value.headers["Retry-After"] == "60"
    now[0] = 60.0
    rl.check()


async def test_gate_bounds_waiting_and_times_out():
    gate = GenerationGate(max_active=1, max_waiting=1)
    await gate.acquire(1)
    waiter = asyncio.create_task(gate.acquire(5))
    await asyncio.sleep(0)
    assert gate.waiting == 1
    with pytest.raises(ApiError) as exc:
        gate.check_capacity()
    assert exc.value.status == 429
    gate.release()
    await waiter
    gate.release()

    gate2 = GenerationGate(max_active=1, max_waiting=4)
    await gate2.acquire(1)
    with pytest.raises(ApiError) as exc:
        await gate2.acquire(0.01)
    assert exc.value.status == 503 and gate2.waiting == 0
