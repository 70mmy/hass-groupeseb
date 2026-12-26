"""Config flow for the Tefal (Groupe SEB) integration.

The Salesforce connected app disallows the password grant, so we drive the
app's own user-agent OAuth flow: the user signs in via the authorize URL, is
redirected to ``gsmoduser://tokens#...&refresh_token=...``, and pastes that
result (or a bare refresh token) back. We then validate it by refreshing.
"""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api.auth import (
    SebAuth,
    SebAuthError,
    build_authorize_url,
    parse_implicit_redirect,
)
from .api.client import SebApiError, SebClient
from .const import (
    CONF_COUNTRY,
    CONF_LANGUAGE,
    CONF_REFRESH_TOKEN,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

CONF_REDIRECT_RESULT = "redirect_result"


class TefalConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._country = "RO"
        self._language = "ro"
        self._config = None  # SebConfig
        self._authorize_url = ""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            self._country = user_input[CONF_COUNTRY]
            self._language = user_input[CONF_LANGUAGE]
            session = async_get_clientsession(self.hass)
            client = SebClient(session)
            try:
                self._config = await client.async_fetch_config(
                    self._country, self._language
                )
            except SebApiError:
                errors["base"] = "cannot_connect"
            else:
                self._authorize_url = build_authorize_url(
                    self._config.rcu_base_url,
                    self._config.client_id,
                    brand=self._config.rcu_brand or "tefal",
                    market=self._config.rcu_market or self._country,
                    lang=self._config.rcu_lang or self._language,
                )
                return await self.async_step_auth()

        schema = vol.Schema(
            {
                vol.Required(CONF_COUNTRY, default=self._country): str,
                vol.Required(CONF_LANGUAGE, default=self._language): str,
            }
        )
        return self.async_show_form(
            step_id="user", data_schema=schema, errors=errors
        )

    async def async_step_auth(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            values = parse_implicit_redirect(user_input[CONF_REDIRECT_RESULT])
            refresh_token = values.get("refresh_token")
            if not refresh_token:
                errors["base"] = "no_refresh_token"
            else:
                tokens = await self._validate_refresh_token(refresh_token)
                if tokens is None:
                    errors["base"] = "invalid_auth"
                else:
                    await self.async_set_unique_id(
                        f"tefal_{self._country}_{refresh_token[:8]}"
                    )
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(
                        title=f"Tefal ({self._country})",
                        data={
                            CONF_COUNTRY: self._country,
                            CONF_LANGUAGE: self._language,
                            CONF_REFRESH_TOKEN: refresh_token,
                        },
                    )

        schema = vol.Schema({vol.Required(CONF_REDIRECT_RESULT): str})
        return self.async_show_form(
            step_id="auth",
            data_schema=schema,
            errors=errors,
            description_placeholders={"authorize_url": self._authorize_url},
        )

    async def async_step_reauth(
        self, entry_data: dict[str, Any]
    ) -> ConfigFlowResult:
        self._reauth_entry = self.hass.config_entries.async_get_entry(
            self.context["entry_id"]
        )
        self._country = self._reauth_entry.data.get(CONF_COUNTRY, "RO")
        self._language = self._reauth_entry.data.get(CONF_LANGUAGE, "ro")
        session = async_get_clientsession(self.hass)
        try:
            self._config = await SebClient(session).async_fetch_config(
                self._country, self._language
            )
            self._authorize_url = build_authorize_url(
                self._config.rcu_base_url,
                self._config.client_id,
                brand=self._config.rcu_brand or "tefal",
                market=self._config.rcu_market or self._country,
                lang=self._config.rcu_lang or self._language,
            )
        except SebApiError:
            pass
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            values = parse_implicit_redirect(user_input[CONF_REDIRECT_RESULT])
            refresh_token = values.get("refresh_token")
            if not refresh_token or not await self._validate_refresh_token(
                refresh_token
            ):
                errors["base"] = "invalid_auth"
            else:
                self.hass.config_entries.async_update_entry(
                    self._reauth_entry,
                    data={**self._reauth_entry.data, CONF_REFRESH_TOKEN: refresh_token},
                )
                await self.hass.config_entries.async_reload(
                    self._reauth_entry.entry_id
                )
                return self.async_abort(reason="reauth_successful")

        schema = vol.Schema({vol.Required(CONF_REDIRECT_RESULT): str})
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=schema,
            errors=errors,
            description_placeholders={"authorize_url": self._authorize_url},
        )

    async def _validate_refresh_token(self, refresh_token: str):
        session = async_get_clientsession(self.hass)
        auth = SebAuth.from_refresh_token(
            session,
            rcu_base_url=self._config.rcu_base_url,
            client_id=self._config.client_id,
            refresh_token=refresh_token,
        )
        try:
            return await auth.async_refresh()
        except SebAuthError:
            return None
