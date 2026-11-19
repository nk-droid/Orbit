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
def places(data: dict) -> dict:
    summary = str(g(data, "summary") or "")[: LIMITS["summary"]]
    rows = [_place(view, i, summary) for i, view in enumerate((g(data, "places") or [])[: LIMITS["places"]]) if isinstance(view, dict)]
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
def route(data: dict, mode: str, link: str, traffic: bool, depart=None, arrive=None) -> dict:
    routes = g(data, "routes") or []
    first = routes[0] if routes and isinstance(routes[0], dict) else {}
    return {"kind": "route", "mode": mode, "distance": distance_text(g(first, "distanceMeters")), "duration": duration_text(seconds(g(first, "duration"))), "trafficAware": traffic,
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
    return {"kind": "places", "alongRoute": True, "summary": summary, "places": rows, "sources": sources(*[(g(r, "place") or {}).get("attribution") if isinstance(g(r, "place"), dict) else None for r in results])}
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
def weather(data: dict, kinds: list[str]) -> dict:
    summary = g(data, "summary")
    return {"kind": "weather", "kinds": kinds, "summary": str(summary)[: LIMITS["summary"]] if isinstance(summary, str) else "", "facts": _facts({k: v for k, v in data.items() if k != "summary"}),
            "sources": sources(g(data, "attribution"))}
