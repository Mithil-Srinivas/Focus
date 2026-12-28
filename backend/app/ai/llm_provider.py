"""Replaceable local LLM inference provider interface (llama.cpp / Ollama compatible)."""

import json
import logging
import re
from typing import Any, Protocol

import httpx

logger = logging.getLogger(__name__)

_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)
_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


class LLMUnavailableError(RuntimeError):
    """Raised when the local LLM server is unreachable, times out, or returns invalid JSON."""


class LLMProvider(Protocol):
    """Abstract contract allowing llama.cpp, Ollama, or any local OpenAI-compatible server."""

    def is_configured(self) -> bool: ...

    async def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> dict[str, Any]: ...


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Extract and parse a JSON object cleanly from LLM output.

    Tolerates reasoning `<think>...</think>` tags (Qwen3.5 / LFM3) and markdown fences.
    """
    text = _THINK_BLOCK_RE.sub("", raw_text).strip()
    if not text:
        raise LLMUnavailableError("LLM returned empty response.")

    # Direct parse first.
    if text.startswith("{"):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

    # Fenced code block fallback.
    fence = _JSON_BLOCK_RE.search(text)
    if fence:
        try:
            parsed = json.loads(fence.group(1))
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

    # Outer brace slice fallback for small quantized models adding stray preamble text.
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(text[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError as exc:
            raise LLMUnavailableError("LLM output was not valid JSON.") from exc

    raise LLMUnavailableError("LLM output did not contain a JSON object.")


class OpenAICompatibleLLMProvider:
    """Client for local OpenAI-compatible inference servers (llama.cpp server, Ollama /v1)."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str = "",
        timeout_seconds: float = 45.0,
        max_tokens: int = 512,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.strip().rstrip("/")
        self._model = model.strip() or "qwen2.5-1.5b-instruct"
        self._api_key = api_key.strip()
        self._timeout = timeout_seconds
        self._max_tokens = max_tokens
        self._transport = transport

    def is_configured(self) -> bool:
        return bool(self._base_url)

    async def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> dict[str, Any]:
        if not self.is_configured():
            raise LLMUnavailableError("LLM_BASE_URL is not configured.")

        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        payload: dict[str, Any] = {
            "model": self._model,
            "temperature": 0.2,
            "max_tokens": self._max_tokens,
            "stream": False,
            "response_format": {"type": "json_object"},
            # Prevent reasoning models (LFM3 / Qwen3.5) from burning max_tokens in reasoning_content.
            "chat_template_kwargs": {"enable_thinking": False},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }

        url = f"{self._base_url}/chat/completions"
        try:
            async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
                response = await client.post(url, headers=headers, json=payload)
                # Retry cleanly if an older server rejects response_format or chat_template_kwargs.
                if response.status_code == 400:
                    fallback_payload = {
                        k: v
                        for k, v in payload.items()
                        if k not in ("response_format", "chat_template_kwargs")
                    }
                    response = await client.post(url, headers=headers, json=fallback_payload)
        except httpx.TimeoutException as exc:
            logger.warning("Local LLM request timed out (url=%s)", url)
            raise LLMUnavailableError("Local LLM timed out.") from exc
        except httpx.TransportError as exc:
            logger.warning("Local LLM unreachable (url=%s)", url)
            raise LLMUnavailableError("Local LLM server is unreachable.") from exc

        if response.status_code < 200 or response.status_code >= 300:
            raise LLMUnavailableError(f"Local LLM returned HTTP {response.status_code}.")

        try:
            data = response.json()
            message = data["choices"][0]["message"]
            content = message.get("content")
            reasoning_content = message.get("reasoning_content")
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMUnavailableError("Malformed response from local LLM server.") from exc

        if not isinstance(content, str) or not content.strip():
            if isinstance(reasoning_content, str) and reasoning_content.strip():
                raise LLMUnavailableError(
                    "LLM exhausted max_tokens inside reasoning_content; disable thinking (--reasoning-budget 0) or increase LLM_MAX_TOKENS."
                )
            raise LLMUnavailableError("LLM returned empty message content.")

        return extract_json_object(content)
