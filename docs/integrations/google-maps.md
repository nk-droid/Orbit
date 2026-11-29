# Google Maps in Orbit

1. [Documentation index](../README.md)

Orbit answers place, route and weather questions through Google's **Maps Experience agent tools**, the Grounding Lite MCP server at `https://mapstools.googleapis.com/mcp`. The model calls `google_maps`; the Orbit backend holds the API key and makes the MCP call. The key never reaches any client.

## What it does

| Operation | Maps tool | Card |
| --- | --- | --- |
| `places` | `search_places` | Places with a Google-written summary, citations, open now, rating, and Maps / Directions / Reviews links |
| `route` | `compute_routes` | Duration and distance by drive, walk, bicycle or transit, optionally with live traffic, plus an **Open in Google Maps** link |
| `along_route` | `search_along_route` | Places with the extra time each adds to the trip |
| `weather` | `lookup_weather` | Weather, air quality and pollen facts |
| `open` | none | Reminds the model that the user taps the link on the card |

Routes return distance and time only. Orbit does not read turn-by-turn steps aloud. The Open in Google Maps link is built by the backend from the origin, destination, stops and mode with Google's documented directions URL scheme, not by the model.

## Setup

### 1. Enable the Maps service

Use a Google Cloud project you administer with billing enabled. In its API Library, enable **Maps Experience agent tools** (`mapstools.googleapis.com`). This is the API used by the MCP endpoint in `shared/config/maps.json`; enabling only Maps JavaScript, Places or a client-side map widget does not configure this endpoint. Follow [Google's Maps Experience agent tools setup](https://developers.google.com/maps/ai/maps-experience-agent-tools).

The Maps project may be separate from the Firebase or Workspace OAuth project. Maps requests use a server API key, not a connected Google OAuth account.

### 2. Create and store a server API key

Create an API key in Google Cloud Credentials and restrict its API access to the required Maps service. Since FastAPI sends the request, do not configure it as a browser HTTP-referrer key or Android/iOS app-restricted key. If applying an IP restriction, use the backend's actual public egress IP and keep it current; the phone's address is not the requester seen by Google.

Set the key in the existing `backend/.env`:

```dotenv
ORBIT_MAPS_API_KEY=YOUR_MAPS_SERVER_API_KEY
```

Restart FastAPI. Leave `ORBIT_MAPS_ENDPOINT` unset for the configured official endpoint; it exists as an operator override, not a user-supplied tool argument. The key stays on the backend and never belongs in the web Firebase config, native app or a prompt.

### 3. Verify a named-place request

Sign in to Orbit and ask `What is the weather in Bengaluru?`, then try `Find coffee shops in Bengaluru` or a route between named addresses. A named location avoids permission questions during the first check. Expect an attributed Maps result card with facts, source links or a clear unavailable/empty result. A weather success does not automatically verify every route/place tool.

For a second check, ask for a nearby place and grant approximate location if desired. Denial should lead to asking for a city/area instead. Open a returned Google Maps link to inspect it; the assistant cannot invent a result link.

### Troubleshooting

| State | Check |
| --- | --- |
| `not_configured` | `ORBIT_MAPS_API_KEY` set in the backend environment and server restarted |
| `maps_access` / 401 / 403 | Billing, the `mapstools.googleapis.com` API and key API/application restrictions |
| `rate_limited` | Provider quota and Orbit per-account limits; wait before another read |
| Location denied | Supply a city/address; location is optional for named-place questions |
| Requested weather fact absent | Regional/provider data coverage; display Google's returned explanation |
| Unsupported/schema mismatch | Inspect the actual error and pinned tool contract; repeated requests do not repair a changed schema |

Limits from `shared/config/maps.json`: 60 requests/hour and 300/day per account, four concurrent calls, at most ten places, five stops and 300 characters per text field. Configure provider quotas/billing alerts in the Cloud project according to your intended usage.

## Location

"Near me" needs a position. Each client asks the OS for an **approximate** location the first time you use it (Android `ACCESS_COARSE_LOCATION`, macOS reduced-accuracy Core Location, browser geolocation), rounds it to two decimals (about 1 km), keeps it in memory for five minutes, and never stores it. If you refuse, Orbit asks for a city or area instead. The setup guide has an optional **location** step after screen awareness. It never blocks finishing setup and the assistant's setup tool cannot grant it.

## Cards

Places, route and weather cards look the same on web, Android, macOS and iOS, and never grow wider than their slot:

- **Places:** the summary, then one row per place with its number, name and details, and round icon buttons for Google Maps, Directions and Reviews.
- **Route:** a travel-mode icon, the duration, distance and mode, and one directions icon button.
- **Weather:** a condition icon with the summary, then one row per fact with its own icon. The backend names each fact's icon (`facts[].icon`, listed in `shared/config/maps.json` `factIcons`) and the condition type (`condition`, grouped by `conditionGroups`), and each client draws its own icon set.
- **Footer** on every Maps card: "From Google Maps", an info button for **About Google content**, and the sources as small wrapping text links, with " - Google Maps" dropped from their titles (`sourceTitleSuffixes`).

## Attribution and the Conversation panel

Every Maps card shows **From Google Maps** and its sources right after the text they support. The assistant says the same once per voice session. The card's info button opens **About Google content**, and **Google content** in Settings explains it too. The **Conversation** panel shows this session's spoken transcript verbatim with the cards where they appeared. The panel is cleared when the conversation ends or you sign out. If Memory is on, the conversation is also kept, encrypted, for up to 24 hours after its last turn ([memory](../features/memory.md)).

## Links

Only `https` links on `www.google.com/maps`, `google.com/maps`, `maps.google.com` and `maps.app.goo.gl` open from a card. The assistant can't open a link that did not come from a Maps result.

## Verification

Checked live on 24 Nov 2026 from the iOS Simulator against `mapstools.googleapis.com` with a real key: weather with air quality (Bengaluru, Mysuru), a coffee-shop search and a drive time (airport to MG Road, 54 min, 34.7 km). Pollen isn't available in India; Google's message is shown instead.

- Weather cards show readable facts (Conditions, Temperature, Feels like, Chance of rain, Humidity, Wind, UV index, AQI and Google's advice) built from the live response shape. Unknown shapes fall back to generic labels.
- Place summaries drop Google's `**bold**` markers; the `[n]` citations stay and match each place's citation index.
- `shared/fixtures/mcp-samples/lookup_weather.json` is a trimmed live recording. The other samples and the schemas in `mcp-schemas/` still come from Google's published reference (`scripts/build-mcp-fixtures.py`, `"recorded": false`), so the backend logs a schema-difference warning instead of refusing.
