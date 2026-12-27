import asyncio

import httpx
import pytest
from pydantic import BaseModel, ConfigDict, Field

from app.llm.client import LLMConfig, OllamaClient
from tests.llm_stubs import chat_response, scripted_client, slow


class Tagline(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=3, max_length=40)


async def test_success_and_request_shape():
    client, reqs = scripted_client({"text": "Bright summer looks"})
    res = await client.generate(Tagline, system="s", user="u")
    assert res.ok and res.outcome == "success" and res.attempts == 1
    assert res.value == Tagline(text="Bright summer looks")
    body = reqs[0]
    assert body["think"] is False and body["stream"] is False
    assert body["format"]["properties"]["text"]["maxLength"] == 40
    assert body["keep_alive"] == "30m" and body["options"]["num_ctx"] == 4096
    assert len(res.prompt_sha256) == 64


async def test_invalid_then_valid_uses_second_attempt_with_feedback():
    client, reqs = scripted_client("not json", {"text": "Bright summer looks"})
    res = await client.generate(Tagline, system="s", user="u")
    assert res.ok and res.attempts == 2
    assert "rejected" in reqs[1]["messages"][1]["content"]


async def test_schema_violation_twice_fails_without_substitution():
    client, _ = scripted_client({"text": "x"}, {"wrong": "field"})
    res = await client.generate(Tagline, system="s", user="u")
    assert not res.ok and res.outcome == "invalid_output" and res.attempts == 2
    assert res.value is None and len(res.errors) == 2


async def test_policy_validator_rejects_output():
    client, _ = scripted_client({"text": "Free dresses!"}, {"text": "Free again"})
    res = await client.generate(
        Tagline, system="s", user="u",
        validator=lambda v: ["free_offer"] if "free" in v.text.lower() else [],
    )  # fmt: skip
    assert not res.ok and res.outcome == "invalid_output" and "free_offer" in res.errors[-1]


async def test_timeout_is_retried_once_then_reported():
    client, reqs = scripted_client(httpx.ReadTimeout("t"), httpx.ReadTimeout("t"))
    res = await client.generate(Tagline, system="s", user="u")
    assert not res.ok and res.outcome == "timeout" and res.attempts == 2 and len(reqs) == 2


async def test_configured_timeout_against_silent_server():
    """A real TCP server that accepts but never answers: the configured timeout must fire."""

    async def silent(reader, writer):
        await asyncio.sleep(5)
        writer.close()

    server = await asyncio.start_server(silent, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        client = OllamaClient(LLMConfig(base_url=f"http://127.0.0.1:{port}", timeout_seconds=0.2))
        res = await client.generate(Tagline, system="s", user="u")
    finally:
        server.close()
    assert res.outcome == "timeout" and res.attempts == 2 and res.duration_ms < 2000


async def test_unavailable_server_is_not_retried():
    client, reqs = scripted_client(httpx.ConnectError("refused"))
    res = await client.generate(Tagline, system="s", user="u")
    assert not res.ok and res.outcome == "unavailable" and res.attempts == 1


async def test_http_error_outcome():
    client, _ = scripted_client(httpx.Response(500), httpx.Response(503))
    res = await client.generate(Tagline, system="s", user="u")
    assert res.outcome == "http_error" and res.attempts == 2


async def test_cancellation_aborts_inflight_request():
    client, _ = scripted_client(slow)
    cancel = asyncio.Event()
    task = asyncio.create_task(client.generate(Tagline, system="s", user="u", cancel=cancel))
    await asyncio.sleep(0.05)
    cancel.set()
    res = await asyncio.wait_for(task, 1)
    assert res.outcome == "cancelled" and not res.ok


async def test_closed_port_reports_unavailable():
    client = OllamaClient(LLMConfig(base_url="http://127.0.0.1:9", timeout_seconds=1))
    res = await client.generate(Tagline, system="s", user="u")
    assert res.outcome == "unavailable"


def test_more_than_two_attempts_is_refused():
    with pytest.raises(ValueError):
        OllamaClient(LLMConfig(max_attempts=3))


def test_chat_response_helper_shape():
    assert chat_response({"a": 1}).json()["message"]["content"] == '{"a": 1}'
