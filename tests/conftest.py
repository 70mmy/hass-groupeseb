"""Shared test fixtures."""

import json
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Make the `groupeseb` custom component importable in tests."""
    yield


def load_fixture_json(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


@pytest.fixture
def shadow_get_accepted() -> dict:
    return load_fixture_json("shadow_get_accepted.json")


@pytest.fixture
def profiles_me() -> dict:
    return load_fixture_json("profiles_me.json")


@pytest.fixture
def cooking_status() -> dict:
    return load_fixture_json("cooking_status.json")


@pytest.fixture
def recipe_cooking_status() -> dict:
    return load_fixture_json("recipe_cooking_status.json")
