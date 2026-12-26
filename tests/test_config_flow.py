"""Config-flow tests (network mocked)."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType

from custom_components.groupeseb.api.auth import SebAuthError
from custom_components.groupeseb.api.client import SebConfig
from custom_components.groupeseb.const import DOMAIN

FAKE_CONFIG = SebConfig(
    client_id="CLIENT",
    rcu_base_url="https://account.groupeseb.com/",
    rcu_brand="tefal",
    rcu_market="RO",
    rcu_lang="ro",
    profile_perimeter="TEFAL_RO",
    apim_url="https://apim.example/",
    apim_subscription_key="key",
    iot_mqtt_endpoint="a1p8u39dc9ign8-ats.iot.eu-west-1.amazonaws.com",
    salesforce_api_version="46.0",
    raw={},
)

REDIRECT = "gsmoduser://tokens#access_token=AAA&id_token=BBB&refresh_token=REFRESH123"


def _patch_fetch_config():
    return patch(
        "custom_components.groupeseb.config_flow.SebClient.async_fetch_config",
        AsyncMock(return_value=FAKE_CONFIG),
    )


def _patch_auth(refresh_result):
    auth = MagicMock()
    auth.async_refresh = AsyncMock(
        return_value=refresh_result
        if not isinstance(refresh_result, Exception)
        else None,
        side_effect=refresh_result
        if isinstance(refresh_result, Exception)
        else None,
    )
    return patch(
        "custom_components.groupeseb.config_flow.SebAuth.from_refresh_token",
        return_value=auth,
    )


async def test_full_flow_creates_entry(hass):
    with _patch_fetch_config(), _patch_auth(MagicMock()):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "user"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"country": "RO", "language": "ro"}
        )
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "auth"
        url = result["description_placeholders"]["authorize_url"]
        assert url.startswith(
            "https://account.groupeseb.com/services/oauth2/authorize/"
            "expid_tefal000RO000ro000true?"
        )
        assert "redirect_uri=gsmoduser%3A%2F%2Ftokens" in url

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"redirect_result": REDIRECT}
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["data"]["refresh_token"] == "REFRESH123"
        assert result["data"]["country"] == "RO"


async def test_invalid_token_shows_error(hass):
    with _patch_fetch_config(), _patch_auth(SebAuthError("bad")):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"country": "RO", "language": "ro"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"redirect_result": REDIRECT}
        )
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"base": "invalid_auth"}


async def test_no_refresh_token_in_paste(hass):
    with _patch_fetch_config():
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"country": "RO", "language": "ro"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"redirect_result": "gsmoduser://tokens#error=access_denied"},
        )
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"base": "no_refresh_token"}
