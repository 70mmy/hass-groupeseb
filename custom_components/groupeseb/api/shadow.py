"""AWS IoT device-shadow client over MQTT/WebSocket (paho-mqtt).

Connects to the AWS IoT device gateway with a SigV4-presigned WSS URL signed by
the temporary Cognito credentials, subscribes to a thing's shadow topics, and
invokes a callback with each raw shadow document. Runs paho's network loop on
its own background thread.
"""

from __future__ import annotations

import json
import logging
import ssl
import threading
import uuid
from collections.abc import Callable
from typing import Any

import paho.mqtt.client as mqtt

from ..const import (
    COOKING_ALERT_SUFFIX,
    COOKING_REFRESH_SUFFIX,
    COOKING_STATUS_SUFFIX,
)
from .sigv4 import presign_iot_wss_path

_LOGGER = logging.getLogger(__name__)

# Credentials provider: returns (access_key, secret_key, session_token).
CredentialsProvider = Callable[[], tuple[str, str, str]]
# Message callback: (topic, parsed_json_payload).
MessageCallback = Callable[[str, dict[str, Any]], None]


def shadow_topics(thing_name: str) -> list[str]:
    base = f"$aws/things/{thing_name}/shadow"
    return [
        f"{base}/get/accepted",
        f"{base}/get/rejected",
        f"{base}/update/accepted",
        f"{base}/update/documents",
        f"{base}/update/delta",
    ]


def cooking_status_topic(thing_type: str, asset_id: str) -> str:
    return f"{thing_type}/{asset_id}/{COOKING_STATUS_SUFFIX}"


def cooking_alert_topic(thing_type: str, asset_id: str) -> str:
    return f"{thing_type}/{asset_id}/{COOKING_ALERT_SUFFIX}"


def cooking_refresh_topic(thing_type: str, asset_id: str) -> str:
    return f"{thing_type}/{asset_id}/{COOKING_REFRESH_SUFFIX}"


def shadow_update_topic(thing_name: str) -> str:
    return f"$aws/things/{thing_name}/shadow/update"


def desired_update_payload(desired: dict) -> str:
    """Wrap a desired-state object the way the app does: {"state":{"desired":…}}."""
    return json.dumps({"state": {"desired": desired}}, separators=(",", ":"))


def _new_client(client_id: str) -> mqtt.Client:
    # Support both paho-mqtt 1.x and 2.x.
    try:  # paho-mqtt >= 2.0
        return mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION1,
            client_id=client_id,
            transport="websockets",
        )
    except (AttributeError, TypeError):  # paho-mqtt 1.x
        return mqtt.Client(client_id=client_id, transport="websockets")


class ShadowClient:
    def __init__(
        self,
        *,
        endpoint: str,
        region: str,
        credentials_provider: CredentialsProvider,
        on_message: MessageCallback,
        client_id: str | None = None,
        on_connect: Callable[[], None] | None = None,
        on_disconnect: Callable[[], None] | None = None,
    ) -> None:
        self._endpoint = endpoint
        self._region = region
        self._creds = credentials_provider
        self._on_message = on_message
        self._on_connect_cb = on_connect
        self._on_disconnect_cb = on_disconnect
        self._client_id = client_id or f"ha-tefal-{uuid.uuid4().hex[:12]}"
        self._things: set[str] = set()
        # Cooking-capable appliances, as (thing_type, asset_id).
        self._cooking: set[tuple[str, str]] = set()
        self._client: mqtt.Client | None = None
        self._lock = threading.Lock()

    # --- lifecycle --------------------------------------------------------
    def connect(self) -> None:
        access_key, secret_key, session_token = self._creds()
        path = presign_iot_wss_path(
            host=self._endpoint,
            region=self._region,
            access_key=access_key,
            secret_key=secret_key,
            session_token=session_token,
        )
        client = _new_client(self._client_id)
        client.on_connect = self._handle_connect
        client.on_message = self._handle_message
        client.on_disconnect = self._handle_disconnect
        client.ws_set_options(path=path, headers={"Host": self._endpoint})
        ctx = ssl.create_default_context()
        client.tls_set_context(ctx)
        client.connect(self._endpoint, 443, keepalive=60)
        self._client = client
        client.loop_start()

    def disconnect(self) -> None:
        if self._client is not None:
            self._client.loop_stop()
            self._client.disconnect()
            self._client = None

    def reconnect_with_fresh_credentials(self) -> None:
        """Re-presign with current credentials and reconnect (creds rotate ~hourly)."""
        self.disconnect()
        self.connect()

    # --- subscriptions ----------------------------------------------------
    def add_thing(self, thing_name: str) -> None:
        with self._lock:
            self._things.add(thing_name)
        if self._client is not None:
            self._subscribe_thing(thing_name)
            self.request_shadow(thing_name)

    def _subscribe_thing(self, thing_name: str) -> None:
        assert self._client is not None
        for topic in shadow_topics(thing_name):
            self._client.subscribe(topic, qos=0)

    def request_shadow(self, thing_name: str) -> None:
        """Publish an empty message to .../shadow/get to pull current state."""
        if self._client is not None:
            self._client.publish(
                f"$aws/things/{thing_name}/shadow/get", payload="", qos=0
            )

    def add_cooking(self, thing_type: str, asset_id: str) -> None:
        """Subscribe to an appliance's cooking-status + alert topics and refresh."""
        with self._lock:
            self._cooking.add((thing_type, asset_id))
        if self._client is not None:
            self._subscribe_cooking(thing_type, asset_id)
            self.refresh_cooking(thing_type, asset_id)

    def _subscribe_cooking(self, thing_type: str, asset_id: str) -> None:
        assert self._client is not None
        self._client.subscribe(cooking_status_topic(thing_type, asset_id), qos=0)
        self._client.subscribe(cooking_alert_topic(thing_type, asset_id), qos=0)

    def refresh_cooking(self, thing_type: str, asset_id: str) -> None:
        """Publish '{}' to getCookingStatus to make the device re-emit status."""
        if self._client is not None:
            self._client.publish(
                cooking_refresh_topic(thing_type, asset_id), payload="{}", qos=0
            )

    def update_desired(self, thing_name: str, desired: dict) -> None:
        """Write a desired-state block to the device shadow (QoS 1).

        This is how the app sends commands (e.g. the 'send recipe to appliance'
        button publishes {"recipe": {...}}). Raises if not connected.
        """
        if self._client is None:
            raise RuntimeError("shadow client not connected")
        self._client.publish(
            shadow_update_topic(thing_name),
            payload=desired_update_payload(desired),
            qos=1,
        )

    def subscribe(self, topic: str) -> None:
        """Subscribe to an arbitrary topic (diagnostics / probing)."""
        if self._client is not None:
            self._client.subscribe(topic, qos=0)

    def publish(self, topic: str, payload: str = "") -> None:
        """Publish to an arbitrary topic (e.g. the cooking-status refresh)."""
        if self._client is not None:
            self._client.publish(topic, payload=payload, qos=0)

    # --- paho callbacks ---------------------------------------------------
    def _handle_connect(self, client, userdata, flags, rc, *args) -> None:
        if rc != 0:
            _LOGGER.warning("MQTT connect failed rc=%s", rc)
            return
        _LOGGER.debug("MQTT connected as %s", self._client_id)
        with self._lock:
            things = list(self._things)
            cooking = list(self._cooking)
        for thing in things:
            self._subscribe_thing(thing)
            self.request_shadow(thing)
        for thing_type, asset_id in cooking:
            self._subscribe_cooking(thing_type, asset_id)
            self.refresh_cooking(thing_type, asset_id)
        if self._on_connect_cb:
            self._on_connect_cb()

    def _handle_disconnect(self, client, userdata, rc, *args) -> None:
        _LOGGER.debug("MQTT disconnected rc=%s", rc)
        if self._on_disconnect_cb:
            self._on_disconnect_cb()

    def _handle_message(self, client, userdata, msg) -> None:
        try:
            payload = json.loads(msg.payload.decode("utf-8")) if msg.payload else {}
        except (ValueError, UnicodeDecodeError):
            _LOGGER.debug("non-JSON message on %s", msg.topic)
            return
        try:
            self._on_message(msg.topic, payload)
        except Exception:  # noqa: BLE001 - never let a callback kill the loop
            _LOGGER.exception("error handling shadow message on %s", msg.topic)
