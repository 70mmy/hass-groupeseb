# Commands

The integration started read-only; the first write command, **send recipe**, is
now implemented and confirmed live (`groupeseb.send_recipe`). This documents what the
app *can* send so further controls can be added. Sources: static analysis of
`com.groupeseb.tefal.food` (controller `zw.f` implementing `me0.c`) plus the
confirmed shadow/topic model and live captures. Payloads marked **(unverified)**
still need a live capture of the app issuing the command.

## How the app sends things

All device writes go over the same MQTT/WSS channel as the status reads
(`api/shadow.py`). Two mechanisms:

1. **Shadow desired state** — publish to `$aws/things/<thing>/shadow/update`
   with `{"state":{"desired":{...}}}`. Used for both settings and commands; the
   cloud forwards the desired block to the device as a `shadow/update/delta`, and
   the device applies it when connected. **Confirmed**: this is how the app's
   "send recipe to appliance" button works (`u.java:72` builds exactly this
   wrapper). Also the localization/timezone setting.
2. **Appliance operations** — publish an operation document to the appliance's
   platform topic; the device acts and reflects the result back in the shadow /
   cooking-status payload.

A status refresh is a publish of `"{}"` (or an empty body) that makes the device
re-emit its current cooking status.

## Known commands

| Command | Mechanism | Payload (shape) | Proposed HA control |
|---|---|---|---|
| Request current shadow | publish `$aws/things/<thing>/shadow/get` | *(empty)* | internal (coordinator) |
| Refresh cooking status | publish `<thingType>/<assetId>/getCookingStatus` | `"{}"` | internal (coordinator, confirmed) |
| Set localization / timezone | `shadow/update` desired | `{"state":{"desired":{"localization":{"timeZone":"<tz>"}}}}` (confirmed in `d.java`) | internal (set from HA tz) |
| **Send recipe to appliance** | `shadow/update` desired (`zw.f.i`) | `{"state":{"desired":{"recipe":{"functionalId":"<recipeId>","variant":{"functionalId":"<variantId>"}}}}}` **(CONFIRMED live)** | `service: groupeseb.send_recipe` ✅ implemented |
| Start / stop a program | appliance op | `{"currentOperation":{"program":{"key":"<KEY>"},"parameters":[...]}}` **(unverified)** | `select` (program) + `button` start/stop |
| Pause / resume | appliance op | **(unverified)** | `button` |

### Send recipe — confirmed (implemented)

Button "Trimite la produsul meu" / "send to my appliance". Captured live on
`$aws/things/<thing>/shadow/update/accepted` (version 151):

```json
{"state":{"desired":{"recipe":{"functionalId":"1040559","variant":{"functionalId":"318047"}}}}}
```

- `functionalId` and `variant.functionalId` are **bare numeric strings** (`"1040559"`,
  `"318047"`) — the recipe grouping id and the variant id. (The `/v1/recipes/.../`
  path form seen in a decompiled test fixture is **not** the wire format.)
- IDs come from the SEB recipe catalog (`/v1/recipes/…`); a future milestone could
  add a `select` populated from the user's saved recipes.
- Exposed as the `groupeseb.send_recipe` service (`services.py` → `coordinator.async_send_recipe`
  → `ShadowClient.update_desired`). The appliance loads the recipe; pressing *start*
  stays a manual step on the device.

The cooking-status channel is fully confirmed: subscribe `<thingType>/<assetId>/cookingStatus`
and `/alert`, publish `"{}"` to `<thingType>/<assetId>/getCookingStatus` to pull the current status.

## Out of scope

- **Pairing / provisioning** (Wi-Fi + BLE onboarding, association code). HA uses
  appliances already paired in the Tefal app; the pairing itself stays in the app.
- **Unpairing** — `DELETE /iotProducts/{version}/unpairing/{thingType}/{assetId}`
  exists but is destructive and deliberately not exposed.

## To finish this spec

Capture the app (probe subscribed to the shadow topics while the user triggers the
action — no writes needed from us, as done for send-recipe) while: starting a
program, pausing, and changing a setting — then record the exact topic and JSON
for each remaining row above and flip it to verified.
