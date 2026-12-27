"""Test doubles for the Ollama HTTP API. Used ONLY in tests; never in the application."""

import asyncio
import json

import httpx

from app.llm.client import LLMConfig, OllamaClient


def chat_response(content: dict | str) -> httpx.Response:
    body = content if isinstance(content, str) else json.dumps(content)
    return httpx.Response(200, json={"message": {"role": "assistant", "content": body}})


def scripted_client(*responses, max_attempts: int = 2, timeout: float = 5.0):
    """Client whose transport returns/raises the given items in order. Records requests."""
    queue = list(responses)
    requests: list[dict] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        item = queue.pop(0) if queue else httpx.Response(500)
        if isinstance(item, Exception):
            raise item
        if callable(item):
            return await item(request)
        return item if isinstance(item, httpx.Response) else chat_response(item)

    client = OllamaClient(
        LLMConfig(base_url="http://stub", max_attempts=max_attempts, timeout_seconds=timeout),
        transport=httpx.MockTransport(handler),
    )
    return client, requests


async def slow(request: httpx.Request) -> httpx.Response:
    await asyncio.sleep(10)
    return httpx.Response(200)


VALID_STRATEGY = {
    "creative_angle": "Breezy Harare summer looks that feel effortless and bright",
    "audience_insight": "Young women want stylish dresses that stay cool in the heat",
    "tone": "warm",
    "opening_hook": "local_pride",
    "middle_beats": ["product", "offer", "price", "dates"],
}
