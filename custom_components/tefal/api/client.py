"""REST client for the Groupe SEB platform: config bootstrap + appliance list."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import aiohttp

from ..const import (
    APP_VERSION,
    CONFIG_API_KEY,
    CONFIG_BASE_URL,
    HEADER_API_KEY,
    HEADER_APP_VERSION,
    USER_AGENT,
)
from .models import Appliance

_LOGGER = logging.getLogger(__name__)


class SebApiError(Exception):
    """A platform REST call failed."""


@dataclass
class SebConfig:
    """Resolved runtime configuration from the DCP config service."""

    client_id: str
    rcu_base_url: str
    rcu_brand: str
    rcu_market: str
    rcu_lang: str
    profile_perimeter: str
    apim_url: str
    apim_subscription_key: str
    iot_mqtt_endpoint: str
    salesforce_api_version: str
    raw: dict[str, Any]

    @property
    def market(self) -> str:
        return self.rcu_market


class SebClient:
    def __init__(
        self,
        session: aiohttp.ClientSession,
        *,
        config_base_url: str = CONFIG_BASE_URL,
        api_key: str = CONFIG_API_KEY,
    ) -> None:
        self._session = session
        self._config_base = config_base_url.rstrip("/")
        self._api_key = api_key

    def _base_headers(self) -> dict[str, str]:
        return {
            "Accept": "application/json",
            "Content-type": "application/json",
            HEADER_APP_VERSION: APP_VERSION,
            HEADER_API_KEY: self._api_key,
            "User-Agent": USER_AGENT,
        }

    async def async_fetch_config(self, country: str, lang: str) -> SebConfig:
        """GET /common-api/v3/configurations/{apiKey}."""
        url = f"{self._config_base}/common-api/v3/configurations/{self._api_key}"
        params = {"version": APP_VERSION, "country": country, "lang": lang}
        data = await self._get_json(url, params=params, headers=self._base_headers())

        market = self._pick_market(data, country)
        specific = data.get("specificFields") or {}
        return SebConfig(
            client_id=data["clientId"],
            rcu_base_url=market.get("rcuBaseUrl", ""),
            rcu_brand=market.get("rcuBrand", ""),
            rcu_market=market.get("rcuMarket", country),
            rcu_lang=(_first_locale(market) or {}).get("rcuLang", lang),
            profile_perimeter=market.get("profilePerimeter", ""),
            apim_url=data.get("apimUrl", ""),
            apim_subscription_key=data.get("apimSubscriptionKey", ""),
            iot_mqtt_endpoint=specific.get("iotMQTTEndpoint", ""),
            salesforce_api_version=specific.get("salesforceApiVersion", ""),
            raw=data,
        )

    @staticmethod
    def _pick_market(data: dict[str, Any], country: str) -> dict[str, Any]:
        markets = data.get("markets") or []
        want = f"GS_{country.upper()}"
        for m in markets:
            if m.get("name") == want:
                return m
        return markets[0] if markets else {}

    async def async_list_appliances(
        self, access_token: str, *, profile_perimeter: str
    ) -> list[Appliance]:
        """GET /common-api/profiles/me -> household.products[]."""
        url = f"{self._config_base}/common-api/profiles/me"
        headers = self._base_headers()
        headers.update(
            {
                "Authorization": f"Bearer {access_token}",
                "Grant-Type": "RCUToken",
                "DCP-Context": profile_perimeter,
            }
        )
        data = await self._get_json(url, headers=headers)
        household = data.get("household") or {}
        products = household.get("products") or []
        appliances: list[Appliance] = []
        for product in products:
            appliance = Appliance.from_seb_product(product)
            if appliance is not None:
                appliances.append(appliance)
        return appliances

    async def _get_json(
        self,
        url: str,
        *,
        params: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        try:
            async with self._session.get(url, params=params, headers=headers) as resp:
                if resp.status != 200:
                    text = await resp.text()
                    raise SebApiError(f"GET {url} -> {resp.status}: {text[:300]}")
                return await resp.json(content_type=None)
        except aiohttp.ClientError as exc:
            raise SebApiError(f"GET {url} failed: {exc}") from exc


def _first_locale(market: dict[str, Any]) -> dict[str, Any] | None:
    locales = market.get("locales") or []
    return locales[0] if locales else None
