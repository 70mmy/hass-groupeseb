"""Data coordinator: one per account, push-driven by the AWS IoT shadow."""

from __future__ import annotations

import logging
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api.auth import SebAuth, SebAuthError, SebAuthInvalidAuth
from .api.client import SebApiError, SebClient, SebConfig
from .api.cognito import AwsCredentials, CognitoClient, CognitoError
from .api.models import Appliance, CookingStatus, ShadowDocument
from .api.shadow import ShadowClient
from .appliances import DeviceState, get_profile
from .const import (
    APPLIANCE_LIST_INTERVAL_SECONDS,
    AWS_REGION,
    COOKING_ALERT_SUFFIX,
    COOKING_REFRESH_INTERVAL_SECONDS,
    COOKING_STATUS_SUFFIX,
    CONF_COUNTRY,
    CONF_LANGUAGE,
    CONF_REFRESH_TOKEN,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


class TefalDataUpdateCoordinator(DataUpdateCoordinator[dict[str, DeviceState]]):
    """Owns auth, REST, Cognito and the MQTT shadow connection for one account."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=APPLIANCE_LIST_INTERVAL_SECONDS),
        )
        self.entry = entry
        self._session = async_get_clientsession(hass)
        self._client = SebClient(self._session)
        self._cognito = CognitoClient(self._session)
        self._config: SebConfig | None = None
        self._auth: SebAuth | None = None
        self._creds: AwsCredentials | None = None
        self._shadow: ShadowClient | None = None
        self.appliances: dict[str, Appliance] = {}
        self._thing_to_asset: dict[str, str] = {}
        self._region = AWS_REGION
        self._cancel_cooking_refresh = None

    # --- setup ------------------------------------------------------------
    async def async_setup(self) -> None:
        """Called once from async_setup_entry before the first refresh."""
        try:
            self._config = await self._client.async_fetch_config(
                self.entry.data[CONF_COUNTRY], self.entry.data[CONF_LANGUAGE]
            )
            if ".iot." in self._config.iot_mqtt_endpoint:
                self._region = self._config.iot_mqtt_endpoint.split(".iot.")[1].split(
                    "."
                )[0]
            self._auth = SebAuth.from_refresh_token(
                self._session,
                rcu_base_url=self._config.rcu_base_url,
                client_id=self._config.client_id,
                refresh_token=self.entry.data[CONF_REFRESH_TOKEN],
            )
            await self._auth.async_refresh()
        except SebAuthInvalidAuth as exc:
            raise ConfigEntryAuthFailed(str(exc)) from exc
        except (SebApiError, SebAuthError) as exc:
            raise UpdateFailed(f"setup failed: {exc}") from exc

        await self._async_refresh_appliances()
        await self._async_connect_shadow()

    async def _async_connect_shadow(self) -> None:
        assert self._config and self._auth
        self._creds = await self._cognito.async_get_credentials(self._auth.id_token)
        self._shadow = ShadowClient(
            endpoint=self._config.iot_mqtt_endpoint,
            region=self._region,
            credentials_provider=self._credentials,
            on_message=self._on_shadow_message,
        )
        await self.hass.async_add_executor_job(self._shadow.connect)
        for appliance in self.appliances.values():
            await self.hass.async_add_executor_job(
                self._shadow.add_thing, appliance.thing_name
            )
            if self._is_cooking_appliance(appliance):
                await self.hass.async_add_executor_job(
                    self._shadow.add_cooking,
                    appliance.thing_type,
                    appliance.asset_id,
                )
        # Re-request cooking status periodically (device also pushes on change).
        if self._cancel_cooking_refresh is None:
            self._cancel_cooking_refresh = async_track_time_interval(
                self.hass,
                self._async_refresh_cooking,
                timedelta(seconds=COOKING_REFRESH_INTERVAL_SECONDS),
            )

    def _is_cooking_appliance(self, appliance: Appliance) -> bool:
        profile = get_profile(appliance)
        return bool(profile and profile.has_cooking_status)

    async def _async_refresh_cooking(self, _now=None) -> None:
        if self._shadow is None:
            return
        for appliance in self.appliances.values():
            if self._is_cooking_appliance(appliance):
                await self.hass.async_add_executor_job(
                    self._shadow.refresh_cooking,
                    appliance.thing_type,
                    appliance.asset_id,
                )

    def _credentials(self) -> tuple[str, str, str]:
        assert self._creds is not None
        return (
            self._creds.access_key_id,
            self._creds.secret_key,
            self._creds.session_token,
        )

    # --- periodic REST poll (appliance list only; state is push) ----------
    async def _async_update_data(self) -> dict[str, DeviceState]:
        try:
            await self._async_ensure_credentials()
            await self._async_refresh_appliances()
        except SebAuthInvalidAuth as exc:
            raise ConfigEntryAuthFailed(str(exc)) from exc
        except (SebApiError, SebAuthError, CognitoError) as exc:
            raise UpdateFailed(str(exc)) from exc
        return self.data or self._empty_states()

    async def _async_refresh_appliances(self) -> None:
        assert self._auth and self._config
        access_token = await self._auth.async_valid_access_token()
        appliances = await self._client.async_list_appliances(
            access_token, profile_perimeter=self._config.profile_perimeter
        )
        known_things = set(self._thing_to_asset)
        self.appliances = {a.asset_id: a for a in appliances}
        self._thing_to_asset = {a.thing_name: a.asset_id for a in appliances}
        # Preserve any shadow/cooking state we already hold.
        prev = self.data or {}
        states: dict[str, DeviceState] = {}
        for asset_id, appliance in self.appliances.items():
            old = prev.get(asset_id)
            states[asset_id] = DeviceState(
                appliance=appliance,
                shadow=old.shadow if old else None,
                cooking=old.cooking if old else None,
                alert=old.alert if old else None,
            )
        self.async_set_updated_data(states)
        # Subscribe any newly paired things.
        if self._shadow is not None:
            for appliance in appliances:
                if appliance.thing_name not in known_things:
                    await self.hass.async_add_executor_job(
                        self._shadow.add_thing, appliance.thing_name
                    )
                    if self._is_cooking_appliance(appliance):
                        await self.hass.async_add_executor_job(
                            self._shadow.add_cooking,
                            appliance.thing_type,
                            appliance.asset_id,
                        )

    def _empty_states(self) -> dict[str, DeviceState]:
        return {
            a.asset_id: DeviceState(appliance=a) for a in self.appliances.values()
        }

    # --- credential renewal ----------------------------------------------
    async def _async_ensure_credentials(self) -> None:
        if self._creds is None or self._creds.expired():
            assert self._auth
            await self._auth.async_valid_access_token()
            self._creds = await self._cognito.async_get_credentials(
                self._auth.id_token
            )
            if self._shadow is not None:
                await self.hass.async_add_executor_job(
                    self._shadow.reconnect_with_fresh_credentials
                )

    # --- MQTT push --------------------------------------------------------
    def _on_shadow_message(self, topic: str, payload: dict) -> None:
        """Runs on the paho network thread; hop onto the HA loop to update."""
        self.hass.loop.call_soon_threadsafe(self._apply_message, topic, payload)

    @callback
    def _apply_message(self, topic: str, payload: dict) -> None:
        if topic.startswith("$aws/things/"):
            self._apply_shadow(topic, payload)
        elif topic.endswith(f"/{COOKING_STATUS_SUFFIX}"):
            self._apply_cooking(topic, payload)
        elif topic.endswith(f"/{COOKING_ALERT_SUFFIX}"):
            self._apply_alert(topic, payload)

    def _apply_shadow(self, topic: str, payload: dict) -> None:
        if topic.endswith("/rejected"):
            _LOGGER.debug("shadow request rejected on %s: %s", topic, payload)
            return
        asset_id = self._thing_to_asset.get(_thing_from_topic(topic))
        self._update_state(asset_id, shadow=ShadowDocument.from_json(payload))

    def _apply_cooking(self, topic: str, payload: dict) -> None:
        # Topic: <thingType>/<assetId>/cookingStatus
        asset_id = _asset_from_cooking_topic(topic)
        self._update_state(asset_id, cooking=CookingStatus.from_json(payload))

    def _apply_alert(self, topic: str, payload: dict) -> None:
        # Topic: <thingType>/<assetId>/alert
        asset_id = _asset_from_cooking_topic(topic)
        self._update_state(asset_id, alert=payload or {})

    def _update_state(
        self,
        asset_id: str | None,
        *,
        shadow: ShadowDocument | None = None,
        cooking: CookingStatus | None = None,
        alert: dict | None = None,
    ) -> None:
        if asset_id is None:
            return
        states = dict(self.data or {})
        current = states.get(asset_id)
        appliance = current.appliance if current else self.appliances.get(asset_id)
        if appliance is None:
            return
        states[asset_id] = DeviceState(
            appliance=appliance,
            shadow=shadow if shadow is not None else (current.shadow if current else None),
            cooking=cooking if cooking is not None else (current.cooking if current else None),
            alert=alert if alert is not None else (current.alert if current else None),
        )
        self.async_set_updated_data(states)

    # --- teardown ---------------------------------------------------------
    async def async_shutdown(self) -> None:
        await super().async_shutdown()
        if self._cancel_cooking_refresh is not None:
            self._cancel_cooking_refresh()
            self._cancel_cooking_refresh = None
        if self._shadow is not None:
            await self.hass.async_add_executor_job(self._shadow.disconnect)
            self._shadow = None

    def profile_for(self, asset_id: str):
        appliance = self.appliances.get(asset_id)
        return get_profile(appliance) if appliance else None

    # --- commands (shadow desired writes) ---------------------------------
    async def async_send_recipe(
        self, asset_id: str, recipe_id: str, variant_id: str
    ) -> None:
        """Send a recipe to an appliance (shadow desired 'recipe' block).

        Mirrors the app's 'send recipe to appliance' button: publishes
        {"recipe": {"functionalId": <recipe_id>, "variant": {"functionalId":
        <variant_id>}}} to the device shadow's desired state.
        """
        appliance = self.appliances.get(asset_id)
        if appliance is None:
            raise UpdateFailed(f"unknown appliance {asset_id}")
        if self._shadow is None:
            raise UpdateFailed("shadow connection not established")
        await self._async_ensure_credentials()
        desired = {
            "recipe": {
                "functionalId": recipe_id,
                "variant": {"functionalId": variant_id},
            }
        }
        await self.hass.async_add_executor_job(
            self._shadow.update_desired, appliance.thing_name, desired
        )
        _LOGGER.debug(
            "sent recipe %s/%s to %s", recipe_id, variant_id, appliance.thing_name
        )


def _thing_from_topic(topic: str) -> str:
    # $aws/things/<thing>/shadow/...
    parts = topic.split("/")
    if len(parts) >= 3 and parts[0] == "$aws" and parts[1] == "things":
        return parts[2]
    return ""


def _asset_from_cooking_topic(topic: str) -> str | None:
    # <thingType>/<assetId>/cookingStatus  (or /alert)
    parts = topic.split("/")
    return parts[1] if len(parts) >= 3 else None
