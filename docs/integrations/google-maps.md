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

Set `ORBIT_MAPS_API_KEY` in `backend/.env` (an API key for a project with the Maps Grounding Lite API enabled, restricted to that API). Without it, `/api/maps/tool` answers `not_configured` (HTTP 503) and the assistant says Maps is not set up. Override the endpoint with `ORBIT_MAPS_ENDPOINT` if Google changes it.

Limits, from `shared/config/maps.json`: 60 requests per hour and 300 per day per account, 4 at once, at most 10 places, 5 stops, and 300 characters per text field.

## Location

"Near me" needs a position. Each client asks the OS for an **approximate** location the first time you use it (Android `ACCESS_COARSE_LOCATION`, macOS reduced-accuracy Core Location, browser geolocation), rounds it to two decimals (about 1 km), keeps it in memory for five minutes, and never stores it. If you refuse, Orbit asks for a city or area instead. The setup guide has an optional **location** step after screen awareness. It never blocks finishing setup and the assistant's setup tool cannot grant it.

## Attribution and the Conversation panel

Every Maps card shows **From Google Maps** and its sources right after the text they support. The assistant says the same once per voice session. **About Google content** (account menu on web and Android, the Google menu on macOS) explains this. The **Conversation** panel shows this session's spoken transcript verbatim with the cards where they appeared. It is memory only and is cleared when the conversation ends or you sign out.

## Links

Only `https` links on `www.google.com/maps`, `google.com/maps`, `maps.google.com` and `maps.app.goo.gl` open from a card. The assistant can't open a link that did not come from a Maps result.

## What is not verified

No live Maps key was available when this was built. The tool schemas and sample responses in `shared/fixtures/mcp-schemas/` and `mcp-samples/` were written from Google's published reference by `scripts/build-mcp-fixtures.py` and are marked `"recorded": false`.

- Field names are assumed camelCase, and the backend renames them to snake_case if the live schema declares that.
- The published place view has no name field, so names are read from the summary's `[n]` citations.
- Hash checks against the fixtures only warn until a live recording flips `recorded` to `true`.

Run the first live answer, then re-record the fixtures and re-run `backend/tests/test_maps.py` and `test_google_contract.py`.
