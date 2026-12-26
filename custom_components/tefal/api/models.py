"""Data models for the Tefal / Groupe SEB cloud API.

Field names mirror the JSON used by the official app (see ``docs/api.md``).
Parsing is deliberately tolerant: unknown fields are ignored and missing ones
default to ``None`` so new appliance types do not break existing ones.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


# --------------------------------------------------------------------------
# Appliance (from the appliance-list / IoT product REST)
# --------------------------------------------------------------------------
@dataclass(slots=True)
class Appliance:
    """A paired appliance on the user's account."""

    asset_id: str
    thing_type: str
    name: str | None = None
    domains: list[str] = field(default_factory=list)
    serial_number: str | None = None
    model: str | None = None  # e.g. APPLIANCE_1090
    cmmf: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_seb_product(cls, product: dict[str, Any]) -> "Appliance | None":
        """Parse one ``household.products[]`` entry from /common-api/profiles/me.

        Returns ``None`` for a product with no IoT identity (not connectable).
        """
        iot = product.get("iot") or {}
        asset_id = iot.get("functionalId")
        thing_type = iot.get("thingType")
        if not asset_id or not thing_type:
            return None
        domains = product.get("domains") or []
        if isinstance(domains, str):
            domains = [domains]
        return cls(
            asset_id=str(asset_id),
            thing_type=str(thing_type),
            name=product.get("name"),
            domains=list(domains),
            serial_number=product.get("cmmf"),
            model=product.get("appliance"),
            cmmf=product.get("cmmf"),
            raw=product,
        )

    @property
    def thing_name(self) -> str:
        """AWS IoT thing name: ``<thingType>-<assetId>`` (see gz.b in the app)."""
        return f"{self.thing_type}-{self.asset_id}"

    @property
    def first_domain(self) -> str | None:
        return self.domains[0] if self.domains else None

    @property
    def unique_id(self) -> str:
        return self.asset_id

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "Appliance":
        # Exact keys are confirmed against a captured appliance-list response;
        # several plausible spellings are accepted until then.
        asset_id = (
            data.get("assetId")
            or data.get("asset_id")
            or data.get("id")
            or data.get("serialNumber")
            or ""
        )
        thing_type = (
            data.get("thingType")
            or data.get("thing_type")
            or data.get("type")
            or ""
        )
        domains = data.get("domains") or data.get("domain") or []
        if isinstance(domains, str):
            domains = [domains]
        return cls(
            asset_id=str(asset_id),
            thing_type=str(thing_type),
            name=data.get("name") or data.get("nickname") or data.get("label"),
            domains=list(domains),
            serial_number=data.get("serialNumber") or str(asset_id) or None,
            raw=data,
        )


# --------------------------------------------------------------------------
# Device shadow (generic, all appliances) — kb1.a / kb1.c
# --------------------------------------------------------------------------
@dataclass(slots=True)
class ShadowStatus:
    connected: bool | None = None
    updating: bool | None = None
    synchronizing: bool | None = None
    last_connection: int | None = None
    last_disconnection: int | None = None
    firmware_update_status: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_json(cls, data: dict[str, Any] | None) -> "ShadowStatus":
        data = data or {}
        fw_update = data.get("firmwareUpdate") or {}
        return cls(
            connected=data.get("connected"),
            updating=data.get("updating"),
            synchronizing=data.get("synchronizing"),
            last_connection=data.get("lastConnection"),
            last_disconnection=data.get("lastDisconnection"),
            firmware_update_status=fw_update.get("updateStatus"),
            raw=data,
        )


@dataclass(slots=True)
class ShadowState:
    """One side (reported or desired) of the shadow's ``current`` block."""

    status: ShadowStatus = field(default_factory=ShadowStatus)
    firmware: Any = None
    next_firmware: Any = None
    localization: dict[str, Any] | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_json(cls, data: dict[str, Any] | None) -> "ShadowState":
        data = data or {}
        return cls(
            status=ShadowStatus.from_json(data.get("status")),
            firmware=data.get("firmware"),
            next_firmware=data.get("nextFirmware"),
            localization=data.get("localization"),
            raw=data,
        )

    @property
    def firmware_version(self) -> str | None:
        """Best human firmware version: the 'ui' file, else top-level version."""
        fw = self.firmware
        if not isinstance(fw, dict):
            return fw if isinstance(fw, str) and fw else None
        files = fw.get("files") or []
        by_type = {
            f.get("type"): f.get("version")
            for f in files
            if isinstance(f, dict) and f.get("version")
        }
        return by_type.get("ui") or by_type.get("wifi") or (fw.get("version") or None)

    @property
    def firmware_versions(self) -> dict[str, str]:
        fw = self.firmware if isinstance(self.firmware, dict) else {}
        return {
            f["type"]: f["version"]
            for f in (fw.get("files") or [])
            if isinstance(f, dict) and f.get("type") and f.get("version")
        }


@dataclass(slots=True)
class ShadowDocument:
    """Parsed ``$aws/things/<thing>/shadow/...`` document."""

    reported: ShadowState = field(default_factory=ShadowState)
    desired: ShadowState = field(default_factory=ShadowState)
    version: int | None = None
    timestamp: int | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def connected(self) -> bool:
        return bool(self.reported.status.connected)

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "ShadowDocument":
        # Handles both AWS shadow shapes:
        #   get/accepted:     {"state": {"reported":..., "desired":...}, "version":...}
        #   update/documents: {"current": {"state": {...}, "version":...}, ...}
        node = data.get("current") if isinstance(data.get("current"), dict) else data
        state = node.get("state") if isinstance(node.get("state"), dict) else node
        return cls(
            reported=ShadowState.from_json(state.get("reported")),
            desired=ShadowState.from_json(state.get("desired")),
            version=node.get("version") or data.get("version"),
            timestamp=node.get("timestamp") or data.get("timestamp"),
            raw=data,
        )


# --------------------------------------------------------------------------
# Cooking status (Cook4me and other cooking appliances) — fe0.a
# --------------------------------------------------------------------------
class CookingStatusValue(str, Enum):
    STOPPED = "stopped"
    READY = "ready"
    PAUSED = "paused"
    COOKING = "cooking"
    WARMING = "warming"
    DEPRESSURIZATION = "depressurization"
    DONE = "done"
    DELAYED = "delayed"
    KEEP_WARM = "keep warm"
    ALERT = "alert"

    @classmethod
    def parse(cls, value: Any) -> "CookingStatusValue | None":
        if value is None:
            return None
        try:
            return cls(str(value))
        except ValueError:
            return None


class CookingMode(str, Enum):
    MANUAL = "manual"
    PROGRAM = "program"
    RECIPE = "recipe"
    INGREDIENT_COOKING = "ingredientCooking"

    @classmethod
    def parse(cls, value: Any) -> "CookingMode | None":
        if value is None:
            return None
        try:
            return cls(str(value))
        except ValueError:
            return None


@dataclass(slots=True)
class CookingStatus:
    """Cook4me cooking status payload (``fe0.a``)."""

    status: CookingStatusValue | None = None
    mode: CookingMode | None = None
    remaining_time: int | None = None
    elapsed_time: int | None = None
    progress: int | None = None
    operation_start: str | None = None
    event_date: str | None = None
    recipe_title: str | None = None
    # The two ids the 'send_recipe' action needs:
    #   recipe_functional_id -> recipe grouping id (send_recipe's recipe_id)
    #   recipe_variant_id    -> variant id          (send_recipe's variant_id)
    recipe_functional_id: str | None = None
    recipe_variant_id: str | None = None
    step_index: int | None = None
    # Step type name/key from the payload (e.g. "Cooking"). The cooking status
    # does NOT carry a step description or the total step count — those live in
    # the recipe detail, which this integration does not fetch.
    step_type: str | None = None
    program_key: str | None = None
    program_name: str | None = None
    error: str | None = None
    alert_description: str | None = None
    notification: dict[str, Any] | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "CookingStatus":
        recipe = data.get("currentRecipe") or {}
        step = data.get("currentStep") or {}
        operation = data.get("currentOperation") or {}
        program = operation.get("program") or {}
        variant = recipe.get("variant") or {}
        return cls(
            status=CookingStatusValue.parse(data.get("currentStatus")),
            mode=CookingMode.parse(data.get("mode")),
            remaining_time=data.get("remainingTime"),
            elapsed_time=data.get("elapsedTime"),
            progress=data.get("progress"),
            operation_start=data.get("operationStart"),
            event_date=data.get("eventDate"),
            recipe_title=recipe.get("title"),
            recipe_functional_id=recipe.get("functionalId"),
            recipe_variant_id=variant.get("functionalId"),
            step_index=step.get("stepIndex"),
            step_type=(step.get("type") or {}).get("name")
            or (step.get("type") or {}).get("key"),
            program_key=program.get("key"),
            program_name=program.get("name"),
            error=data.get("error"),
            alert_description=data.get("alertDescr"),
            notification=data.get("notification"),
            raw=data,
        )
