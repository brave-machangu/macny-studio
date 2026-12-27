"""Structured-output client for the local Ollama server.

- POST {base}/api/chat with stream=false, think=false and ``format`` = JSON schema.
- The reply is parsed and validated with Pydantic, then with an optional domain validator.
- At most ``max_attempts`` (≤ 2) requests. Connection failures are not retried.
- Cancellation: pass an ``asyncio.Event``; setting it aborts the in-flight request.
- Never substitutes results: on failure it returns ``ok=False`` and the caller decides on a
  *labelled* fallback.
"""

import asyncio
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.core.canonical import canonical_json, sha256_hex

T = TypeVar("T", bound=BaseModel)

OUTCOME_SUCCESS = "success"
OUTCOME_INVALID = "invalid_output"
OUTCOME_TIMEOUT = "timeout"
OUTCOME_UNAVAILABLE = "unavailable"
OUTCOME_CANCELLED = "cancelled"
OUTCOME_HTTP_ERROR = "http_error"


class LLMCancelled(Exception):
    pass


@dataclass
class LLMResult[T: BaseModel]:
    ok: bool
    outcome: str
    attempts: int
    duration_ms: int
    prompt_sha256: str
    schema_name: str
    model: str
    value: T | None = None
    errors: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class LLMConfig:
    base_url: str = "http://localhost:11434"
    model: str = "qwen3:1.7b"
    timeout_seconds: float = 60.0
    keep_alive: str = "30m"
    temperature: float = 0.3
    num_predict: int = 400
    max_attempts: int = 2


class OllamaClient:
    def __init__(self, config: LLMConfig, transport: httpx.AsyncBaseTransport | None = None):
        if not 1 <= config.max_attempts <= 2:
            raise ValueError("max_attempts must be 1 or 2")
        self.config = config
        self._transport = transport

    def _payload(self, schema: dict, system: str, user: str) -> dict:
        return {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": False,
            "think": False,
            "format": schema,
            "keep_alive": self.config.keep_alive,
            "options": {
                "temperature": self.config.temperature,
                "num_ctx": 4096,
                "num_predict": self.config.num_predict,
            },
        }

    @staticmethod
    def _with_feedback(payload: dict, user: str, problem: str) -> dict:
        """Second attempt: same request plus one short correction note."""
        note = f"\n\nYour previous answer was rejected ({problem}). Follow every rule exactly."
        messages = [payload["messages"][0], {"role": "user", "content": user + note}]
        return {**payload, "messages": messages}

    async def _post(self, client: httpx.AsyncClient, payload: dict, cancel: asyncio.Event | None):
        request = asyncio.ensure_future(client.post("/api/chat", json=payload))
        if cancel is None:
            return await request
        waiter = asyncio.ensure_future(cancel.wait())
        done, _ = await asyncio.wait({request, waiter}, return_when=asyncio.FIRST_COMPLETED)
        if request in done:
            waiter.cancel()
            return request.result()
        request.cancel()
        raise LLMCancelled()

    async def generate(
        self,
        model_cls: type[T],
        *,
        system: str,
        user: str,
        validator: Callable[[T], list[str]] | None = None,
        cancel: asyncio.Event | None = None,
    ) -> LLMResult[T]:
        schema = model_cls.model_json_schema()
        payload = self._payload(schema, system, user)
        prompt_hash = sha256_hex(
            canonical_json(
                {"model": self.config.model, "messages": payload["messages"], "format": schema}
            )  # fmt: skip
        )
        started = time.perf_counter()
        errors: list[str] = []
        attempts = 0
        outcome = OUTCOME_INVALID

        def result(ok: bool, out: str, value: T | None = None) -> LLMResult[T]:
            return LLMResult(
                ok=ok,
                outcome=out,
                attempts=attempts,
                duration_ms=int((time.perf_counter() - started) * 1000),
                prompt_sha256=prompt_hash,
                schema_name=model_cls.__name__,
                model=self.config.model,
                value=value,
                errors=errors[-4:],
            )

        async with httpx.AsyncClient(
            base_url=self.config.base_url,
            timeout=self.config.timeout_seconds,
            transport=self._transport,
        ) as client:
            while attempts < self.config.max_attempts:
                attempts += 1
                try:
                    resp = await self._post(client, payload, cancel)
                except LLMCancelled:
                    errors.append("cancelled by operator")
                    return result(False, OUTCOME_CANCELLED)
                except httpx.TimeoutException:
                    errors.append(
                        f"attempt {attempts}: timeout after {self.config.timeout_seconds}s"
                    )
                    outcome = OUTCOME_TIMEOUT
                    continue
                except httpx.TransportError as exc:
                    errors.append(f"attempt {attempts}: unavailable ({type(exc).__name__})")
                    return result(False, OUTCOME_UNAVAILABLE)
                if resp.status_code != 200:
                    errors.append(f"attempt {attempts}: HTTP {resp.status_code}")
                    outcome = OUTCOME_HTTP_ERROR
                    continue
                try:
                    content = resp.json()["message"]["content"]
                    value = model_cls.model_validate(json.loads(content))
                except (KeyError, TypeError, ValueError, ValidationError) as exc:
                    errors.append(f"attempt {attempts}: schema validation failed ({_brief(exc)})")
                    outcome = OUTCOME_INVALID
                    payload = self._with_feedback(payload, user, _brief(exc))
                    continue
                problems = validator(value) if validator else []
                if problems:
                    errors.append(f"attempt {attempts}: policy validation failed ({problems[0]})")
                    outcome = OUTCOME_INVALID
                    payload = self._with_feedback(payload, user, str(problems[0]))
                    continue
                return result(True, OUTCOME_SUCCESS, value)
        return result(False, outcome)


def _brief(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        first = exc.errors()[0]
        return f"{'.'.join(map(str, first['loc']))}: {first['msg']}"[:160]
    return type(exc).__name__
