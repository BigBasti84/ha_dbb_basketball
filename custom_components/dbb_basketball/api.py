"""Small client for the public basketball-bund.net REST API (no login)."""

from __future__ import annotations

import asyncio
from typing import Any

import aiohttp

from .const import BASE_URL, REQUEST_TIMEOUT, SCORERS_URL


class DbbApiError(Exception):
    """The API could not be reached or returned an error."""


class DbbApi:
    def __init__(self, session: aiohttp.ClientSession) -> None:
        self._session = session

    async def _get(self, path: str) -> dict[str, Any]:
        url = f"{BASE_URL}/{path}"
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                resp = await self._session.get(url, headers={"Accept": "application/json"})
                resp.raise_for_status()
                payload = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise DbbApiError(f"{url}: {err}") from err
        if not isinstance(payload, dict) or str(payload.get("status")) != "0":
            message = payload.get("message") if isinstance(payload, dict) else payload
            raise DbbApiError(f"{url}: unexpected answer ({message!r})")
        return payload.get("data") or {}

    async def team_matches(self, team_id: int) -> dict[str, Any]:
        """``data`` with ``team`` and ``matches`` (incl. ``ligaData``) of a team."""
        return await self._get(f"team/id/{team_id}/matches")

    async def schedule(self, liga_id: int) -> dict[str, Any]:
        """``data`` with all ``matches`` of a league."""
        return await self._get(f"competition/spielplan/id/{liga_id}")

    async def table(self, liga_id: int) -> dict[str, Any]:
        """``data`` with ``tabelle`` (None where DBB publishes no table, e.g. U10)."""
        return await self._get(f"competition/table/id/{liga_id}")

    async def boxscore(self, match_id: int) -> dict[str, Any]:
        """``data`` of a game incl. ``matchBoxscore`` (None while no statistics are entered)."""
        return await self._get(f"match/id/{match_id}/boxscore")

    async def scorers_page(self, liga_id: int) -> tuple[bytes, str | None]:
        """Raw HTML of the league's scorers page and its declared charset."""
        url = SCORERS_URL.format(liga_id=liga_id)
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                resp = await self._session.get(url)
                resp.raise_for_status()
                return await resp.read(), getattr(resp, "charset", None)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise DbbApiError(f"{url}: {err}") from err
