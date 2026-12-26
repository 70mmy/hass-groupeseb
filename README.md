# Groupe SEB — Home Assistant integration

Connects Home Assistant to Tefal / Groupe SEB connected appliances through the
same cloud API the official Android app uses, and exposes each appliance's
status as entities. Built appliance-agnostic; the first fully-mapped appliance
is the **Cook4me** multicooker, and any other SEB appliance falls back to a
generic connectivity + firmware profile.

> Unofficial. Not affiliated with or endorsed by Groupe SEB / Tefal.

## Status

Status monitoring plus the first command — `groupeseb.send_recipe` (send a recipe to an
appliance), confirmed live. See [`docs/commands.md`](docs/commands.md) for the full
command map and planned controls.

## How it works

```
config bootstrap → Salesforce OAuth (user-agent flow) → appliance list (REST)
→ AWS credentials (SEB-hosted Cognito) → AWS IoT device shadow over MQTT/WSS (SigV4)
```

State is **push**: the integration subscribes to each appliance's AWS IoT device
shadow and updates entities as the shadow changes. A slow REST poll only refreshes
the list of paired appliances. Details and the full capture: [`docs/api.md`](docs/api.md).

## Tested devices

| Appliance | IDs | Support | Verified |
|---|---|---|---|
| **Cook4me multicooker** | `thingType=COO001`, `model=APPLIANCE_1090`, `domain=PRO_COO` | Full profile: connectivity, firmware, live cooking status (status/mode/progress/timers, current program & recipe, `Recipe ID`/`Variant ID`), `send_recipe` | ✅ end-to-end against a real unit (fw 5.1.35) |
| Any other SEB appliance | — | Generic fallback: connectivity + firmware + a `Raw state` diagnostic sensor | ⚠️ untested — cooking/other features need that model's payload captured to add a profile |

Reverse-engineered and confirmed against the official Android app
`com.groupeseb.tefal.food` 36.1.0-RC2, account market **RO**. Other markets use the same
flow (pick the matching country/language at setup). If you run this on another appliance,
the `Raw state` diagnostic sensor and `scripts/probe.py` output are what's needed to add a
profile — contributions welcome.

## Install

**HACS (recommended):** HACS → ⋮ → *Custom repositories* → add `https://github.com/70mmy/hass-groupeseb`
as an *Integration* → install **Groupe SEB** → restart Home Assistant.

**Manual:** copy `custom_components/groupeseb/` into your HA `config/custom_components/` and restart.

Then: **Settings → Devices & Services → Add Integration → "Groupe SEB"**.

## Setup & signing in

The appliance must already be paired in the official Tefal app (pairing/Wi-Fi onboarding
stays in the app). The integration then signs in to the same Groupe SEB cloud.

1. **Country / language** — pick the ones your Tefal account uses (e.g. Romania / Romanian).
   This selects the right login and market.
2. **Open the sign-in link** shown in the dialog in a browser and log in to your Tefal account.
3. **Grab the redirect.** After login the browser is sent to an address that starts with
   `gsmoduser://tokens#…` and **fails to open** (it's the app's private OAuth redirect — this
   is expected). You need that address, or just the `refresh_token=…` value inside it:

   - **Firefox (easiest):** it shows "Firefox doesn't know how to open this address" but keeps
     the full `gsmoduser://tokens#…` URL in the **address bar** — click it, select all, copy.
   - **Chrome / Edge / Safari (reliable fallback):** *before* logging in, open DevTools
     (⌥⌘I / F12) → **Network** tab → tick **Preserve log**. Log in. The last request to
     `account.groupeseb.com` is a **302** whose **Response header** `location:` is
     `gsmoduser://tokens#…&refresh_token=…` — copy that value. (Filter the list by `token`
     to find it fast.)
4. **Paste it back** into the dialog. You can paste the whole `gsmoduser://tokens#…` URL **or**
   just the bare `refresh_token`. Only the refresh token is stored; your password is never seen
   by Home Assistant (the SEB connected app disables the OAuth password grant, and there is no
   browser-openable redirect URL — `gsmoduser://tokens` is the only callback it accepts).

If sign-in later stops working (the token was revoked, or you logged in again in the app so it
rotated), Home Assistant raises a reauth notification — repeat steps 2–4 to paste a fresh token.

## Entities

Every appliance: `Connected`, `Synchronizing`, `Updating firmware`, `Last connection`,
`Last disconnection`, `Firmware`, `Raw state` (diagnostic). Cook4me adds: `Status`,
`Mode`, `Remaining time`, `Elapsed time`, `Progress`, `Current step`, `Step type`,
`Current recipe`, `Current program`, `Recipe ID` and `Variant ID` (diagnostic), and
binary sensors `Cooking` and `Alert`.

`Current step` is 1-based to match the app (its "Pasul 3/10" shows as `3`). The live
cooking status carries only the step index and type — the **total step count and the
step description text are not in it** (they live in the recipe detail, which this
integration does not fetch).

`Recipe ID` and `Variant ID` are the two identifiers the `groupeseb.send_recipe` action
takes, so an automation can read the recipe you ran and re-send it later.

The cooking sensors are fed by dedicated MQTT topics (`<thingType>/<assetId>/cookingStatus` and
`/alert`), separate from the device shadow — confirmed live against a cooking Cook4me. See
[`docs/api.md`](docs/api.md).

## Services

`groupeseb.send_recipe` — send a recipe to an appliance (the app's "send to my appliance"
button). It writes the recipe to the device's desired shadow; the appliance loads it and
you press *start* on the device.

```yaml
service: groupeseb.send_recipe
target:
  device_id: <your Cook4me>
data:
  recipe_id: "1040559"    # recipe grouping functionalId (bare number)
  variant_id: "318047"    # recipe variant functionalId (bare number)
```

See [`docs/commands.md`](docs/commands.md) for the full command map.

## Development

```
# API/client validation (hits the live account; needs .env — see .env.example)
python -m venv .venv && .venv/bin/pip install aiohttp "paho-mqtt>=2.0"
.venv/bin/python scripts/probe.py

# Tests (Home Assistant harness; Python 3.13)
python3.13 -m venv .venv-test
.venv-test/bin/pip install pytest-homeassistant-custom-component paho-mqtt aiohttp
.venv-test/bin/python -m pytest
```

`.env`, captures (`re/`) and the local HA config are git-ignored and contain secrets.

## Repo layout

| path | what |
|---|---|
| `custom_components/groupeseb/api/` | standalone client: auth, REST, Cognito, SigV4, MQTT shadow |
| `custom_components/groupeseb/appliances/` | per-appliance entity profiles (descriptor registry) |
| `custom_components/groupeseb/` | HA plumbing: config flow, coordinator, entities, platforms |
| `scripts/probe.py` | end-to-end live check + shadow capture |
| `docs/` | reverse-engineered API (`api.md`) and command spec (`commands.md`) |
| `tests/` | unit + mocked-setup tests |
