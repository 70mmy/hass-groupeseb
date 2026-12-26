"""AWS credentials via Groupe SEB's hosted Cognito Identity gateway.

Replicates the app's three amz-json POSTs to ``consumers.api.groupe-seb.com``
(GetId -> GetOpenIdToken -> GetCredentialsForIdentity), turning the Salesforce
``id_token`` into temporary AWS STS credentials used to sign the MQTT connection.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import aiohttp

from ..const import COGNITO_URL, IDENTITY_POOL_ID, LOGIN_PROVIDER

_LOGGER = logging.getLogger(__name__)

_TARGET = "AWSCognitoIdentityService."
_OPENID_PROVIDER = "cognito-identity.amazonaws.com"


class CognitoError(Exception):
    """Cognito credential exchange failed."""


@dataclass
class AwsCredentials:
    access_key_id: str
    secret_key: str
    session_token: str
    expiration: float  # epoch seconds

    # Renew a little before expiry.
    def expired(self, margin: float = 300.0) -> bool:
        return time.time() >= self.expiration - margin


class CognitoClient:
    def __init__(
        self,
        session: aiohttp.ClientSession,
        *,
        url: str = COGNITO_URL,
        identity_pool_id: str = IDENTITY_POOL_ID,
        login_provider: str = LOGIN_PROVIDER,
    ) -> None:
        self._session = session
        self._url = url
        self._pool = identity_pool_id
        self._provider = login_provider
        self._identity_id: str | None = None

    async def _call(self, operation: str, payload: dict) -> dict:
        headers = {
            "X-Amz-Target": _TARGET + operation,
            "Content-Type": "application/x-amz-json-1.1",
            "Accept-Encoding": "identity",
        }
        try:
            async with self._session.post(
                self._url, headers=headers, json=payload
            ) as resp:
                body = await resp.json(content_type=None)
                if resp.status != 200:
                    raise CognitoError(
                        f"{operation} failed ({resp.status}): {body}"
                    )
                return body
        except aiohttp.ClientError as exc:
            raise CognitoError(f"{operation} error: {exc}") from exc

    async def async_get_credentials(self, id_token: str) -> AwsCredentials:
        """Run the full basic-auth flow and return temporary AWS credentials."""
        # 1) GetId (cache the identity id between refreshes)
        if not self._identity_id:
            got = await self._call(
                "GetId",
                {
                    "IdentityPoolId": self._pool,
                    "Logins": {self._provider: id_token},
                },
            )
            self._identity_id = got["IdentityId"]

        # 2) GetOpenIdToken
        open_id = await self._call(
            "GetOpenIdToken",
            {
                "IdentityId": self._identity_id,
                "Logins": {self._provider: id_token},
            },
        )
        # The identity id can be reissued here.
        self._identity_id = open_id.get("IdentityId", self._identity_id)
        token = open_id["Token"]

        # 3) GetCredentialsForIdentity (login = the OpenID token)
        creds = await self._call(
            "GetCredentialsForIdentity",
            {
                "IdentityId": self._identity_id,
                "Logins": {_OPENID_PROVIDER: token},
            },
        )
        c = creds["Credentials"]
        return AwsCredentials(
            access_key_id=c["AccessKeyId"],
            secret_key=c["SecretKey"],
            session_token=c["SessionToken"],
            expiration=float(c["Expiration"]),
        )
