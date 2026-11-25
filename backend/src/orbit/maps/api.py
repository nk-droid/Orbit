"""POST /api/maps/tool: the google_maps tool's server side. Needs an Orbit sign-in and the server's API key, not a Google account."""
import time
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator
from orbit import limiter
from orbit.accounts import Account, current_account
from . import CONFIG, LIMITS, MapsError, client, limits, shape
router = APIRouter(prefix="/api/maps", tags=["Google Maps"])
Owner = Annotated[Account, Depends(current_account)]
class NearMe(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lat: float = Field(ge=-90, le=90); lng: float = Field(ge=-180, le=180)
class MapsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation: Literal["places", "route", "along_route", "weather"]
    operationId: UUID = Field(default_factory=uuid4)
    params: dict[str, Any] = Field(default_factory=dict)
    nearMe: NearMe | None = None
class Text(BaseModel):
    model_config = ConfigDict(extra="forbid")
    @field_validator("*")
    @classmethod
    def not_blank(cls, value):
        """A query, place or stop made only of spaces would be sent to Google as an empty search."""
        if isinstance(value, str) and not value.strip() or isinstance(value, list) and any(isinstance(item, str) and not item.strip() for item in value):
            raise ValueError("Enter some text, not only spaces.")
        return value
class Places(Text):
    query: str = Field(min_length=1, max_length=LIMITS["text"]); pageSize: int = Field(default=LIMITS["pageSize"], ge=1, le=LIMITS["pageSizeMax"]); details: bool = False; near: bool = False
class Route(Text):
    origin: str = Field(min_length=1, max_length=LIMITS["text"]); destination: str = Field(min_length=1, max_length=LIMITS["text"])
    stops: list[str] = Field(default_factory=list, max_length=LIMITS["stops"]); mode: Literal["DRIVE", "WALK", "BICYCLE", "TRANSIT"] = "DRIVE"
    departAt: AwareDatetime | None = None; arriveAt: AwareDatetime | None = None; traffic: bool = False
    @model_validator(mode="after")
    def timing(self):
        if self.departAt and self.arriveAt: raise ValueError("Use departAt or arriveAt, not both.")
        return self
class Along(Text):
    query: str = Field(min_length=1, max_length=LIMITS["text"]); origin: str | None = Field(default=None, max_length=LIMITS["text"]); destination: str | None = Field(default=None, max_length=LIMITS["text"])
    mode: Literal["DRIVE", "WALK", "BICYCLE", "TRANSIT"] = "DRIVE"; details: bool = False
class Weather(Text):
    place: str | None = Field(default=None, max_length=LIMITS["text"]); kinds: list[Literal["WEATHER", "AIR_QUALITY", "POLLEN"]] = Field(min_length=1, max_length=3)
_tokens: dict[str, list] = {}
def _here(text: str | None) -> bool: return (text or "").strip().lower() in ("here", "my location", "current location", "near me", "me")
def _point(near: NearMe | None, label: str):
    if near is None: raise MapsError("needs_area", f"Location isn't available. Ask the user for {label} or an area instead.", 422)
    lat, lng = shape.round_location(near.lat, near.lng)
    return {"latLng": {"latitude": lat, "longitude": lng}}
def _waypoint(text: str, near: NearMe | None): return _point(near, "a starting place") if _here(text) else {"address": text.strip()}
def _stamp(value: datetime) -> str: return value.isoformat().replace("+00:00", "Z")
def _remember(uid: str, key: str, token: str):
    rows = [row for row in _tokens.get(uid, []) if time.time() - row[0] < LIMITS["routeTokenSeconds"] and row[1] != key]
    _tokens[uid] = (rows + [(time.time(), key, token)])[-5:]
def _recall(uid: str, key: str):
    return next((row[2] for row in reversed(_tokens.get(uid, [])) if row[1] == key and time.time() - row[0] < LIMITS["routeTokenSeconds"]), None)
async def run(uid: str, body: MapsRequest) -> dict:
    client.api_key()  # not_configured before anything else (W12)
    try:
        if body.operation == "places": args, name, params = _places(body), "search_places", None
        elif body.operation == "route": params = Route.model_validate(body.params); args, name = _route(params, body), "compute_routes"
        elif body.operation == "along_route": params = Along.model_validate(body.params); args, name = _along(uid, params, body), "search_along_route"
        else: params = Weather.model_validate(body.params); args, name = _weather(params, body), "lookup_weather"
    except ValueError as error: raise MapsError("invalid_request", str(error).split("\n")[0][:200], 422) from None
    limits.charge(uid)
    async with limiter.slot("maps", uid), limits.slot():  # per account (spec: parallel-tools §4.3) and process-wide
        result = await limiter.read_with_retry("maps", lambda: client.call(name, args))
    data = shape.payload(result)
    if body.operation == "places": card = shape.places(data)
    elif body.operation == "along_route": card = shape.along(data)
    elif body.operation == "weather": card = shape.weather(data, params.kinds)
    else:
        link = shape.directions_link(None if _here(params.origin) else params.origin, params.destination, params.mode, params.stops)
        card = shape.route(data, params.mode, link, params.traffic, params.departAt and _stamp(params.departAt), params.arriveAt and _stamp(params.arriveAt), shape.route_title(params.origin, params.destination))
        if card["retrievalToken"] and params.mode == "DRIVE": _remember(uid, f"{params.origin.strip().lower()}>{params.destination.strip().lower()}", card["retrievalToken"])
    card.pop("retrievalToken", None)
    return {"status": "ok", "operation": body.operation, "card": card, "summary": card.get("summary") or (f"{card['duration']}, {card['distance']}" if card["kind"] == "route" else ""),
            "disclosure": CONFIG["disclosure"]["label"], "untrustedData": True, "sourcesOnCard": True}
def _places(body):
    p = Places.model_validate(body.params)
    args = {"textQuery": p.query.strip(), "pageSize": p.pageSize}
    if p.details: args["includeExtendedDetails"] = True
    if body.nearMe is not None:
        lat, lng = shape.round_location(body.nearMe.lat, body.nearMe.lng)
        args["locationBias"] = {"circle": {"center": {"latitude": lat, "longitude": lng}, "radiusMeters": 5000}}
    elif p.near: raise MapsError("needs_area", "Location isn't available. Ask the user for a city or area instead.", 422)
    return args
def _route(p: Route, body):
    args = {"origin": _waypoint(p.origin, body.nearMe), "destination": _waypoint(p.destination, body.nearMe), "travelMode": p.mode}
    if p.stops: args["intermediateWaypoints"] = [_waypoint(s, body.nearMe) for s in p.stops]
    if p.traffic: args["routingPreference"] = "ROUTING_PREFERENCE_TRAFFIC_AWARE_OPTIMAL"
    if p.departAt: args["departureTime"] = _stamp(p.departAt)
    if p.arriveAt: args["arrivalTime"] = _stamp(p.arriveAt)
    return args
def _along(uid, p: Along, body):
    args = {"textQuery": p.query.strip(), "travelMode": p.mode}
    if p.details: args["includeExtendedDetails"] = True
    if not (p.origin and p.destination): raise MapsError("invalid_request", "Search along a route needs an origin and a destination.", 422)
    token = _recall(uid, f"{p.origin.strip().lower()}>{p.destination.strip().lower()}") if p.mode == "DRIVE" else None
    args.update({"retrievalToken": token} if token else {"routeEndpoints": {"origin": _waypoint(p.origin, body.nearMe), "destination": _waypoint(p.destination, body.nearMe)}})
    return args
def _weather(p: Weather, body):
    location = {"address": p.place.strip()} if p.place and not _here(p.place) else _point(body.nearMe, "a city or area")
    return {"location": location, "capabilities": list(dict.fromkeys(p.kinds))}
@router.post("/tool")
async def tool(body: MapsRequest, owner: Owner, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await run(owner.uid, body)
