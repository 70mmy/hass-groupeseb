"""Full HA setup test with the API layer mocked.

Exercises the real coordinator, platforms and entities (and the MQTT shadow
push path) without any network, using the captured shadow document. The live
network path is validated separately by scripts/probe.py.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.groupeseb.api.client import SebConfig
from custom_components.groupeseb.api.cognito import AwsCredentials
from custom_components.groupeseb.api.models import Appliance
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

COOK = Appliance(
    asset_id="00000000-0000-0000-0000-000000000000",
    thing_type="COO001",
    name="Consuela4food",
    domains=["PRO_COO"],
    model="APPLIANCE_1090",
)


class FakeShadowClient:
    """Captures the on_message callback; connect/subscribe are no-ops."""

    last_instance: "FakeShadowClient | None" = None

    def __init__(self, *, endpoint, region, credentials_provider, on_message, **kw):
        self.on_message = on_message
        self.things: list[str] = []
        self.cooking: list[tuple[str, str]] = []
        self.refreshed: list[tuple[str, str]] = []
        self.desired: list[tuple[str, dict]] = []
        FakeShadowClient.last_instance = self

    def connect(self):
        pass

    def add_thing(self, thing_name):
        self.things.append(thing_name)

    def request_shadow(self, thing_name):
        pass

    def add_cooking(self, thing_type, asset_id):
        self.cooking.append((thing_type, asset_id))

    def refresh_cooking(self, thing_type, asset_id):
        self.refreshed.append((thing_type, asset_id))

    def subscribe(self, topic):
        pass

    def publish(self, topic, payload=""):
        pass

    def update_desired(self, thing_name, desired):
        self.desired.append((thing_name, desired))

    def reconnect_with_fresh_credentials(self):
        pass

    def disconnect(self):
        pass


@pytest.fixture
def mocked_entry(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Tefal (RO)",
        data={"country": "RO", "language": "ro", "refresh_token": "TOK"},
        unique_id="groupeseb_test",
    )
    entry.add_to_hass(hass)

    auth = MagicMock()
    auth.async_refresh = AsyncMock()
    auth.async_valid_access_token = AsyncMock(return_value="ACCESS")
    auth.id_token = "IDTOKEN"

    creds = AwsCredentials("AKIA", "secret", "token", expiration=9e12)

    patches = [
        patch(
            "custom_components.groupeseb.coordinator.SebClient.async_fetch_config",
            AsyncMock(return_value=FAKE_CONFIG),
        ),
        patch(
            "custom_components.groupeseb.coordinator.SebClient.async_list_appliances",
            AsyncMock(return_value=[COOK]),
        ),
        patch(
            "custom_components.groupeseb.coordinator.SebAuth.from_refresh_token",
            return_value=auth,
        ),
        patch(
            "custom_components.groupeseb.coordinator.CognitoClient.async_get_credentials",
            AsyncMock(return_value=creds),
        ),
        patch("custom_components.groupeseb.coordinator.ShadowClient", FakeShadowClient),
    ]
    for p in patches:
        p.start()
    yield entry
    for p in patches:
        p.stop()


async def test_setup_creates_device_and_entities(
    hass, mocked_entry, shadow_get_accepted, cooking_status, recipe_cooking_status
):
    assert await hass.config_entries.async_setup(mocked_entry.entry_id)
    await hass.async_block_till_done()

    # The coordinator subscribed the Cook4me thing.
    assert FakeShadowClient.last_instance.things == [
        "COO001-00000000-0000-0000-0000-000000000000"
    ]

    dev_reg = dr.async_get(hass)
    device = dev_reg.async_get_device(identifiers={(DOMAIN, COOK.asset_id)})
    assert device is not None
    assert device.name == "Consuela4food"
    assert device.model == "APPLIANCE_1090"

    ent_reg = er.async_get(hass)
    entities = [e for e in ent_reg.entities.values() if e.platform == DOMAIN]
    keys = {e.unique_id for e in entities}
    # Generic + Cook4me entities both present.
    assert f"{COOK.asset_id}_connected" in keys
    assert f"{COOK.asset_id}_firmware" in keys
    assert f"{COOK.asset_id}_cooking_status" in keys
    assert f"{COOK.asset_id}_remaining_time" in keys

    # Push the captured shadow document through the MQTT callback.
    topic = f"$aws/things/{COOK.thing_name}/shadow/get/accepted"
    FakeShadowClient.last_instance.on_message(topic, shadow_get_accepted)
    await hass.async_block_till_done()

    conn = ent_reg.async_get_entity_id("binary_sensor", DOMAIN, f"{COOK.asset_id}_connected")
    fw = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{COOK.asset_id}_firmware")
    assert hass.states.get(conn).state == "off"  # device offline in the capture
    assert hass.states.get(fw).state == "5.1.35"

    # The coordinator subscribed the Cook4me's cooking topics.
    assert FakeShadowClient.last_instance.cooking == [("COO001", COOK.asset_id)]

    # Push a real cooking-status message on <thingType>/<assetId>/cookingStatus.
    FakeShadowClient.last_instance.on_message(
        f"COO001/{COOK.asset_id}/cookingStatus", cooking_status
    )
    await hass.async_block_till_done()

    status = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{COOK.asset_id}_cooking_status")
    program = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{COOK.asset_id}_current_program")
    cooking_bs = ent_reg.async_get_entity_id("binary_sensor", DOMAIN, f"{COOK.asset_id}_cooking")
    assert hass.states.get(status).state == "cooking"
    assert hass.states.get(program).state == "Low Stir Fry Cooking"
    assert hass.states.get(cooking_bs).state == "on"

    # Push a recipe-mode cooking status: the Recipe ID / Variant ID sensors
    # expose both ids for re-use with the send_recipe action.
    FakeShadowClient.last_instance.on_message(
        f"COO001/{COOK.asset_id}/cookingStatus", recipe_cooking_status
    )
    await hass.async_block_till_done()
    recipe_id = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{COOK.asset_id}_recipe_id")
    variant_id = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{COOK.asset_id}_variant_id")
    assert hass.states.get(recipe_id).state == "1040559"
    assert hass.states.get(variant_id).state == "318047"
    # Current step is shown 1-based (payload stepIndex 2 -> "3"), plus step type.
    step = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{COOK.asset_id}_current_step")
    step_type = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{COOK.asset_id}_step_type")
    assert hass.states.get(step).state == "3"
    assert hass.states.get(step_type).state == "Cooking"

    # The groupeseb.send_recipe service writes the recipe to the device shadow.
    assert hass.services.has_service(DOMAIN, "send_recipe")
    await hass.services.async_call(
        DOMAIN,
        "send_recipe",
        {"device_id": device.id, "recipe_id": "1040559", "variant_id": "318047"},
        blocking=True,
    )
    assert FakeShadowClient.last_instance.desired == [
        (
            COOK.thing_name,
            {"recipe": {"functionalId": "1040559", "variant": {"functionalId": "318047"}}},
        )
    ]

    assert await hass.config_entries.async_unload(mocked_entry.entry_id)
    await hass.async_block_till_done()
    # Service is removed when the last entry unloads.
    assert not hass.services.has_service(DOMAIN, "send_recipe")
