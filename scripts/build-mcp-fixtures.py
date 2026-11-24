#!/usr/bin/env python3
"""Writes shared/fixtures/mcp-schemas/*.json and mcp-samples/*.json.

IMPORTANT: these are built by hand from Google's *published reference pages* (checked 19 Nov 2026), not recorded from a live
`tools/list`, because this machine has no Maps key, OAuth client or Workspace preview access. `recorded: false` marks that.
Run `python3 scripts/record-mcp-schemas.py` with credentials to replace them with real recordings (task 2 of the spec).
Samples are synthetic and contain no personal data.
"""
import hashlib, json
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
S = lambda **kw: {"type": "string", **kw}
latlng = {"type": "object", "properties": {"latitude": {"type": "number", "minimum": -90, "maximum": 90}, "longitude": {"type": "number", "minimum": -180, "maximum": 180}}, "required": ["latitude", "longitude"]}
waypoint = {"type": "object", "properties": {"latLng": latlng, "placeId": S(), "address": S()}, "minProperties": 1, "maxProperties": 1}
def obj(props, required=()): return {"type": "object", "properties": props, "required": list(required), "additionalProperties": False}
maps = {
 "search_places": obj({"textQuery": S(), "languageCode": S(), "regionCode": S(), "pageSize": {"type": "integer", "minimum": 1, "maximum": 10}, "includeExtendedDetails": {"type": "boolean"},
    "locationBias": obj({"circle": obj({"center": latlng, "radiusMeters": {"type": "number", "maximum": 50000}}, ["center"])})}, ["textQuery"]),
 "compute_routes": obj({"origin": waypoint, "destination": waypoint, "travelMode": {"enum": ["ROUTE_TRAVEL_MODE_UNSPECIFIED", "DRIVE", "WALK", "BICYCLE", "TRANSIT"]},
    "intermediateWaypoints": {"type": "array", "items": waypoint}, "routingPreference": {"enum": ["ROUTING_PREFERENCE_UNSPECIFIED", "ROUTING_PREFERENCE_TRAFFIC_UNAWARE", "ROUTING_PREFERENCE_TRAFFIC_AWARE_OPTIMAL"]},
    "locationBias": latlng, "includePolyline": {"type": "boolean"}, "computeAlternativeRoutes": {"type": "boolean"}, "departureTime": S(), "arrivalTime": S()}, ["origin", "destination"]),
 "search_along_route": obj({"textQuery": S(), "languageCode": S(), "regionCode": S(), "routingPreference": {"type": "string"}, "includeExtendedDetails": {"type": "boolean"}, "travelMode": {"type": "string"},
    "encodedPolyline": S(), "retrievalToken": S(), "routeEndpoints": obj({"origin": waypoint, "destination": waypoint}, ["origin", "destination"])}, ["textQuery"]),
 "lookup_weather": obj({"unitsSystem": {"type": "string"}, "location": obj({"latLng": latlng, "placeId": S(), "address": S()}), "capabilities": {"type": "array", "items": {"enum": ["WEATHER", "AIR_QUALITY", "POLLEN"]}, "minItems": 1},
    "date": obj({"year": {"type": "integer"}, "month": {"type": "integer"}, "day": {"type": "integer"}}), "hour": {"type": "integer"}, "languageCode": S()}, ["location", "capabilities"]),
 "resolve_names": obj({"names": {"type": "array", "items": S()}}),
 "resolve_maps_urls": obj({"urls": {"type": "array", "items": S()}}, ["urls"]),
}
gmail = {
 "search_threads": obj({"pageSize": {"type": "integer"}, "pageToken": S(), "query": S(), "includeTrash": {"type": "boolean"}, "view": {"type": "string"}}),
 "get_thread": obj({"threadId": S(), "messageFormat": {"enum": ["FULL_CONTENT", "MINIMAL", "METADATA_ONLY"]}}, ["threadId"]),
 "get_message": obj({"messageId": S(), "messageFormat": {"enum": ["FULL_CONTENT", "MINIMAL", "METADATA_ONLY"]}}, ["messageId"]),
 "create_draft": obj({"to": {"type": "array", "items": S()}, "cc": {"type": "array", "items": S()}, "bcc": {"type": "array", "items": S()}, "subject": S(), "body": S(), "htmlBody": S(), "replyToMessageId": S(), "attachments": {"type": "array", "items": {"type": "object"}}}),
 "list_labels": obj({}),
 "list_drafts": obj({"pageSize": {"type": "integer"}, "pageToken": S()}),
}
chat = {
 "search_conversations": obj({"spaceNameQuery": S(), "pageSize": {"type": "integer"}, "pageToken": S(), "participants": {"type": "array", "items": S()}}),
 "list_messages": obj({"conversationId": S(), "threadId": S(), "pageSize": {"type": "integer"}, "pageToken": S(), "startTime": S(), "endTime": S()}, ["conversationId"]),
 "search_messages": obj({"searchParameters": obj({"keywords": {"type": "array", "items": S()}, "conversationId": S(), "sender": S(), "isUnread": {"type": "boolean"}, "startTime": S(), "endTime": S(), "mentionsMe": {"type": "boolean"}}), "pageSize": {"type": "integer"}, "pageToken": S()}, ["searchParameters"]),
 "send_message": obj({"conversationId": S(), "threadId": S(), "messageText": S(), "cards": {"type": "array", "items": {"type": "object"}}}, ["conversationId", "messageText"]),
}
READ = {"search_places", "compute_routes", "search_along_route", "lookup_weather", "resolve_names", "resolve_maps_urls", "search_threads", "get_thread", "get_message", "list_labels", "list_drafts", "search_conversations", "list_messages", "search_messages"}
def canonical(value): return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
def write(name, endpoint, tools):
    rows = [{"name": n, "readOnly": n in READ, "inputSchema": s, "schemaHash": hashlib.sha256(canonical(s).encode()).hexdigest()} for n, s in tools.items()]
    out = ROOT / "shared/fixtures/mcp-schemas" / f"{name}.json"; out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"recorded": False, "source": "Google published reference pages, checked 19 Nov 2026; not a live tools/list recording", "endpoint": endpoint, "tools": rows}, indent=1) + "\n")
write("mapstools", "https://mapstools.googleapis.com/mcp", maps); write("gmail", "https://gmailmcp.googleapis.com/mcp/v1", gmail); write("chat", "https://chatmcp.googleapis.com/mcp/v1", chat)
# ---- synthetic samples (no personal data) ----
link = lambda i: {"placeUrl": f"https://www.google.com/maps/place/?q=place_id:PLACE{i}", "directionsUrl": f"https://www.google.com/maps/dir/?api=1&destination_place_id=PLACE{i}", "reviewsUrl": f"https://www.google.com/maps/place/?q=place_id:PLACE{i}&review=1"}
attribution = {"title": "Google Maps", "url": "https://www.google.com/maps"}
samples = {
 "search_places": {"summary": "Two quiet cafés nearby: Blue Door Coffee [0] and Paper Moon [1].", "contentToken": "token", "places": [
   {"place": "places/PLACE0", "id": "PLACE0", "name": "Blue Door Coffee", "formattedAddress": "12 Example Street", "rating": 4.6, "openNow": True, "location": {"latitude": 12.97, "longitude": 77.59}, "googleMapsLinks": link(0), "attribution": attribution},
   {"place": "places/PLACE1", "id": "PLACE1", "name": "Paper Moon", "formattedAddress": "3 Sample Road", "location": {"latitude": 12.98, "longitude": 77.6}, "googleMapsLinks": link(1), "attribution": attribution}]},
 "compute_routes": {"routes": [{"distanceMeters": 18400, "duration": "1860s", "attribution": attribution, "retrievalToken": "route-token-1"}]},
 "search_along_route": {"summary": "Fuel Stop [0] adds about 4 minutes.", "contentToken": "t", "results": [{"place": {"place": "places/PLACE2", "id": "PLACE2", "name": "Fuel Stop", "googleMapsLinks": link(2), "attribution": attribution}, "detourSummary": {"detourDuration": "240s", "localizedDetourDistance": "1.2 km"}}]},
 # lookup_weather: recorded from the live mapstools server on 24 Nov 2026 (WEATHER + AIR_QUALITY, Bengaluru), trimmed to one
 # air-quality hour and the general-population advice. Public weather data only.
 "lookup_weather": {"airQuality": {"attribution": {"title": "Google Maps Platform Air Quality API", "url": "https://developers.google.com/maps/documentation/air-quality"}, "hourlyResults": [{"dateTime": {"day": 24, "hours": 21, "month": 11, "utcOffset": "19800s", "year": 2026}, "indexes": [{"category": "Moderate air quality", "displayName": "Universal AQI", "dominantPollutant": "pm10", "value": 45, "valueDisplay": "45"}, {"category": "Satisfactory air quality", "displayName": "NAQI (IN)", "dominantPollutant": "pm10", "value": 60, "valueDisplay": "60"}], "healthRecommendations": {"generalPopulation": "If you start to feel respiratory discomfort such as coughing or breathing difficulties, consider reducing the intensity of your outdoor activities. Try to limit the time you spend near busy roads, construction sites, open fires and other sources of smoke."}}]}, "returnedLocation": {"address": "Bengaluru, Karnataka, India"}, "timeZone": "Asia/Calcutta", "weather": {"airPressure": {"meanSeaLevelMillibars": 1018.19}, "attribution": {"title": "Weather for Bengaluru, Karnataka, India - Google", "url": "https://www.google.com/search?q=Weather+for+Bengaluru%2C%20Karnataka%2C%20India"}, "cloudCover": 99, "dateTime": "2026-11-24T15:47:07.019050736Z", "feelsLikeTemperature": {"degrees": 24.4, "unit": "CELSIUS"}, "heatIndex": {"degrees": 24.4, "unit": "CELSIUS"}, "precipitation": {"probability": {"percent": 13, "type": "RAIN"}, "qpf": {"quantity": 0, "unit": "MILLIMETERS"}, "snowQpf": {"quantity": 0, "unit": "MILLIMETERS"}}, "relativeHumidity": 89, "temperature": {"degrees": 21.9, "unit": "CELSIUS"}, "thunderstormProbability": 6, "uvIndex": 0, "weatherCondition": {"description": {"languageCode": "en", "text": "Cloudy"}, "iconBaseUri": "https://maps.gstatic.com/weather/v1/cloudy", "type": "CLOUDY"}, "wind": {"direction": {"cardinal": "EAST", "degrees": 93}, "gust": {"unit": "KILOMETERS_PER_HOUR", "value": 20}, "speed": {"unit": "KILOMETERS_PER_HOUR", "value": 11}}}},
 "search_threads": {"threads": [
   {"id": "t1", "messages": [{"id": "m1", "snippet": "Can we move the review to Friday?", "subject": "Review time", "sender": "Priya Example <priya@example.test>", "toRecipients": ["me@example.test"], "date": "2026-11-19T08:30:00Z", "labelIds": ["INBOX", "UNREAD"]}]},
   {"id": "t2", "messages": [{"id": "m2", "snippet": "Agenda attached", "subject": "Agenda", "sender": "Alex Example <alex@example.test>", "toRecipients": ["me@example.test"], "ccRecipients": ["team@example.test"], "date": "2026-11-18T17:00:00Z", "labelIds": ["INBOX"]}]}], "resultCountEstimate": "2"},
 "get_thread": {"id": "t1", "messages": [{"id": "m1", "snippet": "Can we move the review to Friday?", "subject": "Review time", "sender": "Priya Example <priya@example.test>", "toRecipients": ["me@example.test"], "date": "2026-11-19T08:30:00Z", "plaintextBody": "Hi,\nCan we move the review to Friday at 3?\nThanks, Priya", "htmlBody": "<p>Hi,<br>Can we move the review to <b>Friday</b> at 3?</p><img src=\"https://tracker.example/pixel.gif\"><script>alert(1)</script>"}]},
 "create_draft": {"id": "draft-1"},
 "search_conversations": {"conversations": [{"conversationId": "spaces/AAAADesign", "displayName": "Design", "conversationType": "NAMED_SPACE", "lastActiveTimestamp": "2026-11-19T07:00:00Z"}, {"conversationId": "spaces/AAAAEng", "displayName": "Engineering", "conversationType": "NAMED_SPACE"}]},
 "list_messages": {"messages": [{"messageId": "spaces/AAAADesign/messages/1", "threadId": "spaces/AAAADesign/threads/9", "plaintextBody": "Mockups are ready for review.", "sender": {"userId": "users/1", "displayName": "Sam Example", "email": "sam@example.test"}, "createTime": "2026-11-19T07:00:00Z"}]},
 "send_message": {"message": {"messageId": "spaces/AAAADesign/messages/2", "threadId": "spaces/AAAADesign/threads/9", "plaintextBody": "Running ten minutes late.", "createTime": "2026-11-19T09:00:00Z"}},
}
d = ROOT / "shared/fixtures/mcp-samples"; d.mkdir(parents=True, exist_ok=True)
for name, value in samples.items(): (d / f"{name}.json").write_text(json.dumps(value, indent=1) + "\n")
print("wrote", len(maps) + len(gmail) + len(chat), "schemas and", len(samples), "samples")
