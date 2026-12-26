"""Unit tests for API models and appliance profiles (no network)."""

import json

from custom_components.groupeseb.api.models import (
    Appliance,
    CookingMode,
    CookingStatus,
    CookingStatusValue,
    ShadowDocument,
)
from custom_components.groupeseb.api.shadow import (
    desired_update_payload,
    shadow_update_topic,
)
from custom_components.groupeseb.appliances import get_profile


def test_send_recipe_shadow_payload_matches_app():
    # Exactly what the app's "send to my appliance" button publishes.
    topic = shadow_update_topic("COO001-abc")
    payload = desired_update_payload(
        {"recipe": {"functionalId": "1040559", "variant": {"functionalId": "318047"}}}
    )
    assert topic == "$aws/things/COO001-abc/shadow/update"
    assert json.loads(payload) == {
        "state": {
            "desired": {
                "recipe": {
                    "functionalId": "1040559",
                    "variant": {"functionalId": "318047"},
                }
            }
        }
    }


def test_appliance_from_seb_product_requires_iot(profiles_me):
    products = profiles_me["household"]["products"]
    cook = Appliance.from_seb_product(products[0])
    assert cook is not None
    assert cook.thing_type == "COO001"
    assert cook.model == "APPLIANCE_1090"
    assert cook.domains == ["PRO_COO"]
    assert cook.thing_name == "COO001-00000000-0000-0000-0000-000000000000"

    # A product with no IoT identity is not connectable -> skipped.
    assert Appliance.from_seb_product(products[1]) is None


def test_shadow_get_accepted_parses(shadow_get_accepted):
    doc = ShadowDocument.from_json(shadow_get_accepted)
    assert doc.connected is False
    assert doc.version == 148
    status = doc.reported.status
    assert status.last_connection == 1798227979047
    assert status.firmware_update_status == "SUCCEEDED"
    # Firmware version comes from the 'ui' file in files[].
    assert doc.reported.firmware_version == "5.1.35"
    assert doc.reported.firmware_versions == {"ui": "5.1.35", "wifi": "3.8.1"}


def test_shadow_update_documents_shape():
    # update/documents nests state under "current".
    payload = {
        "current": {
            "state": {"reported": {"status": {"connected": True}}},
            "version": 200,
        },
        "timestamp": 123,
    }
    doc = ShadowDocument.from_json(payload)
    assert doc.connected is True
    assert doc.version == 200


def test_cooking_status_parse():
    payload = {
        "currentStatus": "cooking",
        "mode": "program",
        "remainingTime": 600,
        "elapsedTime": 120,
        "progress": 20,
        "currentOperation": {"program": {"key": "STEAM", "name": "Steam"}},
    }
    cooking = CookingStatus.from_json(payload)
    assert cooking.status is CookingStatusValue.COOKING
    assert cooking.mode is CookingMode.PROGRAM
    assert cooking.remaining_time == 600
    assert cooking.program_name == "Steam"


def test_cooking_status_recipe_ids(recipe_cooking_status):
    # Captured live while running a recipe: both ids must be kept separately,
    # matching the groupeseb.send_recipe action's recipe_id / variant_id.
    c = CookingStatus.from_json(recipe_cooking_status)
    assert c.mode is CookingMode.RECIPE
    assert c.recipe_title == "Ciorbă de văcuță"
    assert c.recipe_functional_id == "1040559"  # send_recipe recipe_id
    assert c.recipe_variant_id == "318047"       # send_recipe variant_id
    assert c.progress == 58
    assert c.status is CookingStatusValue.WARMING
    # Step info available from the payload (0-based index + step type only).
    assert c.step_index == 2          # app shows "3" (index + 1)
    assert c.step_type == "Cooking"


def test_cooking_status_real_capture(cooking_status):
    # The exact payload captured live from a Cook4me mid-program.
    c = CookingStatus.from_json(cooking_status)
    assert c.status is CookingStatusValue.COOKING
    assert c.elapsed_time == 158
    assert c.program_key == "PROGRAM_200143"
    assert c.program_name == "Low Stir Fry Cooking"
    assert c.operation_start == "2026-12-25T21:45:24.000+02"
    # Fields absent for this program type stay None (no crash).
    assert c.remaining_time is None
    assert c.mode is None


def test_unknown_values_are_tolerated():
    cooking = CookingStatus.from_json({"currentStatus": "mars-landing"})
    assert cooking.status is None  # unknown enum -> None, no crash


def test_profile_selection_cook4me():
    cook = Appliance(asset_id="a", thing_type="COO001", domains=["PRO_COO"])
    profile = get_profile(cook)
    assert profile.key == "cook4me"
    assert profile.has_cooking_status is True
    keys = {d.key for d in profile.sensors}
    # generic + cook4me sensors are both present.
    assert {"firmware", "cooking_status", "remaining_time"} <= keys


def test_profile_selection_generic_fallback():
    unknown = Appliance(asset_id="a", thing_type="XYZ999", domains=["PRO_XYZ"])
    profile = get_profile(unknown)
    assert profile.key == "generic"
    assert profile.has_cooking_status is False
