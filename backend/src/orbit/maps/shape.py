"""Turns Maps tool results into compact cards that keep the summary, the [n] citations and Google's attribution."""
import json
import re
from urllib.parse import urlencode, urlsplit
from . import CONFIG, LIMITS
def _snake(key: str) -> str: return "".join("_" + c.lower() if c.isupper() else c for c in key)
def g(value, key: str, default=None):
    """Read a field written camelCase (published reference) or snake_case (tool descriptions)."""
    if not isinstance(value, dict): return default
    return value[key] if key in value else value.get(_snake(key), default)
def payload(result) -> dict:
    data = getattr(result, "structuredContent", None)
    if isinstance(data, dict) and data: return data
    for part in getattr(result, "content", None) or []:
        text = getattr(part, "text", None)
        if isinstance(text, str):
            try:
                value = json.loads(text)
                if isinstance(value, dict): return value
            except ValueError: return {"summary": text}
    return {}
def round_location(lat, lng):
    """About 1.1 km. Never more precise than two decimals."""
    places = LIMITS["locationDecimals"]
    lat, lng = float(lat), float(lng)
    if not (-90 <= lat <= 90 and -180 <= lng <= 180): raise ValueError("Location is out of range.")
    return round(lat, places), round(lng, places)
def maps_url(value) -> str | None:
    """Only https links on Google Maps hosts that Google (or Orbit's own link builder) produced."""
    try: url = urlsplit(value)
    except (ValueError, TypeError, AttributeError): return None
    host = (url.hostname or "").lower()
    if url.scheme != "https" or url.username or url.password or url.port not in (None, 443) or host not in CONFIG["mapsHosts"]: return None
    if host in ("www.google.com", "google.com") and not (url.path == "/maps" or url.path.startswith("/maps/")): return None
    return value
def source(attribution) -> dict | None:
    title, url = g(attribution, "title"), g(attribution, "url")
    if not isinstance(title, str) or not title.strip(): return None
    return {"title": title.strip()[:120], "url": url if maps_url(url) else None}
def sources(*items) -> list:
    seen, out = set(), []
    for item in items:
        row = source(item)
        if row and (row["title"], row["url"]) not in seen: seen.add((row["title"], row["url"])); out.append(row)
    return out
def citation_label(summary: str, index: int) -> str:
    """The published PlaceView has no name field; fall back to the words just before its [n] citation."""
    match = re.search(r"([^.;,:\n]{2,60}?)\s*\[" + str(index) + r"\]", summary or "")
    return match.group(1).strip(" *_`\"'") if match else f"Place {index + 1}"
def _place(view, index, summary) -> dict:
    links = g(view, "googleMapsLinks", {}) or {}
    name = g(view, "name") or (g(g(view, "displayName"), "text") if isinstance(g(view, "displayName"), dict) else g(view, "displayName"))
    location = g(view, "location") or {}
    row = {"name": str(name)[:120] if name else citation_label(summary, index), "address": (g(view, "formattedAddress") or g(view, "address") or "")[:200] if isinstance(g(view, "formattedAddress") or g(view, "address") or "", str) else "",
           "rating": g(view, "rating") if isinstance(g(view, "rating"), (int, float)) else None, "openNow": g(view, "openNow") if isinstance(g(view, "openNow"), bool) else None,
           "placeUrl": maps_url(g(links, "placeUrl")), "directionsUrl": maps_url(g(links, "directionsUrl")), "reviewsUrl": maps_url(g(links, "reviewsUrl")), "citation": index,
           "attribution": source(g(view, "attribution")), "placeId": g(view, "id") if isinstance(g(view, "id"), str) else None}
    row["location"] = None  # coordinates are not needed on the card and are not passed back to the model
    return row
def clean_summary(summary: str) -> str:
    """Google's place summaries carry markdown emphasis ("**Paper & Pie** [0]"). Cards show the summary as plain text, so
    drop the emphasis. The [n] citations stay: they match each place's citation index, which the model also sees."""
    return re.sub(r"\*\*(.+?)\*\*|__(.+?)__", lambda m: m.group(1) or m.group(2), summary)
def places(data: dict) -> dict:
    raw = str(g(data, "summary") or "")[: LIMITS["summary"]]
    summary = clean_summary(raw)
    rows = [_place(view, i, raw) for i, view in enumerate((g(data, "places") or [])[: LIMITS["places"]]) if isinstance(view, dict)]
    return {"kind": "places", "summary": summary, "places": rows, "sources": sources(*[view.get("attribution") for view in (g(data, "places") or []) if isinstance(view, dict)])}
def seconds(duration) -> int | None:
    if isinstance(duration, dict): value = g(duration, "seconds")
    else: value = str(duration or "").rstrip("s") if str(duration or "").endswith("s") else None
    try: return int(float(value))
    except (TypeError, ValueError): return None
def duration_text(total: int | None) -> str:
    if total is None: return ""
    minutes = max(1, round(total / 60))
    return f"{minutes // 60} h {minutes % 60} min" if minutes >= 60 and minutes % 60 else f"{minutes // 60} h" if minutes >= 60 else f"{minutes} min"
def distance_text(meters) -> str:
    if not isinstance(meters, (int, float)): return ""
    return f"{meters:.0f} m" if meters < 1000 else f"{meters / 1000:.1f} km"
_MODES = {"DRIVE": "driving", "WALK": "walking", "BICYCLE": "bicycling", "TRANSIT": "transit"}
def directions_link(origin: str | None, destination: str, mode: str, stops=()) -> str:
    """Google's documented Maps URL format, built from the user's own words and nothing else."""
    query = {"api": "1", "destination": destination, "travelmode": _MODES.get(mode, "driving")}
    if origin: query["origin"] = origin
    if stops: query["waypoints"] = "|".join(stops)
    return "https://www.google.com/maps/dir/?" + urlencode(query)
def route_title(origin=None, destination=None) -> str:
    a, b = re.sub(r"\s+", " ", str(origin or "")).strip()[:80], re.sub(r"\s+", " ", str(destination or "")).strip()[:80]
    return f"{a} to {b}" if a and b else f"Route to {b}" if b else f"Route from {a}" if a else "Route"
def route(data: dict, mode: str, link: str, traffic: bool, depart=None, arrive=None, title: str = "Route") -> dict:
    routes = g(data, "routes") or []
    first = routes[0] if routes and isinstance(routes[0], dict) else {}
    return {"kind": "route", "title": title or "Route", "mode": mode, "distance": distance_text(g(first, "distanceMeters")), "duration": duration_text(seconds(g(first, "duration"))), "trafficAware": traffic,
            "departAt": depart, "arriveAt": arrive, "openUrl": maps_url(link), "sources": sources(g(first, "attribution")),
            "found": bool(first), "retrievalToken": g(first, "retrievalToken") if isinstance(g(first, "retrievalToken"), str) else None}
def along(data: dict) -> dict:
    summary = str(g(data, "summary") or "")[: LIMITS["summary"]]
    results = [row for row in (g(data, "results") or []) if isinstance(row, dict)][: LIMITS["places"]]
    rows = []
    for i, row in enumerate(results):
        item = _place(g(row, "place") or {}, i, summary)
        detour = g(row, "detourSummary") or {}
        item["detour"] = {"duration": duration_text(seconds(g(detour, "detourDuration"))), "distance": g(detour, "localizedDetourDistance") if isinstance(g(detour, "localizedDetourDistance"), str) else ""}
        rows.append(item)
    return {"kind": "places", "alongRoute": True, "summary": clean_summary(summary), "places": rows, "sources": sources(*[(g(r, "place") or {}).get("attribution") if isinstance(g(r, "place"), dict) else None for r in results])}
def _facts(value, prefix="", depth=0, out=None):
    out = [] if out is None else out
    if len(out) >= 14 or depth > 4: return out
    if isinstance(value, dict):
        for key, item in value.items():
            if key in ("attribution", "contentToken"): continue
            _facts(item, (prefix + " " if prefix else "") + re.sub(r"(?<!^)(?=[A-Z])", " ", str(key)).replace("_", " ").lower(), depth + 1, out)
    elif isinstance(value, list):
        for item in value[:3]: _facts(item, prefix, depth + 1, out)
    elif isinstance(value, (str, int, float, bool)) and prefix: out.append({"label": prefix[:60], "value": str(value)[:120]})
    return out
_UNITS = {"CELSIUS": "°C", "FAHRENHEIT": "°F", "KILOMETERS_PER_HOUR": "km/h", "MILES_PER_HOUR": "mph", "MILLIMETERS": "mm", "INCHES": "in"}
def _number(value) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)): return None
    return str(round(value)) if abs(value - round(value)) < 0.05 else f"{value:.1f}"
def _measure(value, amount="degrees") -> str | None:
    """{"degrees": 21.9, "unit": "CELSIUS"} -> "21.9 °C"; {"value": 11, "unit": "KILOMETERS_PER_HOUR"} -> "11 km/h"."""
    if not isinstance(value, dict): return None
    number = _number(value.get(amount))
    if number is None: return None
    unit = value.get("unit")
    return f"{number} {_UNITS.get(unit, str(unit).lower().replace('_', ' '))}" if isinstance(unit, str) else number
def _percent(value) -> str | None:
    number = _number(value)
    return f"{number}%" if number is not None else None
def _current(data: dict) -> dict | None:
    """Current conditions: under "weather" when capabilities are requested (the live shape), or at the top level."""
    for candidate in (g(data, "weather"), data):
        if isinstance(candidate, dict) and (isinstance(candidate.get("temperature"), dict) or isinstance(candidate.get("weatherCondition"), dict)): return candidate
    return None
def _condition(current: dict) -> str | None:
    text = g(g(current, "weatherCondition") or {}, "description")
    text = g(text, "text") if isinstance(text, dict) else text
    return text if isinstance(text, str) and text.strip() else None
def _wind(current: dict) -> str | None:
    wind = g(current, "wind")
    if not isinstance(wind, dict): return None
    speed = _measure(g(wind, "speed"), "value")
    if speed is None: return None
    cardinal = g(g(wind, "direction") or {}, "cardinal")
    gust = _measure(g(wind, "gust"), "value")
    return speed + (f" from the {cardinal.replace('_', ' ').lower()}" if isinstance(cardinal, str) else "") + (f", gusts {gust}" if gust else "")
def _air(data: dict) -> list:
    """One fact per air-quality index (Universal AQI and the local one), plus Google's advice for the general population."""
    hours = g(g(data, "airQuality") or {}, "hourlyResults")
    hour = hours[0] if isinstance(hours, list) and hours and isinstance(hours[0], dict) else None
    if hour is None: return []
    rows = []
    for index in (g(hour, "indexes") or [])[:2]:
        if not isinstance(index, dict) or not isinstance(index.get("displayName"), str): continue
        value = index.get("valueDisplay") if isinstance(index.get("valueDisplay"), str) else _number(index.get("value"))
        detail = " · ".join(part for part in (value, index.get("category") if isinstance(index.get("category"), str) else None) if part)
        pollutant = index.get("dominantPollutant")
        if isinstance(pollutant, str): detail += f" (mostly {pollutant.upper()})"
        if detail: rows.append({"label": index["displayName"], "value": detail})
    advice = g(g(hour, "healthRecommendations") or {}, "generalPopulation")
    if isinstance(advice, str) and advice.strip(): rows.append({"label": "Air quality advice", "value": advice.strip()})
    return rows
def weather(data: dict, kinds: list[str]) -> dict:
    """A readable weather card from the live lookup_weather shape (recorded 24 Nov 2026); unknown shapes fall back to _facts."""
    current = _current(data)
    facts = []
    # "icon" is a semantic name every client maps to its own icon set (`factIcons` in shared/config/maps.json).
    def add(label, value, icon):
        if value: facts.append({"label": label, "value": str(value)[:120], "icon": icon})
    add("Place", g(g(data, "returnedLocation") or {}, "address"), "place")
    if current:
        add("Conditions", _condition(current), "condition")
        add("Temperature", _measure(g(current, "temperature")), "temperature")
        add("Feels like", _measure(g(current, "feelsLikeTemperature")), "feels_like")
        add("Chance of rain", _percent(g(g(g(current, "precipitation") or {}, "probability") or {}, "percent")), "rain")
        add("Humidity", _percent(g(current, "relativeHumidity")), "humidity")
        add("Wind", _wind(current), "wind")
        add("UV index", _number(g(current, "uvIndex")), "uv")
        add("Cloud cover", _percent(g(current, "cloudCover")), "cloud")
        add("Chance of thunderstorms", _percent(g(current, "thunderstormProbability")), "storm")
    facts += [{"label": row["label"], "value": row["value"][:120], "icon": "advice" if row["label"] == "Air quality advice" else "air"} for row in _air(data)]
    pollen = g(data, "pollen")
    if isinstance(pollen, dict): facts += _facts({k: v for k, v in pollen.items() if k != "summary"}, "pollen")
    if len(facts) <= 1: facts = _facts({k: v for k, v in data.items() if k != "summary"})
    summary = g(data, "summary")
    if not isinstance(summary, str) or not summary.strip():
        summary = g(pollen, "summary") if isinstance(pollen, dict) else None
    if (not isinstance(summary, str) or not summary.strip()) and current:
        parts = [_condition(current), _measure(g(current, "temperature"))]
        feels = _measure(g(current, "feelsLikeTemperature"))
        summary = ", ".join(p for p in parts if p) + (f" (feels like {feels})" if feels and feels != parts[1] else "")
    attribution = g(data, "attribution") or g(g(data, "weather") or {}, "attribution") or g(g(data, "airQuality") or {}, "attribution")
    condition = g(g(current or {}, "weatherCondition") or {}, "type")
    return {"kind": "weather", "kinds": kinds, "summary": str(summary or "")[: LIMITS["summary"]], "facts": facts[:14], "sources": sources(attribution),
            "condition": condition if isinstance(condition, str) and len(condition) <= 40 else None}
