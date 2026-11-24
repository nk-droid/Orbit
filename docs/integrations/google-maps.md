# Google Maps in Orbit

[Documentation index](../README.md)

Orbit answers place, route and weather questions through Google's **Maps Experience agent tools**, the Grounding Lite MCP server at `https://mapstools.googleapis.com/mcp`. The model calls `google_maps`; the Orbit backend holds the API key and makes the MCP call. The key never reaches web, Android or macOS.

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

Set `ORBIT_MAPS_API_KEY` in `backend/.env` (an API key for a project with **Maps Experience agent tools** (`mapstools.googleapis.com`, formerly Maps Grounding Lite) enabled and billing on, restricted to that API). Without it, `/api/maps/tool` answers `not_configured` (HTTP 503) and the assistant says Maps is not set up. Override the endpoint with `ORBIT_MAPS_ENDPOINT` if Google changes it.

Limits, from `shared/config/maps.json`: 60 requests per hour and 300 per day per account, 4 at once, at most 10 places, 5 stops, and 300 characters per text field.

## Location

"Near me" needs a position. Each client asks the OS for an **approximate** location the first time you use it (Android `ACCESS_COARSE_LOCATION`, macOS reduced-accuracy Core Location, browser geolocation), rounds it to two decimals (about 1 km), keeps it in memory for five minutes, and never stores it. If you refuse, Orbit asks for a city or area instead. The setup guide has an optional **location** step after screen awareness. It never blocks finishing setup and the assistant's setup tool cannot grant it.

## Cards

Places, route and weather cards look the same on web, Android, macOS and iOS, and never grow wider than their slot:

- **Places:** the summary, then one row per place with its number, name and details, and round icon buttons for Google Maps, Directions and Reviews.
- **Route:** a travel-mode icon, the duration, distance and mode, and one directions icon button.
- **Weather:** a condition icon with the summary, then one row per fact with its own icon. The backend names each fact's icon (`facts[].icon`, listed in `shared/config/maps.json` `factIcons`) and the condition type (`condition`, grouped by `conditionGroups`), and each client draws its own icon set.
- **Footer** on every Maps card: "From Google Maps", an info button for **About Google content**, and the sources as small wrapping text links, with " - Google Maps" dropped from their titles (`sourceTitleSuffixes`).

## Attribution and the Conversation panel

Every Maps card shows **From Google Maps** and its sources right after the text they support. The assistant says the same once per voice session. **About Google content** in Settings explains this. The **Conversation** panel shows this session's spoken transcript verbatim with the cards where they appeared. It is memory only and is cleared when the conversation ends or you sign out.

## Links

Only `https` links on `www.google.com/maps`, `google.com/maps`, `maps.google.com` and `maps.app.goo.gl` open from a card. The assistant can't open a link that did not come from a Maps result.

## Verification

Checked live on 24 Nov 2026 from the iOS Simulator against `mapstools.googleapis.com` with a real key: weather with air quality (Bengaluru, Mysuru), a coffee-shop search and a drive time (airport to MG Road, 54 min, 34.7 km). Pollen isn't available in India; Google's message is shown instead.

- Weather cards show readable facts (Conditions, Temperature, Feels like, Chance of rain, Humidity, Wind, UV index, AQI and Google's advice) built from the live response shape. Unknown shapes fall back to generic labels.
- Place summaries drop Google's `**bold**` markers; the `[n]` citations stay and match each place's citation index.
- `shared/fixtures/mcp-samples/lookup_weather.json` is a trimmed live recording. The other samples and the schemas in `mcp-schemas/` still come from Google's published reference (`scripts/build-mcp-fixtures.py`, `"recorded": false`), so the backend logs a schema-difference warning instead of refusing.
