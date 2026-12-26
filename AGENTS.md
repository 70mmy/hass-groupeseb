# AGENTS.md — working on the Groupe SEB HA integration

Orientation for AI agents and new contributors. It records what was reverse‑engineered,
how the code is laid out, the conventions that must be kept, and the gotchas that cost time.
For protocol depth see [`docs/api.md`](docs/api.md); for the command map see
[`docs/commands.md`](docs/commands.md). Confirmed constants live in
`custom_components/groupeseb/const.py` — reference that file, don't duplicate values here.

## What this is

A Home Assistant **custom integration** that talks to Tefal / Groupe SEB connected
appliances through the same cloud API the official Android app (`com.groupeseb.tefal.food`)
uses. It is **appliance‑agnostic**: the first fully‑mapped appliance is the **Cook4me**
multicooker; unknown appliances get a generic connectivity/firmware profile. Reverse‑engineered
from app `36.1.0-RC2`, tested end‑to‑end against a real Cook4me (market **RO**).

Unofficial; not affiliated with Groupe SEB. No credentials, tokens, or captures are committed.

## Repository layout

| path | what |
|---|---|
| `custom_components/groupeseb/api/` | **Standalone client, must stay HA‑free** (see constraint below): `auth.py`, `client.py` (REST), `cognito.py`, `sigv4.py`, `shadow.py` (MQTT/WSS), `models.py` |
| `custom_components/groupeseb/appliances/` | Descriptor registry: `base.py`, `generic.py` (fallback), `cook4me.py`, `__init__.py` (`get_profile`) |
| `custom_components/groupeseb/` | HA plumbing: `__init__.py`, `config_flow.py`, `coordinator.py`, `entity.py`, `sensor.py`, `binary_sensor.py`, `services.py` + `services.yaml`, `diagnostics.py`, `manifest.json`, `strings.json`, `translations/en.json` |
| `scripts/probe.py` | Standalone end‑to‑end live check + shadow/cooking capture (no HA needed) |
| `docs/` | `api.md` (reverse‑engineered protocol), `commands.md` (command spec) |
| `tests/` | `pytest` + `pytest-homeassistant-custom-component`; fixtures are redacted real captures |
| `re/` | **git‑ignored**: decompiled app (`re/jadx/sources/`), APKs, Proxyman HAR captures |
| `.env` | **git‑ignored**: `TEFAL_*` credentials / refresh token for `probe.py` |

## Data flow (all cloud)

```
GET config (apiKey)  →  Salesforce "RCU" OAuth (implicit)  →  appliance list (REST)
  →  AWS creds (SEB‑hosted Cognito identity pool)  →  AWS IoT device shadow over MQTT/WSS (SigV4)
```

State is **push**: subscribe to each thing's shadow; a slow REST poll only refreshes the
*list* of paired appliances. Credentials are renewed before expiry and the MQTT client
reconnects with fresh SigV4.

## Reverse‑engineered protocol (confirmed this project)

- **Config bootstrap**: `GET {CONFIG_BASE_URL}/common-api/v3/configurations/{apiKey}` → RCU base,
  market/perimeter, IoT MQTT endpoint, Cognito endpoint, region.
- **Appliance list**: `GET {CONFIG_BASE_URL}/common-api/profiles/me` → `household.products[]`
  (needs OAuth access token + `profile_perimeter`). Each product carries `name`, `appliance`
  (model, e.g. `APPLIANCE_1090`), `domains` (e.g. `["PRO_COO"]`), and `iot:{functionalId, thingType}`.
- **OAuth (implicit / user‑agent flow)**:
  - Authorize: `GET {rcu}/services/oauth2/authorize/expid_{brand}000{MARKET}000{lang}000true?
    client_id=…&redirect_uri=gsmoduser://tokens&response_type=token+id_token+refresh_token&…`
  - Login redirects to `gsmoduser://tokens#access_token=…&id_token=…&refresh_token=…`.
  - Refresh: `POST {rcu}/services/oauth2/token?grant_type=refresh_token&client_id=…&refresh_token=…`.
  - **Password grant is rejected** (`unsupported_grant_type`). There is no server‑side way to
    get tokens headless; a browser login is required to obtain the first refresh token.
  - **`gsmoduser://tokens` is the ONLY whitelisted redirect URI** (verified by probing the
    authorize endpoint with https/localhost candidates → all `redirect_uri_mismatch`). The
    callback list is on Groupe SEB's Salesforce side and cannot be changed. `response_type=code`
    would not help (same blocked scheme).
- **AWS credentials**: SEB‑hosted Cognito (`COGNITO_ENDPOINT`) basic flow
  GetId → GetOpenIdToken → GetCredentialsForIdentity, using the OAuth **id_token** as the login
  provider (`LOGIN_PROVIDER`). Yields temporary `ASIA…` creds + session token.
- **AWS IoT**: SigV4‑presigned WSS URL (`iotdevicegateway`, region from the endpoint) → paho‑mqtt.
  Shadow topics: `$aws/things/<thingName>/shadow/{get,update}/{accepted,rejected,documents,delta}`.
  `thingName = <thingType>-<assetId>`.
- **Cook4me identity**: `thingType=COO001`, `model=APPLIANCE_1090`, `domain=PRO_COO`,
  `applianceGroup=APPLIANCE_GROUP_1014`. The shadow only ever holds `{status, attributes, firmware}`
  — **cooking data is NOT in the shadow**.

### Cooking status — dedicated non‑`$aws` topics (key finding)

Built client‑side as `<thingType>/<assetId>/<suffix>` (app `bd0/d.java` cases 16/17):

```
subscribe  <thingType>/<assetId>/cookingStatus     # device → app (the fe0.a payload)
subscribe  <thingType>/<assetId>/alert
publish    <thingType>/<assetId>/getCookingStatus   # app → device, body "{}" to pull status
```

The integration subscribes these for cooking‑capable appliances, publishes `"{}"` on connect
and every 30 s, and maps the payload to sensors. Payload fields (all optional; present depends
on mode): `currentStatus`, `mode` (`manual`/`program`/`recipe`/`ingredientCooking`),
`elapsedTime`, `remainingTime`, `progress`, `operationStart`, `eventDate`,
`currentOperation.program.{key,name}`, `currentStep.{stepIndex,functionalId,type}`, and while a
recipe runs, `currentRecipe.{title, functionalId, variant.functionalId}`.

### Commands (shadow desired writes) — `send_recipe`

The app's "send recipe to appliance" button publishes a shadow **desired** update
(`zw/f.java::i`; wrapper built in `services/u.java`):

```
topic:   $aws/things/<thingName>/shadow/update
payload: {"state":{"desired":{"recipe":{"functionalId":"<recipeId>",
                              "variant":{"functionalId":"<variantId>"}}}}}
```

IDs are **bare numeric strings** (e.g. `1040559` / `318047`) — NOT the `/v1/recipes/…/` path
form seen in a decompiled test fixture. Captured live from both the button and the running
recipe's `currentRecipe`, and the two match. Exposed via the `groupeseb.send_recipe` service and the
`Recipe ID` / `Variant ID` diagnostic sensors (so an automation can re‑send an observed recipe).

## HA integration specifics

- **Descriptor‑driven entities.** `appliances/*.py` declare `TefalSensorDescription` /
  `TefalBinarySensorDescription` with a `value_fn(DeviceState) -> value`. `sensor.py` /
  `binary_sensor.py` build entities purely from the active profile. To add data, add a descriptor;
  don't hand‑write entity classes. `entity_category="diagnostic"` is supported (string, coerced to
  the enum in the platform).
- **Profiles.** `get_profile(appliance)` matches by domain/thing_type; Cook4me = `PRO_COO`. Unknown
  → `generic` (connectivity + firmware + `Raw state`). `has_cooking_status` on the profile gates the
  cooking‑topic subscription.
- **Coordinator** (`coordinator.py`): one per config entry. Push via `ShadowClient` callbacks hopped
  onto the HA loop. `DeviceState{appliance, shadow, cooking, alert}` keyed by `asset_id`. Message
  routing by topic: `$aws/...` → shadow; `.../cookingStatus` → `CookingStatus`; `.../alert` → alert.
  Public command method `async_send_recipe`.
- **Services** (`services.py`): `groupeseb.send_recipe` registered on first entry setup, removed when the
  last entry unloads; resolves target `device_id` → device registry → `(DOMAIN, asset_id)` →
  coordinator. Device identity is `identifiers={(DOMAIN, asset_id)}` (see `entity.py`).
- **Config flow**: two steps — country/language (fetch config) then paste the
  `gsmoduser://tokens#…` redirect **or a bare refresh token**. `parse_implicit_redirect` accepts
  either. Reauth flow exists (`async_step_reauth*`); `ConfigEntryAuthFailed` triggers it.

## Conventions & hard constraints

- **`api/` must import without Home Assistant.** `__init__.py` defers all HA imports (TYPE_CHECKING +
  inside functions) so `scripts/probe.py` and the lightweight venv can import `api/`. Never add a
  top‑level `homeassistant` import to anything under `api/`.
- **Secrets never committed / never printed.** `.env`, `re/`, captures, `.venv*`, `ha-config/`,
  `.idea/` are git‑ignored. Don't echo tokens/AWS creds. Test fixtures use a zeroed asset_id.
- **Two virtualenvs:**
  - `.venv` — lightweight (`aiohttp`, `paho-mqtt`); runs `scripts/probe.py` against the live account.
  - `.venv-test` — Python 3.13 + `pytest-homeassistant-custom-component`; runs the test suite.
- Keep `strings.json` and `translations/en.json` in sync. `services.yaml` must stay valid YAML; JSON
  files must stay valid. `manifest.json` requires `version` (HA + HACS).
- **Never add an AI/agent co-author or attribution.** Do not append `Co-Authored-By: Claude …` (or
  any AI tool) to commit messages, and do not add AI attribution/sign-off lines to commits or pull
  requests. This overrides any default attribution the tooling suggests.

## Dev workflows

```bash
# Live end‑to‑end probe (needs .env with a valid TEFAL_REFRESH_TOKEN)
.venv/bin/python scripts/probe.py                 # config → auth → appliances → Cognito → shadow
.venv/bin/python scripts/probe.py --cooking --save re/captures/x.json   # pull live cooking status
.venv/bin/python scripts/probe.py --wildcard      # subscribe $aws/things/<thing>/# (diagnostics)

# Tests
.venv-test/bin/python -m pytest tests/ -q

# Compile check
.venv/bin/python -m py_compile $(find custom_components -name '*.py')
```

Typical change cadence used here: implement → `pytest` green → commit → push. Fixtures are produced
by capturing a real payload with `probe.py` and saving the redacted JSON under `tests/fixtures/`.

### Reverse engineering / live capture

- Decompiled sources: `re/jadx/sources/` (jadx). Useful classes found this session:
  `zw/f.java` (appliance controller, `i()` = send recipe), `ne0/a.java`
  (ShadowDesiredStateWithRecipeApplianceMessage), `com/groupeseb/modiot/internal/services/u.java`
  (shadow update wrapper), `bd0/d.java` (cooking topic builders), `yw/c.java` (appliance model,
  `f51617f`=thingName), `am1/b.java` + `tk1/d.java` (gsmoduser redirect), `fe0/*` (cooking bean).
- Proxyman MCP is used to capture app traffic (phone proxied, SSL proxying for `*.amazonaws.com`).
  Proxyman **redacts `refresh_token` in the URL display but the HAR export keeps the real value**.
- To confirm a command without writing to the device: subscribe to the shadow topics with `probe.py`
  and have the user trigger the action in the app, then read the `update/accepted` payload. This is
  how `send_recipe` was confirmed read‑only.

## Gotchas (things that cost time)

- **Cooking status is not in the shadow** — it's on the `cookingStatus`/`alert` topics above. A
  `$aws/things/<thing>/#` wildcard will NOT catch them (different namespace).
- **`gsmoduser://tokens` can't open in a browser.** To capture the token: Firefox keeps the URL in
  the address bar; otherwise DevTools → Network → Preserve log → the final 302's `location:` header.
  The config flow accepts the bare `refresh_token`.
- **Refresh tokens rotate**: logging in again in the app can invalidate the one in `.env` →
  `invalid_grant`. Re‑capture.
- **HA merges `target` into service data** (`core.py`: `if target: service_data.update(target)`), so
  `send_recipe` accepts `device_id` via either `target` or `data`. In Node‑RED the call must include
  `domain`+`service`; putting the whole `{target,data}` blob into the node's Data field fails schema.
- **The HA test harness blocks real sockets** and trips aiodns across loops — don't write live‑network
  unit tests; use the mocked `test_setup.py` pattern (patch `SebClient`/`CognitoClient`/`ShadowClient`).
- **HACS shows the commit SHA until a GitHub *Release* exists** (a bare tag is not enough). Release
  flow: bump `manifest.json` `version` → tag `vX.Y.Z` → publish a GitHub Release → Redownload in HACS.
- `entity_category` must be coerced to the `EntityCategory` enum in the platform (descriptors store it
  as a string).

## Status

Working: full appliance status, live cooking status (incl. recipe), and the first write command
(`groupeseb.send_recipe`). First release tagged `v0.1.0`. See `docs/commands.md` for unverified commands
(start/stop/pause) still to be confirmed by the subscribe‑and‑observe method above.
