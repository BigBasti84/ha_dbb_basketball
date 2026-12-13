"""Client for the DBB.Scores backend (NBN23 GraphQL, Firebase sign-in).

Unofficial use of the backend of the DBB.Scores app with the user's own
free account. Only free content: no purchase/premium endpoints, the header
``x-user-premium`` is always ``false``.

Secrets (API key, tokens, password) never appear in log messages or
exception texts: errors name the endpoint only, never the URL (it has the
API key in its query string).
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any

import aiohttp

from . import nbn23_queries as q

_LOGGER = logging.getLogger(__name__)

GRAPHQL_URL = "https://internal.nbn23.app/graphql"
SIGN_IN_URL = "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword"
SEND_OOB_URL = "https://identitytoolkit.googleapis.com/v1/accounts:sendOobCode"
REFRESH_URL = "https://securetoken.googleapis.com/v1/token"

PROJECT_KEY = "dbbBY"
PACKAGE_NAME = "com.nbn23.germanapp"
PACKAGE_VERSION = "2.17.0"
TIMEOUT = 30
TOKEN_MARGIN = 120  # refresh the 1 h ID token 2 min before it expires


class Nbn23Error(Exception):
    """Network error, unexpected answer or GraphQL error."""


class Nbn23GraphQLError(Nbn23Error):
    """The GraphQL answer has ``errors`` (e.g. unknown field or input)."""


class Nbn23AuthError(Nbn23Error):
    """Sign-in or token refresh rejected (wrong password, refresh token revoked)."""


async def _firebase(session: aiohttp.ClientSession, url: str, what: str, api_key: str, **kwargs: Any) -> dict[str, Any]:
    try:
        async with asyncio.timeout(TIMEOUT):
            resp = await session.post(url, params={"key": api_key}, **kwargs)
            payload = await resp.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError, ValueError) as err:
        raise Nbn23Error(f"{what}: {type(err).__name__}") from None
    if resp.status >= 400 or not isinstance(payload, dict):
        message = ((payload or {}).get("error") or {}).get("message") if isinstance(payload, dict) else None
        if resp.status in (400, 401, 403):
            raise Nbn23AuthError(f"{what}: {message or resp.status}")
        raise Nbn23Error(f"{what}: HTTP {resp.status}")
    return payload


async def async_sign_in(
    session: aiohttp.ClientSession, api_key: str, email: str, password: str
) -> tuple[str, str]:
    """(refresh token, user id). The password is not kept."""
    data = await _firebase(
        session,
        SIGN_IN_URL,
        "sign-in",
        api_key,
        json={"email": email, "password": password, "returnSecureToken": True},
    )
    if not data.get("refreshToken"):
        raise Nbn23AuthError("sign-in: no refresh token in the answer")
    return data["refreshToken"], data.get("localId") or ""


async def async_send_password_reset(session: aiohttp.ClientSession, api_key: str, email: str) -> None:
    await _firebase(
        session,
        SEND_OOB_URL,
        "password reset",
        api_key,
        json={"requestType": "PASSWORD_RESET", "email": email},
    )


class Nbn23Account:
    """Signed-in DBB.Scores account; serialises all requests (no bursts)."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        api_key: str,
        refresh_token: str,
        device_id: str,
        on_refresh_token: Callable[[str], None] | None = None,
    ) -> None:
        self._session = session
        self._api_key = api_key
        self._refresh_token = refresh_token
        self._device_id = device_id
        self._on_refresh_token = on_refresh_token
        self._id_token: str | None = None
        self._expires = 0.0
        self._uid = ""
        self._lock = asyncio.Lock()
        self.auth_failed = False
        self.entry_id: str | None = None

    async def async_validate(self) -> None:
        """Get a first ID token (raises Nbn23AuthError when the refresh token is rejected)."""
        async with self._lock:
            await self._ensure_token(force=True)

    async def _ensure_token(self, force: bool = False) -> str:
        if self.auth_failed:
            raise Nbn23AuthError("sign-in expired")
        if not force and self._id_token and time.monotonic() < self._expires - TOKEN_MARGIN:
            return self._id_token
        try:
            data = await _firebase(
                self._session,
                REFRESH_URL,
                "token refresh",
                self._api_key,
                data={"grant_type": "refresh_token", "refresh_token": self._refresh_token},
            )
        except Nbn23AuthError:
            self.auth_failed = True
            raise
        token = data.get("id_token")
        if not token:
            raise Nbn23Error("token refresh: no id_token in the answer")
        self._id_token = token
        self._expires = time.monotonic() + int(data.get("expires_in") or 3600)
        self._uid = data.get("user_id") or self._uid
        new_refresh = data.get("refresh_token")
        if new_refresh and new_refresh != self._refresh_token:
            self._refresh_token = new_refresh
            if self._on_refresh_token is not None:
                self._on_refresh_token(new_refresh)
        return token

    def _headers(self, token: str, set_device: bool = False) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "x-package-name": PACKAGE_NAME,
            "x-package-version": PACKAGE_VERSION,
            "x-user-premium": "false",
            "x-device-id": self._device_id,
            "User-Agent": f"{PACKAGE_NAME}/{PACKAGE_VERSION} (uid={self._uid})",
        }
        if set_device:
            headers["x-set-device-id"] = "true"
        return headers

    async def _post(
        self, operation: str, variables: dict[str, Any], query: str, set_device: bool = False
    ) -> tuple[int, Any]:
        token = await self._ensure_token()
        body = {"operationName": operation, "variables": variables, "query": query}
        try:
            async with asyncio.timeout(TIMEOUT):
                resp = await self._session.post(
                    GRAPHQL_URL, json=body, headers=self._headers(token, set_device)
                )
                payload = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise Nbn23Error(f"{operation}: {type(err).__name__}") from None
        return resp.status, payload

    async def async_query(self, operation: str, variables: dict[str, Any], query: str) -> dict[str, Any]:
        """Run one GraphQL operation; returns the whole answer (``{"data": ...}``)."""
        async with self._lock:
            status, payload = await self._post(operation, variables, query)
            if status == 401:
                await self._ensure_token(force=True)
                status, payload = await self._post(operation, variables, query)
            if status == 403 and isinstance(payload, dict) and payload.get("message") == "user-concurrency":
                # The account is signed in on another device: register this one once.
                _LOGGER.info("DBB.Scores: registering this device for the account (user-concurrency)")
                await self._post(
                    "CreateUser",
                    {"user": {"appVersion": PACKAGE_VERSION, "platform": "IOS"}},
                    q.CREATE_USER,
                    set_device=True,
                )
                status, payload = await self._post(operation, variables, query)
            if status >= 400:
                message = payload.get("message") if isinstance(payload, dict) else None
                raise Nbn23Error(f"{operation}: HTTP {status} {message or ''}".strip())
            if not isinstance(payload, dict):
                raise Nbn23Error(f"{operation}: unexpected answer")
            if payload.get("errors"):
                first = payload["errors"][0] if isinstance(payload["errors"], list) else payload["errors"]
                message = first.get("message") if isinstance(first, dict) else first
                raise Nbn23GraphQLError(f"{operation}: {message}")
            return payload

    # ------------------------------------------------------------------ operations

    async def team_schedule(self, competition_fid: str, team_fid: str) -> dict[str, Any]:
        return await self.async_query(
            "teamSchedule",
            {"projectKey": PROJECT_KEY, "competitionFid": competition_fid, "teamFid": team_fid},
            q.TEAM_SCHEDULE,
        )

    async def team(self, competition_fid: str, team_fid: str) -> dict[str, Any]:
        return await self.async_query(
            "getTeam",
            {"projectKey": PROJECT_KEY, "competitionFid": competition_fid, "fid": team_fid},
            q.GET_TEAM,
        )

    async def team_boxscores(self, competition_fid: str, team_fid: str) -> dict[str, Any]:
        return await self.async_query(
            "BoxscoresByTeam",
            {"projectKey": PROJECT_KEY, "competitionFid": competition_fid, "teamFid": team_fid},
            q.BOXSCORES_BY_TEAM,
        )

    async def player_info(self, competition_fid: str, team_fid: str, player_fid: str) -> dict[str, Any]:
        return await self.async_query(
            "GetPlayerInfo",
            {
                "projectKey": PROJECT_KEY,
                "competitionFid": competition_fid,
                "teamFid": team_fid,
                "fid": player_fid,
            },
            q.GET_PLAYER_INFO,
        )

    async def match_boxscore(self, match_fid: str, periods: list[int] | None = None) -> dict[str, Any]:
        """Box score of a match; ``periods`` [] = whole game, [1] = period 1 (as the app)."""
        return await self.async_query(
            "MatchBoxscore",
            {"matchFid": match_fid, "projectKey": PROJECT_KEY, "periods": list(periods or [])},
            q.MATCH_BOXSCORE,
        )

    async def match(self, match_fid: str) -> dict[str, Any]:
        """Live status of a match (``Match``, polled every 60 s by the app)."""
        return await self.async_query(
            "Match", {"matchFid": match_fid, "projectKey": PROJECT_KEY, "lang": "en"}, q.MATCH
        )
