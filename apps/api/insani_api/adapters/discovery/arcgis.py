"""Paged, read-only access to a public ArcGIS feature layer."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

PAGE_SIZE = 500
MAX_RECORDS = 5000
TIMEOUT_SECONDS = 30.0
USER_AGENT = "open-data-client/0.2"
PAGE_PAUSE_SECONDS = 0.5  # be a polite client
RATE_LIMIT_BACKOFF_SECONDS = (3.0, 10.0)


class SourceUnavailable(RuntimeError):
    """The source could not be read. The run fails; nothing is substituted."""


async def _get_page(client: httpx.AsyncClient, url: str, params: dict[str, Any]) -> dict[str, Any]:
    """One request, backing off and retrying when the service asks us to slow down."""
    for wait in (*RATE_LIMIT_BACKOFF_SECONDS, None):
        try:
            resp = await client.get(url, params=params)
            limited = resp.status_code == 429
            if not limited:
                resp.raise_for_status()
                body = resp.json()
                message = str((body.get("error") or {}).get("message", ""))
                limited = "too many requests" in message.lower()
        except (httpx.HTTPError, ValueError) as exc:
            raise SourceUnavailable(f"Halifax open data request failed: {exc}") from exc
        if not limited:
            if "error" in body:  # ArcGIS reports errors with HTTP 200
                raise SourceUnavailable(f"Halifax open data error: {message}")
            return body
        if wait is None:
            raise SourceUnavailable("Halifax open data is rate-limiting requests; try again later")
        await asyncio.sleep(wait)
    raise AssertionError("unreachable")


async def query_all(
    layer_url: str,
    where: str,
    out_fields: str,
    *,
    centroid: bool = False,
    client: httpx.AsyncClient | None = None,
) -> list[dict[str, Any]]:
    """Every feature matching `where`, fetched sequentially page by page.

    `centroid=True` is for polygon layers: geometry is replaced by its centre point.
    """
    owns = client is None
    client = client or httpx.AsyncClient(timeout=TIMEOUT_SECONDS, headers={"User-Agent": USER_AGENT})
    params: dict[str, Any] = {
        "where": where, "outFields": out_fields, "orderByFields": "OBJECTID",
        "resultRecordCount": PAGE_SIZE, "outSR": 4326, "f": "json",
    }
    if centroid:
        params |= {"returnGeometry": "false", "returnCentroid": "true"}
    features: list[dict[str, Any]] = []
    try:
        offset = 0
        while offset < MAX_RECORDS:
            body = await _get_page(client, f"{layer_url}/query", {**params, "resultOffset": offset})
            page = body.get("features") or []
            features.extend(page)
            if len(page) < PAGE_SIZE and not body.get("exceededTransferLimit"):
                break
            offset += len(page) or PAGE_SIZE
            await asyncio.sleep(PAGE_PAUSE_SECONDS)
    finally:
        if owns:
            await client.aclose()
    return features
