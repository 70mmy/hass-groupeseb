# Tefal / Groupe SEB cloud API — findings

Reconstructed from static analysis of `com.groupeseb.tefal.food` 36.1.0-RC2 (jadx).
Production endpoint values and the exact auth handshake are confirmed by live capture
(Proxyman) because the app fetches most config at runtime — see **Open items**.

## High-level architecture

```
                 1. config bootstrap (REST)
app  ──────────────────────────────────────────────▶  DCP config service
                 GET /common-api/v3/configurations/{apiKey}
                   → rcuClientId, apimUrl, apimSubscriptionKey,
                     bestMatchMarket{rcuBaseUrl, rcuBrand, rcuMarket, bestLocale.rcuLang},
                     specificFields{iotMQTTEndpoint, salesforceApiVersion}

                 2. login (OAuth2 user-agent flow on Salesforce "RCU" community)
app  ──────────────────────────────────────────────▶  {rcuBaseUrl}/services/oauth2/authorize
                   response_type=token id_token refresh_token,
                   redirect_uri=gsmoduser://tokens
                   → fragment with access_token, id_token, refresh_token
                   grant_type=refresh_token to renew (password grant is REJECTED)

                 3. appliance list + IoT metadata (REST, APIM gateway)
app  ──────────────────────────────────────────────▶  apimUrl / *.api.groupe-seb.com
                   headers: Authorization: Bearer <access_token>,
                            ApiKey, Ocp-Apim-Subscription-Key,
                            X-Consumer-Channel: MOBILE_APP_ANDROID, auth_cookeat

                 4. AWS credentials (Cognito Identity protocol, SEB-hosted)
app  ──────────────────────────────────────────────▶  consumers.api.groupe-seb.com
                   Cognito GetId / GetCredentialsForIdentity,
                   login token = Salesforce id_token → temporary AWS creds

                 5. device channel (MQTT over WSS, SigV4-signed)
app  ◀─────────────────────────────────────────────▶  wss://{iotMQTTEndpoint}/mqtt
                   AWS IoT device shadows + per-appliance topics
```

## 1. Config bootstrap

Retrofit interface `fa1.a`:

```
GET /common-api/v3/configurations/{apiKey}?version={versionName}
GET /common-api/v3/configurations/{apiKey}?version=&country=&lang=
```

Response = `DcpConfiguration` (`da1.c`):

| field | meaning |
|---|---|
| `rcuClientId` | Salesforce OAuth client id |
| `apimUrl` | Azure API Management base URL for SEB REST |
| `apimSubscriptionKey` | value for `Ocp-Apim-Subscription-Key` |
| `bestMatchMarket` (`da1.a`) | `rcuBaseUrl`, `rcuBrand`, `rcuMarket`, `profilePerimeter`, `bestLocale.rcuLang`, `defaultAppliances` |
| `specificFields` (raw JSON → `qy.a`) | `iotMQTTEndpoint`, `salesforceApiVersion` |

`{apiKey}` is a per-brand/per-market key (brand host string is `tefal`; exact apiKey from capture).
A SF API version string `"54.0"` / `salesforceApiVersion` is passed on downstream calls.

## 2. Authentication (Salesforce "RCU")

- `rcuBaseUrl` is a Salesforce community, e.g. `https://<community>.force.com/core/` (UAT strings seen:
  `uat-groupe-seb.cs88.force.com/core`, `uat-groupe-seb.cs100.force.com/core`). Prod from capture.
- OAuth2 at `{rcuBaseUrl}services/oauth2/token`:
  - initial: `grant_type=password` (email + password), `client_id=rcuClientId`
  - refresh: `grant_type=refresh_token` (interceptor `ok1.d` auto-refreshes on 401 / `BAD_ACCESS_TOKEN`)
- Tokens: `access_token` (→ `Authorization: Bearer <token>`), `id_token` (→ AWS Cognito login),
  `refresh_token`. Error body enum `hk1.a` with `BAD_ACCESS_TOKEN`, `PROFILE_CREATION_FAILED`.
- Header builder `hu0.d.r()`: `Authorization: Bearer <access_token>[.REMOTE]`.

### Request headers added to SEB hosts (`ok1.b`)

```
Accept: application/json
Content-type: application/json
Authorization: Bearer <access_token>
Gseb-App-Version: <app version>
ApiKey: <api key>
Ocp-Apim-Subscription-Key: <apimSubscriptionKey>   (APIM host only)
X-Consumer-Channel: MOBILE_APP_ANDROID             (cookeat host only)
auth_cookeat: <token>                              (cookeat host only)
```

## 3. Appliances

- Model `Appliance` (`com.groupeseb.modapplianceselection…`): has `thingType`, `assetId`, `domains`,
  `firstDomainId`. Serial number = `assetId`.
- **Thing name** (AWS IoT): `thingName = thingType + "-" + assetId` (see `gz.b`).
- IoT product REST (`md1`):
  - `DELETE /iotProducts/{version}/unpairing/{thingType}/{assetId}` (unpair)
  - `POST /entity/{version}/update` (entity update)
- A per-appliance **topics list** is fetched from the platform and stored on the appliance
  (`yw.c.topics`); these carry cooking-status (see §5). Exact fetch endpoint: from capture.

## 4. AWS IoT credentials

- `md1.b` builds an `AmazonCognitoIdentityClient` whose endpoint is overridden to
  **`consumers.api.groupe-seb.com`** (default `cognito-identity.us-east-1.amazonaws.com`).
  So Cognito GetId / GetCredentialsForIdentity go through SEB's own gateway.
- `CognitoCredentialsProvider` + custom developer-authenticated identity provider
  `md1.d extends AWSAbstractCognitoIdentityProvider`; login token = Salesforce `id_token`.
- `IotPlatformConfig` (`hd1.d`): `cognitoPoolId`, `region` (`Regions.fromName(...)`),
  `endpoint = iotMQTTEndpoint` (https:// stripped), 4th string, api version `v1`.
- Result: temporary AWS creds (access key, secret, session token) → SigV4-presigned
  `wss://{iotMQTTEndpoint}/mqtt?...X-Amz-Security-Token=...` via `AWSIotMqttManager`.

## 5. Device shadow + cooking-status model

### Shadow document (`kb1.c` / `kb1.a`) — generic, all appliances

Standard AWS shadow. `get/accepted` → `{"state":{"reported":...,"desired":...},"version","timestamp"}`;
`update/documents` → `{"current":{"state":{...},"version"},"previous":{...}}`. `reported` holds (see
the confirmed capture below for the full real shape):
```
status { connected, lastConnection, lastDisconnection, synchronizing,
         updating, otaUpdated, otaRetry, firmwareUpdate{updateStatus}, unpairing[] }
firmware { version, priority, updateDate, files[]{type, version} }
attributes[] { key, value }
localization { timeZone, worldArea }   (in desired)
```
`connected` → online/offline. `firmware.files[]` → UI + Wi-Fi firmware versions.

### Cooking status (`fe0.a`) — Cook4me / cooking appliances

Delivered on **dedicated MQTT topics outside the `$aws` namespace** (not in the device shadow),
built client-side as `<thingType>/<assetId>/<suffix>` (see `bd0/d.java`). Confirmed live — see the
"Confirmed" section below. Fields:

| field | type | values |
|---|---|---|
| `currentStatus` | enum | `stopped, ready, paused, cooking, warming, depressurization, done, delayed, keep warm, alert` |
| `mode` | enum | `manual, program, recipe, ingredientCooking` |
| `remainingTime` | long (s) | time left |
| `elapsedTime` | long (s) | time elapsed |
| `progress` | int (%) | progress |
| `operationStart` | date | when the operation started |
| `eventDate` | date | status timestamp |
| `currentRecipe` | obj | `functionalId`, `title`, `variant{functionalId}` |
| `currentStep` | obj | `functionalId`, `stepIndex`, `type{key,name}` |
| `currentOperation` | obj | `program{key,name}`, `parameters[]{value,type}` |
| `error` | string | error code/message |
| `alertDescr` | string | alert description |
| `notification` | obj | `severity, code, groupId, updateId, title, titleKey, timeToLive, description` |

### Topics

```
publish  $aws/things/<thing>/shadow/get           (ask for current shadow)
sub      $aws/things/<thing>/shadow/get/accepted
sub      $aws/things/<thing>/shadow/update/documents   (full before/after)
sub      $aws/things/<thing>/shadow/update/accepted
sub      $aws/things/<thing>/shadow/update/delta
publish  $aws/things/<thing>/shadow/update          (write desired, e.g. timezone)
+ per-appliance platform topics (cooking status; refresh by publishing "{}")
```

## 6. Commands (investigation — nothing sent in milestone 1)

Controller `zw.f` implements `me0.c`:

| op | effect | payload |
|---|---|---|
| `i(recipe)` | send/transfer a recipe to the appliance | `{functionalId, variant:{functionalId}}` |
| refresh cooking status | request latest status | publish `"{}"` to cooking-status topic |
| `shadow/update` desired | write desired state (seen: localization/timezone) | `{current:{desired:{localization:{timeZone}}}}` |
| disconnect / connect | (un)subscribe appliance topics | — |

Pairing (Wi-Fi/BLE provisioning + association code) is out of scope — HA uses already-paired devices.
Full command → HA mapping proposal lives in `docs/commands.md`.

## Confirmed from live capture (Proxyman, Tefal brand, market RO)

### Config bootstrap
`GET https://sebplatform.api.groupe-seb.com/common-api/v3/configurations/d8f3706f1d5c65ac2a44c9b8ab4ad67e?version=36.1.0&country=RO&lang=en`
Headers: `ApiKey: d8f3706f1d5c65ac2a44c9b8ab4ad67e`, `Gseb-App-Version: 36.1.0`,
`User-Agent: Android/com.groupeseb.tefal.food/36.1.0-RC2/36010002`.
Response: `clientId` (Salesforce OAuth), `apimUrl=https://corapmprdapmfrctapm00.azure-api.net/`,
`apimSubscriptionKey=<redacted>`,
`specificFields.iotMQTTEndpoint=a1p8u39dc9ign8-ats.iot.eu-west-1.amazonaws.com`,
`specificFields.salesforceApiVersion=46.0`; per-market `rcuBaseUrl=https://account.groupeseb.com/`,
`rcuBrand=tefal`, `rcuMarket=RO`, `profilePerimeter=TEFAL_RO`.

### Login (Salesforce OAuth, host account.groupeseb.com) — CONFIRMED
The app uses the **user-agent (implicit) flow**, not the password grant:
```
GET /services/oauth2/authorize/expid_tefal000RO000ro000true
    ?client_id=<clientId>
    &redirect_uri=gsmoduser://tokens
    &response_type=token+id_token+refresh_token
    &nonce=NONCE&state=STATE&version=36.1.0
```
The user authenticates in the Salesforce community web UI (`/Login`, `/apex/LoginFlow`,
`RemoteAccessAuthorizationPage`, `frontdoor.jsp`). On success the browser is 302-redirected to
`gsmoduser://tokens#access_token=...&id_token=...&refresh_token=...` (tokens in the URL **fragment**).
Thereafter the app refreshes with:
`POST /services/oauth2/token?grant_type=refresh_token&client_id=<clientId>&refresh_token=<rt>`
Response: `access_token`, `id_token`, `token_type`, `signature`,
`scope="refresh_token openid full"`, `instance_url=https://groupe-seb.my.salesforce.com`,
`sfdc_community_url=https://account.groupeseb.com`, `id`, `issued_at`.

**The password (ROPC) grant is rejected** — `POST /services/oauth2/token?grant_type=password`
returns `400 unsupported_grant_type: grant type not supported`. So the HA config flow reproduces
the user-agent flow: it shows the authorize URL, the user signs in, and pastes back the resulting
`gsmoduser://tokens#...` address (or a bare refresh token). Only the refresh token is stored.
The experience-id path segment is `expid_<brand>000<MARKET>000<lang>000true`.

### Appliance list
`GET https://sebplatform.api.groupe-seb.com/common-api/profiles/me`
Headers: `Authorization: Bearer <access_token>`, `ApiKey`, `Grant-Type: RCUToken`,
`DCP-Context: <profilePerimeter, e.g. TEFAL_RO>`, `Gseb-App-Version`.
Appliances are under `household.products[]`, each:
`name`, `appliance` (model, e.g. APPLIANCE_1090), `cmmf`, `domains` (e.g. ["PRO_COO"]),
`rcuAssetId`, and `iot: { functionalId, thingType, source }`.
**Cook4me example:** `thingType=COO001`, `iot.functionalId=616d40e0-d1d3-11f0-85ea-55b5a9be7afe`
→ AWS IoT thingName `COO001-616d40e0-d1d3-11f0-85ea-55b5a9be7afe`.

### AWS credentials (Cognito basic flow, host consumers.api.groupe-seb.com)
All three are `POST https://consumers.api.groupe-seb.com/`, `Content-Type: application/x-amz-json-1.1`,
header `X-Amz-Target: AWSCognitoIdentityService.<Op>`:
1. `GetId` → body `{"IdentityPoolId":"eu-west-1:f25c4598-48da-4fda-9c1a-27fe30bd2ffe","Logins":{"account.groupeseb.com":"<id_token>"}}` → `{"IdentityId":"eu-west-1:..."}`
2. `GetOpenIdToken` → body `{"IdentityId":"...","Logins":{"account.groupeseb.com":"<id_token>"}}` → `{"IdentityId":"...","Token":"<openid>"}`
3. `GetCredentialsForIdentity` → body `{"IdentityId":"...","Logins":{"cognito-identity.amazonaws.com":"<openid>"}}` → `{"Credentials":{"AccessKeyId","SecretKey","SessionToken","Expiration"},"IdentityId":"..."}`
The returned `ASIA...` creds are real temporary AWS STS creds for region eu-west-1.

### Device channel (MQTT over WSS, SigV4) — CONFIRMED end-to-end
`wss://a1p8u39dc9ign8-ats.iot.eu-west-1.amazonaws.com:443/mqtt`, SigV4-presigned
(service `iotdevicegateway`, region `eu-west-1`) with the Cognito creds + `X-Amz-Security-Token`.
The app's MQTT connection is pinned to Amazon's root CA on a direct socket, so it bypasses
an HTTP proxy — our own client (`api/shadow.py`, paho-mqtt) connects the same way and reads the
shadow successfully. `scripts/probe.py` runs the whole chain and returned a real `get/accepted`.

### Real Cook4me shadow (`get/accepted`, captured) — CONFIRMED
The shadow is the AWS-standard `{"state":{"reported":{...}}}` shape (no SEB-specific top-level
`busy`/`connected`). Observed `reported` while the cooker was **offline**:
```jsonc
"status": {
  "connected": false,               // online/offline
  "lastConnection": 1798227979047,  // epoch ms
  "lastDisconnection": 1798230888661,
  "synchronizing": false,
  "updating": false,                // firmware updating
  "otaUpdated": false, "otaRetry": false,
  "firmwareUpdate": { "updateStatus": "SUCCEEDED" },
  "unpairing": []
},
"attributes": [ {"key":"brand","value":"2"}, {"key":"area","value":"4"} ],
"firmware": {
  "version": "", "priority": "low", "updateDate": 0,
  "files": [ {"type":"ui","version":"5.1.35"}, {"type":"wifi","version":"3.8.1"} ]
}
```
The human-facing firmware version is `files[type=ui].version` (top-level `version` was empty).

**Cooking status — dedicated non-`$aws` MQTT topics (CONFIRMED live).** The cooking status is **not**
in the device shadow (the shadow only ever held `{status, attributes, firmware}`, even mid-cook).
It rides on separate topics the app builds client-side from `<thingType>/<assetId>` (`bd0/d.java`,
cases 16–17):

```
subscribe  <thingType>/<assetId>/cookingStatus    # device -> app: the fe0.a payload
subscribe  <thingType>/<assetId>/alert            # device -> app: alerts
publish    <thingType>/<assetId>/getCookingStatus  # app -> device: body "{}" to pull current status
```

The per-appliance subscribe-topics array (`yw.c.f51618g`) starts empty and is filled with the two
topics above; the device then replies on `.../cookingStatus`. Captured live from the Cook4me
mid-program (`scripts/probe.py --cooking`):

```json
{ "currentStatus": "cooking", "elapsedTime": 158,
  "currentOperation": { "program": { "key": "PROGRAM_200143", "name": "Low Stir Fry Cooking" },
                        "parameters": [ { "value": "0", "type": "DURATION" } ] },
  "operationStart": "2026-12-25T21:45:24.000+02", "eventDate": "...", "version": 39 }
```

`mode`/`remainingTime`/`progress`/`currentRecipe`/`currentStep` are absent for this (manual)
program and present for others; the parser treats all as optional. The integration subscribes to
these topics for cooking-capable appliances, publishes `"{}"` on connect and every 30 s, and maps
the payload to the cooking sensors.

While running a **recipe** (`mode: "recipe"`), the same topic carries the recipe identity
(captured live, `scripts/probe.py --cooking`):

```json
{ "currentStatus": "warming", "mode": "recipe", "progress": 58,
  "currentRecipe": { "title": "Ciorbă de văcuță", "functionalId": "1040559",
                     "variant": { "functionalId": "318047" } },
  "currentStep": { "stepIndex": 2, "functionalId": "606472", "type": { "key": "COOKING" } },
  "currentOperation": { "program": { "key": "PROGRAM_200063", "name": "High Stir Fry Cooking" } } }
```

`currentRecipe.functionalId` is the recipe grouping id and `currentRecipe.variant.functionalId`
the variant id — exactly the `recipe_id` / `variant_id` the `groupeseb.send_recipe` action takes. They
are exposed as the `Recipe ID` / `Variant ID` diagnostic sensors so an automation can re-send a
recipe it observed. (These match the ids captured from the app's send-recipe button — see
`docs/commands.md`.)

**Steps.** `currentStep` (`fe0/g`) carries only `stepIndex` (0-based), `functionalId`, and
`type{key,name}`. The integration exposes `Current step` (`stepIndex + 1`, to match the app's
"Pasul 3/10" → 3) and `Step type` (`type.name`). The **total step count and the per-step
description are NOT in the cooking status** — the app gets them from the recipe detail
(`RecipesRecipe.steps[]`, each with `applicationDescription`), which this integration deliberately
does not fetch. Confirmed on-device: live status `stepIndex: 2` / `type.name: "Cooking"` while the
app displayed "Pasul 3/10 — Călește ceapa 1 minut.".

### Captures
HAR of the above REST flows: `re/captures/tefal-login.har`; shadow sample:
`re/captures/shadow.json` (both git-ignored; treat as secret — the HAR's token values are real).

### Captures
HAR of the above REST flows: `re/captures/tefal-login.har` (git-ignored; tokens were
redacted by Proxyman in URLs; treat as secret).
