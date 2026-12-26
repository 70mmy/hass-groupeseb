"""Salesforce ("RCU") OAuth authentication for Groupe SEB.

The official app logs in through the Salesforce community web flow and then
refreshes with ``grant_type=refresh_token``. For an unattended integration we
support two entry points:

* :meth:`SebAuth.login_password` — OAuth 2.0 password grant (public client, no
  secret). Works only if the connected app permits it.
* :meth:`SebAuth.from_refresh_token` — bootstrap from a refresh token obtained
  elsewhere (e.g. a one-time browser login).

Both yield access/id tokens that are auto-refreshed on demand.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from urllib.parse import parse_qs, quote, urlparse

import aiohttp

from ..const import OAUTH_REDIRECT_URI, OAUTH_RESPONSE_TYPE, OAUTH_TOKEN_PATH

_LOGGER = logging.getLogger(__name__)


def build_authorize_url(
    rcu_base_url: str,
    client_id: str,
    *,
    brand: str,
    market: str,
    lang: str,
    nonce: str = "NONCE",
    state: str = "STATE",
    app_version: str = "36.1.0",
) -> str:
    """Build the Salesforce user-agent authorize URL the app uses.

    The login redirects to ``gsmoduser://tokens#access_token=...&refresh_token=...``.
    The experience-id path segment matches the app: ``expid_<brand>000<MARKET>000<lang>000true``.
    """
    base = rcu_base_url.rstrip("/")
    expid = f"expid_{brand}000{market.upper()}000{lang}000true"
    query = "&".join(
        [
            "client_id=" + quote(client_id, safe=""),
            "redirect_uri=" + quote(OAUTH_REDIRECT_URI, safe=""),
            "response_type=" + quote(OAUTH_RESPONSE_TYPE, safe=""),
            "nonce=" + quote(nonce, safe=""),
            "state=" + quote(state, safe=""),
            "version=" + quote(app_version, safe=""),
        ]
    )
    return f"{base}/services/oauth2/authorize/{expid}?{query}"


def parse_implicit_redirect(pasted: str) -> dict[str, str]:
    """Parse the pasted login result into OAuth params.

    Accepts the full ``gsmoduser://tokens#...`` redirect URL (fragment or query)
    or a bare refresh token. Returns a dict with at least ``refresh_token``.
    """
    pasted = pasted.strip()
    if "://" not in pasted and "=" not in pasted:
        # A bare token was pasted.
        return {"refresh_token": pasted}
    parsed = urlparse(pasted)
    blob = parsed.fragment or parsed.query
    values = {k: v[0] for k, v in parse_qs(blob).items() if v}
    return values


class SebAuthError(Exception):
    """Authentication failed."""


class SebAuthInvalidAuth(SebAuthError):
    """Credentials or token were rejected."""


@dataclass
class TokenSet:
    access_token: str
    id_token: str
    refresh_token: str | None
    instance_url: str | None
    community_url: str | None
    issued_at: float  # epoch seconds

    # Salesforce access tokens live ~2h; refresh a bit early.
    ttl: float = 2 * 3600 - 300

    @property
    def expired(self) -> bool:
        return time.time() >= self.issued_at + self.ttl


class SebAuth:
    """Holds a token set and refreshes it against the RCU token endpoint."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        *,
        rcu_base_url: str,
        client_id: str,
        tokens: TokenSet | None = None,
    ) -> None:
        self._session = session
        self._base = rcu_base_url.rstrip("/") + "/"
        self._client_id = client_id
        self._tokens = tokens

    @property
    def tokens(self) -> TokenSet | None:
        return self._tokens

    @property
    def id_token(self) -> str:
        if not self._tokens:
            raise SebAuthError("not authenticated")
        return self._tokens.id_token

    @property
    def access_token(self) -> str:
        if not self._tokens:
            raise SebAuthError("not authenticated")
        return self._tokens.access_token

    @property
    def token_url(self) -> str:
        return self._base + OAUTH_TOKEN_PATH

    # --- public entry points ---------------------------------------------
    @classmethod
    def from_refresh_token(
        cls,
        session: aiohttp.ClientSession,
        *,
        rcu_base_url: str,
        client_id: str,
        refresh_token: str,
    ) -> "SebAuth":
        tokens = TokenSet(
            access_token="",
            id_token="",
            refresh_token=refresh_token,
            instance_url=None,
            community_url=None,
            issued_at=0.0,  # force immediate refresh
        )
        return cls(
            session, rcu_base_url=rcu_base_url, client_id=client_id, tokens=tokens
        )

    async def login_password(self, username: str, password: str) -> TokenSet:
        """OAuth password grant. Raises SebAuthInvalidAuth if not permitted."""
        params = {
            "grant_type": "password",
            "client_id": self._client_id,
            "username": username,
            "password": password,
        }
        self._tokens = await self._token_request(params)
        return self._tokens

    async def async_refresh(self) -> TokenSet:
        if not self._tokens or not self._tokens.refresh_token:
            raise SebAuthError("no refresh token available")
        params = {
            "grant_type": "refresh_token",
            "client_id": self._client_id,
            "refresh_token": self._tokens.refresh_token,
        }
        new = await self._token_request(params)
        # Refresh responses omit the refresh token; keep the existing one.
        if not new.refresh_token:
            new.refresh_token = self._tokens.refresh_token
        self._tokens = new
        return new

    async def async_valid_access_token(self) -> str:
        if not self._tokens or self._tokens.expired or not self._tokens.access_token:
            await self.async_refresh()
        return self.access_token

    # --- internals --------------------------------------------------------
    async def _token_request(self, params: dict[str, str]) -> TokenSet:
        # Salesforce accepts the OAuth params in the query string (as the app does).
        try:
            async with self._session.post(
                self.token_url, params=params, headers={"Accept": "application/json"}
            ) as resp:
                body = await resp.json(content_type=None)
                if resp.status != 200:
                    err = (body or {}).get("error", "")
                    desc = (body or {}).get("error_description", "")
                    msg = f"token request failed ({resp.status}): {err} {desc}".strip()
                    if resp.status in (400, 401) or err in (
                        "invalid_grant",
                        "invalid_client",
                        "unsupported_grant_type",
                    ):
                        raise SebAuthInvalidAuth(msg)
                    raise SebAuthError(msg)
        except aiohttp.ClientError as exc:
            raise SebAuthError(f"token request error: {exc}") from exc

        return TokenSet(
            access_token=body["access_token"],
            id_token=body.get("id_token", ""),
            refresh_token=body.get("refresh_token"),
            instance_url=body.get("instance_url"),
            community_url=body.get("sfdc_community_url"),
            issued_at=float(body.get("issued_at", time.time() * 1000)) / 1000.0
            if "issued_at" in body
            else time.time(),
        )
