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
import json
import logging
import ssl
import time
from collections.abc import Callable
from typing import Any

import aiohttp

from . import nbn23_queries as q
from .nbn23_logic import (
    DIAG_BODY_CHARS,
    backoff_delay,
    body_excerpt,
    create_user_variables,
    device_header_id,
    needs_device_registration,
    redact_user_agent,
    request_headers,
    sent_headers_check,
    token_expiry,
    upsert_user_ok,
)

try:  # aiohttp decodes "br" only with a brotli package installed
    from aiohttp.compression_utils import HAS_BROTLI
except ImportError:  # pragma: no cover - older aiohttp
    HAS_BROTLI = False

_LOGGER = logging.getLogger(__name__)

GRAPHQL_URL = "https://internal.nbn23.app/graphql"
SIGN_IN_URL = "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword"
SEND_OOB_URL = "https://identitytoolkit.googleapis.com/v1/accounts:sendOobCode"
REFRESH_URL = "https://securetoken.googleapis.com/v1/token"
LOOKUP_URL = "https://identitytoolkit.googleapis.com/v1/accounts:lookup"

PROJECT_KEY = "dbbBY"
TIMEOUT = 30
TOKEN_MARGIN = 300  # refresh the 1 h ID token 5 min before it expires


_ua_warned = False


async def _on_request_headers_sent(
    session: aiohttp.ClientSession, ctx: Any, params: aiohttp.TraceRequestHeadersSentParams
) -> None:
    """DEBUG: which headers went on the wire for a GraphQL call (names only, never values)."""
    global _ua_warned  # noqa: PLW0603
    if not params.url.path.endswith("/graphql"):
        return
    diag = getattr(ctx, "trace_request_ctx", None)
    if isinstance(diag, dict) and "sent" in diag:
        # nbn23_diagnose: keep only the User-Agent (uid redacted) and Accept-Encoding values
        diag["sent"].setdefault(
            diag["label"],
            (redact_user_agent(params.headers.get("User-Agent")), params.headers.get("Accept-Encoding") or "-"),
        )
    names, ua_ok = sent_headers_check(params.headers)
    _LOGGER.debug(
        "DBB.Scores request headers sent: %s; User-Agent starts with the app's: %s",
        ", ".join(names),
        ua_ok,
    )
    if not ua_ok and not _ua_warned:
        _ua_warned = True
        _LOGGER.warning(
            "DBB.Scores request went out without the app's User-Agent (the server answers 502); headers: %s",
            ", ".join(names),
        )


def _trace_config() -> aiohttp.TraceConfig:
    trace = aiohttp.TraceConfig()
    trace.on_request_headers_sent.append(_on_request_headers_sent)
    return trace


def create_session(ssl_context: Any = None) -> aiohttp.ClientSession:
    """The account's own HTTP session (not Home Assistant's shared one).

    The shared session identifies as Home Assistant; NBN23 answers every request
    without the app's User-Agent with an HTML 502. This session has no default
    headers, so the per-request app headers are exactly what is sent; a trace
    logs the sent header names at DEBUG. Close it with ``Nbn23Account.async_close``.
    """
    connector = aiohttp.TCPConnector(ssl=ssl_context if ssl_context is not None else True)
    return aiohttp.ClientSession(connector=connector, trace_configs=[_trace_config()])


class Nbn23Error(Exception):
    """Network error, unexpected answer or GraphQL error."""


class Nbn23GraphQLError(Nbn23Error):
    """The GraphQL answer has ``errors`` (e.g. unknown field or input)."""


class Nbn23AuthError(Nbn23Error):
    """Sign-in or token refresh rejected (wrong password, refresh token revoked)."""


class Nbn23HttpError(Nbn23Error):
    """HTTP error status or a body that is not JSON (e.g. an HTML 502 page)."""

    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


class Nbn23BackoffError(Nbn23Error):
    """No request sent: the backend failed recently, waiting before the next try."""

    def __init__(self, message: str, retry_in: float) -> None:
        super().__init__(message)
        self.retry_in = retry_in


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
        email: str = "",
    ) -> None:
        self._session = session
        self._api_key = api_key
        self._refresh_token = refresh_token
        self._device_id = device_header_id(device_id)
        self._email = email  # for the device registration only, never logged
        self._profile: tuple[str | None, str | None, bool | None] | None = None
        self._on_refresh_token = on_refresh_token
        self._id_token: str | None = None
        self._expires = 0.0
        self._uid = ""
        self._lock = asyncio.Lock()
        self._failures = 0  # consecutive 5xx / network errors
        self._retry_at = 0.0  # monotonic time before which no request is sent
        self._logged: set[tuple[str, int, str]] = set()  # error kinds already logged
        self.device_registered = False
        self.auth_failed = False
        self.entry_id: str | None = None

    async def async_close(self) -> None:
        """Close the HTTP session (the account owns it, see ``create_session``)."""
        if not self._session.closed:
            await self._session.close()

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
        lifetime = float(data.get("expires_in") or 3600)
        exp = token_expiry(token)
        if exp is not None:
            lifetime = min(lifetime, exp - time.time())
        self._expires = time.monotonic() + lifetime
        self._uid = data.get("user_id") or self._uid
        _LOGGER.debug("DBB.Scores: new ID token from the refresh token, expires in %s s", self.token_seconds_left())
        new_refresh = data.get("refresh_token")
        if new_refresh and new_refresh != self._refresh_token:
            self._refresh_token = new_refresh
            if self._on_refresh_token is not None:
                self._on_refresh_token(new_refresh)
        return token

    def _headers(self, token: str, set_device: bool = False) -> dict[str, str]:
        return request_headers(token, self._device_id, self._uid, set_device, brotli=HAS_BROTLI)

    def token_seconds_left(self) -> int | None:
        """Seconds until the current ID token expires (from its ``exp`` claim)."""
        exp = token_expiry(self._id_token)
        return None if exp is None else int(exp - time.time())

    def _log_bad_answer(
        self, operation: str, status: int, content_type: str, text: str, why: str
    ) -> None:
        """Log a failed answer once per kind (operation, status, content type).

        Logs the status, content type, the first characters of the body and the
        token freshness, never the token or any part of it.
        """
        kind = (operation, status, content_type)
        if kind in self._logged:
            _LOGGER.debug("DBB.Scores %s: HTTP %s %s again (%s)", operation, status, content_type, why)
            return
        self._logged.add(kind)
        _LOGGER.warning(
            "DBB.Scores %s failed: HTTP %s, content-type %s, %s, ID token expires in %s s, body: %s",
            operation,
            status,
            content_type or "-",
            why,
            self.token_seconds_left(),
            body_excerpt(text) or "(empty)",
        )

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
                text = await resp.text()
        except (aiohttp.ClientError, TimeoutError, UnicodeDecodeError) as err:
            raise Nbn23Error(f"{operation}: {type(err).__name__}") from None
        status = resp.status
        content_type = (resp.headers.get("Content-Type") or "").split(";")[0].strip()
        try:
            payload = json.loads(text) if text else None
        except ValueError:
            self._log_bad_answer(operation, status, content_type, text, "answer is not JSON")
            raise Nbn23HttpError(
                f"{operation}: HTTP {status} {content_type or 'no content type'} (not JSON)", status
            ) from None
        if status >= 400:
            self._log_bad_answer(operation, status, content_type, text, "error status")
        else:
            _LOGGER.debug(
                "DBB.Scores %s: HTTP %s, %s bytes, ID token expires in %s s",
                operation,
                status,
                len(text),
                self.token_seconds_left(),
            )
        return status, payload

    def _check_backoff(self, operation: str) -> None:
        wait = self._retry_at - time.monotonic()
        if wait > 0:
            raise Nbn23BackoffError(
                f"{operation}: DBB.Scores not reachable, next try in {int(wait) + 1} s", wait
            )

    def _record_failure(self) -> None:
        self._failures += 1
        delay = backoff_delay(self._failures)
        self._retry_at = time.monotonic() + delay
        _LOGGER.debug("DBB.Scores: %s failure(s) in a row, next request in %s s", self._failures, delay)

    @property
    def retry_in(self) -> float:
        """Seconds until requests are sent again (0 when not backing off)."""
        return max(0.0, self._retry_at - time.monotonic())

    async def async_query(self, operation: str, variables: dict[str, Any], query: str) -> dict[str, Any]:
        """Run one GraphQL operation; returns the whole answer (``{"data": ...}``)."""
        async with self._lock:
            self._check_backoff(operation)
            try:
                payload = await self._async_query(operation, variables, query)
            except Nbn23AuthError:
                raise
            except Nbn23GraphQLError:
                self._failures = 0
                raise
            except Nbn23HttpError as err:
                if err.status >= 500 or err.status == 0:
                    self._record_failure()
                raise
            except Nbn23Error:
                self._record_failure()  # network error / timeout
                raise
            if self._failures:
                _LOGGER.info("DBB.Scores reachable again (%s answered)", operation)
            self._failures = 0
            self._retry_at = 0.0
            return payload

    async def _send(
        self, operation: str, variables: dict[str, Any], query: str, set_device: bool = False
    ) -> tuple[int, Any]:
        """``_post``, but 401/403/502 come back as (status, payload or None) for a retry."""
        try:
            return await self._post(operation, variables, query, set_device)
        except Nbn23HttpError as err:
            if err.status not in (401, 403, 502):
                raise
            return err.status, None

    async def _profile_info(self) -> tuple[str | None, str | None, bool | None]:
        """(display name, e-mail, emailVerified) from Firebase ``accounts:lookup``; cached."""
        if self._profile is None:
            token = await self._ensure_token()
            try:
                data = await _firebase(self._session, LOOKUP_URL, "account lookup", self._api_key, json={"idToken": token})
                user = (data.get("users") or [{}])[0]
                self._profile = (user.get("displayName"), user.get("email"), user.get("emailVerified"))
            except Nbn23Error as err:
                _LOGGER.debug("DBB.Scores: account lookup failed (%s), registering with the stored e-mail", err)
                return None, None, None
        return self._profile

    async def _register_device(self, reason: str) -> bool:
        """Register this device for the account (the app's ``CreateUser``), as the app does on a new device.

        Never raises for backend errors; name and e-mail are never logged.
        """
        _LOGGER.info("DBB.Scores: registering this device for the account (%s)", reason)
        name, lookup_email, verified = await self._profile_info()
        variables = create_user_variables(name, self._email or lookup_email or "", verified)
        try:
            status, payload = await self._send("CreateUser", variables, q.CREATE_USER, set_device=True)
        except Nbn23AuthError:
            raise
        except Nbn23Error as err:
            _LOGGER.warning("DBB.Scores: device registration failed (%s)", err)
            return False
        if status < 400 and upsert_user_ok(payload):
            self.device_registered = True
            _LOGGER.info("DBB.Scores: device registered (upsertUser: true)")
            return True
        if payload is None:
            detail = "answer is not JSON"
        else:
            errors = payload.get("errors") if isinstance(payload, dict) else None
            detail = json.dumps(errors or payload, ensure_ascii=False)
            for secret in (variables["user"]["email"], variables["user"]["name"]):
                if secret:
                    detail = detail.replace(secret, "***")  # never log name or e-mail
            detail = body_excerpt(detail)
        _LOGGER.warning("DBB.Scores: device registration not confirmed: HTTP %s, %s", status, detail)
        return False

    async def async_register_device(self) -> bool:
        """Register the device once after setup (best effort, no backoff)."""
        async with self._lock:
            try:
                return await self._register_device("setup")
            except Nbn23Error as err:
                _LOGGER.warning("DBB.Scores: device registration failed (%s)", err)
                return False

    async def _async_query(self, operation: str, variables: dict[str, Any], query: str) -> dict[str, Any]:
        status, payload = await self._send(operation, variables, query)
        retry = False
        if status in (401, 502):
            # fresh ID token first (401: expired; 502: also the answer to a missing app User-Agent)
            _LOGGER.debug("DBB.Scores %s: HTTP %s, refreshing the ID token", operation, status)
            await self._ensure_token(force=True)
            retry = True
        if needs_device_registration(status, payload):
            await self._register_device(f"{operation}: HTTP {status}")
            retry = True
        if retry:
            _LOGGER.debug("DBB.Scores %s: retrying once", operation)
            status, payload = await self._send(operation, variables, query)
        if status >= 400:
            message = payload.get("message") if isinstance(payload, dict) else "(not JSON)"
            raise Nbn23HttpError(f"{operation}: HTTP {status} {message or ''}".strip(), status)
        if not isinstance(payload, dict):
            raise Nbn23Error(f"{operation}: unexpected answer")
        if payload.get("errors"):
            first = payload["errors"][0] if isinstance(payload["errors"], list) else payload["errors"]
            message = first.get("message") if isinstance(first, dict) else first
            raise Nbn23GraphQLError(f"{operation}: {message}")
        return payload

    # ------------------------------------------------------------------ diagnostics

    async def async_diagnose(self, competition_fid: str | None, team_fid: str | None) -> list[tuple[str, str]]:
        """Temporary (``dbb_basketball.nbn23_diagnose``): find which part of the HTTP stack gets the 502.

        Sends the same GraphQL request through the integration's session, a plain
        ``aiohttp.ClientSession()`` and with Python's default SSL context, and logs
        one WARNING per variant with only its name, the HTTP status and the first
        characters of the body. Never logs a token, device id or uid. Does not
        touch the backoff or the device registration state.
        """
        async with self._lock:
            token = await self._ensure_token()
            app = self._headers(token)
            no_token = {k: v for k, v in app.items() if k != "Authorization"}
            set_device = {**app, "x-set-device-id": "true"}
            probe = {"query": "{__typename}"}
            body = None
            if competition_fid and team_fid:
                body = {
                    "operationName": "teamSchedule",
                    "variables": {"projectKey": PROJECT_KEY, "competitionFid": competition_fid, "teamFid": team_fid},
                    "query": q.TEAM_SCHEDULE,
                }
            default_ssl = await asyncio.get_running_loop().run_in_executor(None, ssl.create_default_context)
            sent: dict[str, tuple[str, str]] = {}
            results: list[tuple[str, str]] = []
            plain = aiohttp.ClientSession(trace_configs=[_trace_config()])
            try:
                variants: list[tuple[str, aiohttp.ClientSession, str, dict[str, Any]]] = [
                    ("A no token, integration session", self._session, "integration session", {"json": probe, "headers": no_token}),
                    ("B no token, plain ClientSession", plain, "plain session", {"json": probe, "headers": no_token}),
                    (
                        "C no token, integration session + Python default SSL",
                        self._session,
                        "integration session + Python SSL",
                        {"json": probe, "headers": no_token, "ssl": default_ssl},
                    ),
                ]
                if body is not None:
                    variants += [
                        ("D teamSchedule, integration session", self._session, "integration session", {"json": body, "headers": app}),
                        ("E teamSchedule, plain ClientSession", plain, "plain session", {"json": body, "headers": app}),
                        (
                            "F teamSchedule, plain ClientSession, data=json.dumps",
                            plain,
                            "plain session",
                            {"data": json.dumps(body), "headers": app},
                        ),
                        (
                            "G teamSchedule, plain ClientSession + x-set-device-id",
                            plain,
                            "plain session",
                            {"json": body, "headers": set_device},
                        ),
                    ]
                for name, session, label, kwargs in variants:
                    try:
                        async with asyncio.timeout(TIMEOUT):
                            resp = await session.post(
                                GRAPHQL_URL, trace_request_ctx={"sent": sent, "label": label}, **kwargs
                            )
                            text = await resp.text()
                        status = str(resp.status)
                        excerpt = body_excerpt(text, DIAG_BODY_CHARS) or "(empty)"
                    except (aiohttp.ClientError, TimeoutError, UnicodeDecodeError) as err:
                        status, excerpt = "error", type(err).__name__
                    results.append((name, status))
                    _LOGGER.warning("DBB.Scores diagnose %s: HTTP %s, body: %s", name, status, excerpt)
                if body is None:
                    _LOGGER.warning("DBB.Scores diagnose D-G skipped: no loaded team entry with DBB.Scores ids")
            finally:
                await plain.close()
            _LOGGER.warning(
                "DBB.Scores diagnose sent values: %s",
                "; ".join(f"{label}: User-Agent {ua!r}, Accept-Encoding {ae!r}" for label, (ua, ae) in sent.items())
                or "(trace saw no request)",
            )
            return results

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
