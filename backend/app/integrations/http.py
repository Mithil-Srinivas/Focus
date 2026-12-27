"""Resilient async HTTP helper for external task platform APIs.

Handles timeouts, bounded retries for transient 5xx/network errors and 429 rate limits,
explicit error mapping, and token-safe logging.
"""

import asyncio
import logging
from typing import Any

import httpx

from app.errors import (
    UpstreamAuthError,
    UpstreamBadResponseError,
    UpstreamNotFoundError,
    UpstreamRateLimitError,
    UpstreamUnavailableError,
)

logger = logging.getLogger(__name__)

_RETRYABLE_STATUSES = {502, 503, 504}


def _parse_retry_after(header_value: str | None) -> float | None:
    if not header_value:
        return None
    try:
        seconds = float(header_value.strip())
        return max(0.0, min(seconds, 60.0))
    except ValueError:
        return None


async def request_json(
    client: httpx.AsyncClient,
    *,
    source: str,
    method: str,
    url: str,
    headers: dict[str, str],
    params: dict[str, Any] | list[tuple[str, str]] | None = None,
    json_body: dict[str, Any] | None = None,
    max_retries: int = 2,
    expect_empty: bool = False,
) -> Any:
    """Perform an upstream HTTP request with explicit error translation.

    Never logs request headers or bodies to prevent leaking credentials or private task data.
    """
    last_exc: Exception | None = None

    for attempt in range(max_retries + 1):
        try:
            response = await client.request(
                method,
                url,
                headers=headers,
                params=params,
                json=json_body,
            )
        except httpx.TimeoutException as exc:
            last_exc = exc
            if attempt < max_retries:
                await asyncio.sleep(0.25 * (2**attempt))
                continue
            logger.warning("Upstream timeout: source=%s method=%s url=%s", source, method, url)
            raise UpstreamUnavailableError(source, f"Request to '{source}' timed out.") from exc
        except httpx.TransportError as exc:
            last_exc = exc
            if attempt < max_retries:
                await asyncio.sleep(0.25 * (2**attempt))
                continue
            logger.warning("Upstream transport error: source=%s method=%s url=%s", source, method, url)
            raise UpstreamUnavailableError(
                source, f"Network error while contacting '{source}'."
            ) from exc

        status = response.status_code

        if 200 <= status < 300:
            if expect_empty or status == 204 or not response.content:
                return None
            try:
                return response.json()
            except ValueError as exc:
                raise UpstreamBadResponseError(
                    source, f"'{source}' returned invalid JSON."
                ) from exc

        if status in (401, 403):
            raise UpstreamAuthError(source)

        if status == 404:
            raise UpstreamNotFoundError(source)

        if status == 429:
            retry_after = _parse_retry_after(response.headers.get("Retry-After"))
            if attempt < max_retries and retry_after is not None and retry_after <= 2.0:
                await asyncio.sleep(retry_after)
                continue
            raise UpstreamRateLimitError(source, retry_after_seconds=retry_after)

        if status in _RETRYABLE_STATUSES:
            if attempt < max_retries:
                await asyncio.sleep(0.25 * (2**attempt))
                continue
            raise UpstreamUnavailableError(
                source, f"'{source}' returned HTTP {status}."
            )

        logger.warning(
            "Upstream HTTP error: source=%s method=%s status=%s",
            source,
            method,
            status,
        )
        raise UpstreamBadResponseError(source, f"'{source}' returned HTTP {status}.")

    raise UpstreamUnavailableError(source) from last_exc
