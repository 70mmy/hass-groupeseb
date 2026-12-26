"""Constants for the Tefal (Groupe SEB) integration.

Endpoint values marked ``# TODO(capture)`` are confirmed from a live Proxyman
capture of the official Android app (package ``com.groupeseb.tefal.food``).
See ``docs/api.md`` for how each value is derived.
"""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "groupeseb"

# --- Config bootstrap (DCP configuration service) -------------------------
# GET {CONFIG_BASE_URL}/common-api/v3/configurations/{apiKey}?version=&country=&lang=
# Returns clientId (Salesforce), apimUrl, apimSubscriptionKey, markets[...],
# specificFields{iotMQTTEndpoint, salesforceApiVersion}.
# Confirmed from capture (Tefal brand).
CONFIG_BASE_URL: Final = "https://sebplatform.api.groupe-seb.com"
CONFIG_API_KEY: Final = "d8f3706f1d5c65ac2a44c9b8ab4ad67e"

# App identity sent to the backend.
APP_BRAND: Final = "tefal"
APP_PACKAGE: Final = "com.groupeseb.tefal.food"
CONSUMER_CHANNEL: Final = "MOBILE_APP_ANDROID"
# Gseb-App-Version header value (app versionName); kept configurable.
APP_VERSION: Final = "36.1.0"
APP_VERSION_CODE: Final = "36010002"
# User-Agent: Android/com.groupeseb.tefal.food/36.1.0-RC2/36010002
USER_AGENT: Final = f"Android/{APP_PACKAGE}/{APP_VERSION}-RC2/{APP_VERSION_CODE}"

# --- IoT REST (APIM gateway) ---------------------------------------------
IOT_REST_HOST: Final = "iot.api.groupe-seb.com"

# --- AWS Cognito (SEB-hosted) --------------------------------------------
# The app overrides the Cognito Identity endpoint to SEB's own gateway and
# runs the *basic* auth flow: GetId -> GetOpenIdToken -> GetCredentialsForIdentity.
# All three are POST https://{COGNITO_ENDPOINT}/ with amz-json-1.1 and
# X-Amz-Target: AWSCognitoIdentityService.<Op>.  Confirmed from capture.
COGNITO_ENDPOINT: Final = "consumers.api.groupe-seb.com"
COGNITO_URL: Final = f"https://{COGNITO_ENDPOINT}/"
AWS_REGION: Final = "eu-west-1"
IDENTITY_POOL_ID: Final = "eu-west-1:f25c4598-48da-4fda-9c1a-27fe30bd2ffe"
# Developer login provider key used in the Cognito "Logins" map.
LOGIN_PROVIDER: Final = "account.groupeseb.com"

# --- AWS IoT (device shadow over MQTT/WSS) -------------------------------
# iotMQTTEndpoint from the config bootstrap's specificFields.
IOT_MQTT_ENDPOINT: Final = "a1p8u39dc9ign8-ats.iot.eu-west-1.amazonaws.com"

# --- Salesforce OAuth ----------------------------------------------------
# Token endpoint host + client id come from the config bootstrap.
# The app uses the user-agent (implicit) flow: authorize ->
#   gsmoduser://tokens#access_token=...&id_token=...&refresh_token=...
# then refreshes:  POST {rcu_base_url}services/oauth2/token
#   ?grant_type=refresh_token&client_id=<id>&refresh_token=<token>
OAUTH_TOKEN_PATH: Final = "services/oauth2/token"
OAUTH_REDIRECT_URI: Final = "gsmoduser://tokens"
OAUTH_RESPONSE_TYPE: Final = "token id_token refresh_token"
# Captured Tefal OAuth client id (fallback; normally taken from config bootstrap).
OAUTH_CLIENT_ID: Final = (
    "3MVG99qusVZJwhskrTckKb5cJcQBICjCqprYWYUDDJ5z3iN4_UZ3iyXVAYY3VGpQvtkQDs506K2QdLzMSw5Th"
)

# --- HTTP headers --------------------------------------------------------
HEADER_API_KEY: Final = "ApiKey"
HEADER_APIM_SUBSCRIPTION: Final = "Ocp-Apim-Subscription-Key"
HEADER_CONSUMER_CHANNEL: Final = "X-Consumer-Channel"
HEADER_APP_VERSION: Final = "Gseb-App-Version"
HEADER_AUTH_COOKEAT: Final = "auth_cookeat"

# --- Config entry keys ---------------------------------------------------
CONF_EMAIL: Final = "email"
CONF_PASSWORD: Final = "password"
CONF_COUNTRY: Final = "country"
CONF_LANGUAGE: Final = "language"

CONF_ACCESS_TOKEN: Final = "access_token"
CONF_REFRESH_TOKEN: Final = "refresh_token"
CONF_ID_TOKEN: Final = "id_token"

# --- Timings -------------------------------------------------------------
# REST poll only refreshes the appliance list; device state is push (MQTT).
APPLIANCE_LIST_INTERVAL_SECONDS: Final = 3600
# Renew AWS credentials this long before they expire.
CREDENTIALS_RENEW_MARGIN_SECONDS: Final = 300
# How often to re-request cooking status (device also pushes on change).
COOKING_REFRESH_INTERVAL_SECONDS: Final = 30

# --- Cooking-status MQTT topics (non-$aws, per appliance) ----------------
# Built client-side as <thingType>/<assetId>/<suffix> (see bd0/d.java).
COOKING_STATUS_SUFFIX: Final = "cookingStatus"
COOKING_ALERT_SUFFIX: Final = "alert"
COOKING_REFRESH_SUFFIX: Final = "getCookingStatus"
