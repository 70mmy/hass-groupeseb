#!/usr/bin/env python3
"""Standalone end-to-end probe for the Tefal / Groupe SEB cloud API.

Reads credentials from the project's ``.env`` (TEFAL_EMAIL / TEFAL_PASSWORD, or
TEFAL_REFRESH_TOKEN), then:

  config bootstrap -> OAuth login -> appliance list -> AWS credentials
  -> MQTT shadow subscribe -> dump live shadow documents.

It is the checkpoint that proves the client works before any Home Assistant
code runs. Tokens and credentials are never printed.

Usage:
    .venv/bin/python scripts/probe.py            # ~25s shadow capture
    .venv/bin/python scripts/probe.py --seconds 60 --save re/captures/shadow.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

import aiohttp  # noqa: E402

from custom_components.groupeseb.api.auth import (  # noqa: E402
    SebAuth,
    SebAuthInvalidAuth,
)
from custom_components.groupeseb.api.client import SebClient  # noqa: E402
from custom_components.groupeseb.api.cognito import CognitoClient  # noqa: E402
from custom_components.groupeseb.api.shadow import ShadowClient  # noqa: E402


def load_dotenv(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    if not path.exists():
        return env
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        env[key.strip()] = value.strip()
    return env


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=int, default=25)
    parser.add_argument("--save", type=str, default="")
    parser.add_argument(
        "--wildcard",
        action="store_true",
        help="also subscribe to $aws/things/<thing>/# to catch every topic",
    )
    parser.add_argument(
        "--cooking",
        action="store_true",
        help="subscribe to <thingType>/<assetId>/cookingStatus + /alert and "
        "publish {} to /getCookingStatus to pull live cooking status",
    )
    args = parser.parse_args()

    env = {**load_dotenv(REPO_ROOT / ".env"), **os.environ}
    email = env.get("TEFAL_EMAIL")
    password = env.get("TEFAL_PASSWORD")
    refresh_token = env.get("TEFAL_REFRESH_TOKEN")
    country = env.get("TEFAL_COUNTRY", "RO")
    lang = env.get("TEFAL_LANGUAGE", "ro")

    if not refresh_token and not (email and password):
        print("ERROR: set TEFAL_EMAIL/TEFAL_PASSWORD or TEFAL_REFRESH_TOKEN in .env")
        return 2

    async with aiohttp.ClientSession() as session:
        client = SebClient(session)

        print("1) config bootstrap ...")
        config = await client.async_fetch_config(country, lang)
        print(f"   rcu={config.rcu_base_url} market={config.rcu_market} "
              f"perimeter={config.profile_perimeter}")
        print(f"   iot_endpoint={config.iot_mqtt_endpoint}")

        print("2) authenticate ...")
        auth = SebAuth(
            session,
            rcu_base_url=config.rcu_base_url,
            client_id=config.client_id,
        )
        if refresh_token:
            auth = SebAuth.from_refresh_token(
                session,
                rcu_base_url=config.rcu_base_url,
                client_id=config.client_id,
                refresh_token=refresh_token,
            )
            await auth.async_refresh()
            print("   ok (refresh token)")
        else:
            try:
                await auth.login_password(email, password)
                print("   ok (password grant)")
            except SebAuthInvalidAuth as exc:
                print(f"   password grant rejected: {exc}")
                print("   -> the connected app likely disallows ROPC; "
                      "provide TEFAL_REFRESH_TOKEN instead (see docs).")
                return 3

        print("3) appliance list ...")
        access_token = await auth.async_valid_access_token()
        appliances = await client.async_list_appliances(
            access_token, profile_perimeter=config.profile_perimeter
        )
        for a in appliances:
            print(f"   - {a.name!r} thingType={a.thing_type} model={a.model} "
                  f"domains={a.domains} thing={a.thing_name}")
        if not appliances:
            print("   (no connectable appliances found)")
            return 0

        print("4) AWS credentials (Cognito) ...")
        cognito = CognitoClient(session)
        creds = await cognito.async_get_credentials(auth.id_token)
        ttl = int(creds.expiration - time.time())
        print(f"   ok, temp creds valid ~{ttl}s (region derived from endpoint)")

        print(f"5) MQTT shadow subscribe for {args.seconds}s ...")
        region = config.iot_mqtt_endpoint.split(".iot.")[1].split(".")[0]
        captured: list[dict] = []

        def on_message(topic: str, payload: dict) -> None:
            short = topic.split("/shadow/")[-1] if "/shadow/" in topic else topic
            print(f"   [msg] .../{short}  ({len(json.dumps(payload))} bytes)")
            captured.append({"topic": topic, "payload": payload})

        shadow = ShadowClient(
            endpoint=config.iot_mqtt_endpoint,
            region=region,
            credentials_provider=lambda: (
                creds.access_key_id,
                creds.secret_key,
                creds.session_token,
            ),
            on_message=on_message,
            on_connect=lambda: print("   [mqtt] connected"),
            on_disconnect=lambda: print("   [mqtt] disconnected"),
        )
        shadow.connect()
        for a in appliances:
            shadow.add_thing(a.thing_name)
        if args.wildcard:
            await asyncio.sleep(1)
            for a in appliances:
                topic = f"$aws/things/{a.thing_name}/#"
                print(f"   [sub] {topic}")
                shadow.subscribe(topic)
        if args.cooking:
            await asyncio.sleep(1)
            for a in appliances:
                base = f"{a.thing_type}/{a.asset_id}"
                for suffix in ("cookingStatus", "alert"):
                    print(f"   [sub] {base}/{suffix}")
                    shadow.subscribe(f"{base}/{suffix}")
            await asyncio.sleep(1)
            for a in appliances:
                refresh = f"{a.thing_type}/{a.asset_id}/getCookingStatus"
                print(f"   [pub] {refresh} <- '{{}}'")
                shadow.publish(refresh, "{}")
        await asyncio.sleep(args.seconds)
        shadow.disconnect()

        print(f"\nCaptured {len(captured)} shadow message(s).")
        if captured:
            latest = captured[-1]
            print("Latest payload (device state is not secret):")
            print(json.dumps(latest["payload"], indent=2)[:4000])
        if args.save and captured:
            Path(args.save).parent.mkdir(parents=True, exist_ok=True)
            Path(args.save).write_text(json.dumps(captured, indent=2))
            print(f"Saved {len(captured)} message(s) to {args.save}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
