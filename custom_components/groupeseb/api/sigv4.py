"""AWS SigV4 presigning for the AWS IoT MQTT-over-WebSocket connection.

Produces the ``/mqtt?...`` query string the AWS IoT device gateway expects,
signed with temporary Cognito credentials (service ``iotdevicegateway``).
No AWS SDK dependency — just hashlib/hmac.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import hmac
from urllib.parse import quote

_SERVICE = "iotdevicegateway"
_ALGORITHM = "AWS4-HMAC-SHA256"
_EMPTY_HASH = hashlib.sha256(b"").hexdigest()


def _sign(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _signing_key(secret: str, date_stamp: str, region: str, service: str) -> bytes:
    k_date = _sign(("AWS4" + secret).encode("utf-8"), date_stamp)
    k_region = _sign(k_date, region)
    k_service = _sign(k_region, service)
    return _sign(k_service, "aws4_request")


def presign_iot_wss_path(
    *,
    host: str,
    region: str,
    access_key: str,
    secret_key: str,
    session_token: str | None,
    now: _dt.datetime | None = None,
) -> str:
    """Return the signed ``/mqtt?...`` path for a WSS connection to AWS IoT.

    The security token is appended after signing, exactly as the AWS SDKs do.
    """
    now = now or _dt.datetime.now(_dt.timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")

    credential_scope = f"{date_stamp}/{region}/{_SERVICE}/aws4_request"
    canonical_uri = "/mqtt"
    canonical_headers = f"host:{host}\n"
    signed_headers = "host"

    canonical_querystring = "&".join(
        [
            f"X-Amz-Algorithm={_ALGORITHM}",
            "X-Amz-Credential="
            + quote(f"{access_key}/{credential_scope}", safe=""),
            f"X-Amz-Date={amz_date}",
            "X-Amz-SignedHeaders=" + signed_headers,
        ]
    )

    canonical_request = "\n".join(
        [
            "GET",
            canonical_uri,
            canonical_querystring,
            canonical_headers,
            signed_headers,
            _EMPTY_HASH,
        ]
    )

    string_to_sign = "\n".join(
        [
            _ALGORITHM,
            amz_date,
            credential_scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )

    signing_key = _signing_key(secret_key, date_stamp, region, _SERVICE)
    signature = hmac.new(
        signing_key, string_to_sign.encode("utf-8"), hashlib.sha256
    ).hexdigest()

    query = canonical_querystring + f"&X-Amz-Signature={signature}"
    if session_token:
        query += "&X-Amz-Security-Token=" + quote(session_token, safe="")
    return f"{canonical_uri}?{query}"
