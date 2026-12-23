"""Thin wrapper over the Google Gen AI SDK plus error classification."""
from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from google import genai
from google.genai import errors, types


class ErrorKind(StrEnum):
    RATE_LIMIT = "rate_limit"
    QUOTA = "quota_exhausted"
    INVALID_KEY = "invalid_credentials"
    AUTH = "authentication"
    NETWORK = "network"
    SERVER = "server"
    INVALID_REQUEST = "invalid_request"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Classified:
    kind: ErrorKind
    retry_after: float | None = None


def classify_error(exc: BaseException) -> Classified:
    if isinstance(exc, errors.APIError):
        details = json.dumps(exc.details, default=str) if exc.details else ""
        text = f"{exc.status} {exc.message} {details}".lower()
        match = re.search(r'"retrydelay":\s*"(\d+(?:\.\d+)?)s"', text)
        retry = float(match.group(1)) if match else None
        code = exc.code
        if code == 429:
            daily = "perday" in text or "per day" in text or "daily" in text
            return Classified(ErrorKind.QUOTA if daily else ErrorKind.RATE_LIMIT, retry)
        if code == 401 or "api_key_invalid" in text or "api key not valid" in text \
                or "api key expired" in text:
            return Classified(ErrorKind.INVALID_KEY)
        if code == 403:
            return Classified(ErrorKind.AUTH)
        if code and code >= 500:
            return Classified(ErrorKind.SERVER, retry)
        if code and 400 <= code < 500:
            return Classified(ErrorKind.INVALID_REQUEST)
        return Classified(ErrorKind.UNKNOWN)
    module = type(exc).__module__.split(".")[0]
    if isinstance(exc, (TimeoutError, ConnectionError, OSError, asyncio.TimeoutError)) \
            or module in {"httpx", "httpx2", "httpcore", "httpcore2", "aiohttp"}:
        return Classified(ErrorKind.NETWORK)
    return Classified(ErrorKind.UNKNOWN)


class GenerativeClient(Protocol):
    async def generate(self, api_key: str, prompt: str, system: str, schema: dict) -> str: ...


class GeminiClient:
    def __init__(self, model: str, timeout_seconds: int = 60) -> None:
        self.model = model
        self.timeout_ms = timeout_seconds * 1000

    async def generate(self, api_key: str, prompt: str, system: str, schema: dict) -> str:
        # Retries are handled by our key manager, so SDK retries are disabled.
        options = types.HttpOptions(timeout=self.timeout_ms,
                                    retry_options=types.HttpRetryOptions(attempts=1))
        client = genai.Client(api_key=api_key, http_options=options)
        try:
            response = await client.aio.models.generate_content(
                model=self.model, contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system, temperature=0.4,
                    response_mime_type="application/json", response_json_schema=schema))
            return response.text or ""
        finally:
            await client.aio.aclose()
