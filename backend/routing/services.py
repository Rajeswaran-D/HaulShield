import json
import math
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from django.conf import settings

from routing.units import METERS_PER_MILE


GEOCODING_URL = "https://api.tomtom.com/search/2/geocode"
ROUTING_URL = "https://api.tomtom.com/maps/orbis/routing/routes/calculate"
REQUEST_TIMEOUT_SECONDS = 10
MAX_ERROR_BODY_BYTES = 4096
POUNDS_TO_KILOGRAMS = 0.45359237


class RoutingProviderError(Exception):
    def __init__(self, code: str, message: str, status_code: int) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def _tomtom_api_key() -> str:
    api_key = settings.TOMTOM_API_KEY
    if not api_key:
        raise RoutingProviderError(
            "provider_not_configured",
            "Routing services are not configured.",
            503,
        )
    return api_key


def _is_finite_number(value: Any) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _route_geometry(legs: Any) -> dict[str, Any]:
    if not isinstance(legs, list) or not legs:
        raise ValueError("Missing route legs")

    coordinates = []
    for leg in legs:
        if not isinstance(leg, dict):
            raise ValueError("Invalid route leg")
        path = leg.get("path")
        if (
            not isinstance(path, dict)
            or path.get("type") != "LineString"
            or not isinstance(path.get("coordinates"), list)
            or len(path["coordinates"]) < 2
        ):
            raise ValueError("Invalid route path")
        for position in path["coordinates"]:
            if (
                not isinstance(position, list)
                or len(position) != 2
                or not _is_finite_number(position[0])
                or not _is_finite_number(position[1])
                or not -180 <= position[0] <= 180
                or not -90 <= position[1] <= 90
            ):
                raise ValueError("Invalid route coordinate")
            if not coordinates or position != coordinates[-1]:
                coordinates.append(position)

    if len(coordinates) < 2:
        raise ValueError("Route path must contain at least two coordinates")
    return {"type": "LineString", "coordinates": coordinates}


def _request_json(
    request: Request,
) -> dict[str, Any]:
    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        if exc.code == 429:
            raise RoutingProviderError(
                "provider_rate_limited",
                "The routing provider rate limit has been reached.",
                429,
            ) from exc
        if exc.code in (401, 403):
            raise RoutingProviderError(
                "provider_authentication_failed",
                "The routing provider rejected its configured credentials.",
                502,
            ) from exc
        if exc.code in (400, 404):
            error_code = ""
            try:
                raw_body = exc.read(MAX_ERROR_BODY_BYTES).decode("utf-8", errors="ignore")
                error_payload = json.loads(raw_body)
                if isinstance(error_payload, dict):
                    detailed = error_payload.get("detailedError")
                    if isinstance(detailed, dict):
                        error_code = str(detailed.get("code") or "")
            except Exception:
                error_code = ""
            if exc.code == 404 or error_code == "NO_ROUTE_FOUND":
                raise RoutingProviderError(
                    "no_routes_found",
                    "No drivable route was found between these locations.",
                    404,
                ) from exc
            raise RoutingProviderError(
                "provider_invalid_request",
                "The routing provider could not calculate a route for these locations.",
                400,
            ) from exc
        raise RoutingProviderError(
            "provider_request_failed",
            "The routing provider could not complete the request.",
            502,
        ) from exc
    except TimeoutError as exc:
        raise RoutingProviderError(
            "provider_timeout",
            "The routing provider request timed out.",
            504,
        ) from exc
    except URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            raise RoutingProviderError(
                "provider_timeout",
                "The routing provider request timed out.",
                504,
            ) from exc
        raise RoutingProviderError(
            "provider_unavailable",
            "The routing provider is temporarily unavailable.",
            502,
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RoutingProviderError(
            "provider_invalid_response",
            "The routing provider returned an invalid response.",
            502,
        ) from exc

    if not isinstance(payload, dict):
        raise RoutingProviderError(
            "provider_invalid_response",
            "The routing provider returned an invalid response.",
            502,
        )
    return payload


def geocode_location(location: str) -> dict[str, Any]:
    query = urlencode({"key": _tomtom_api_key(), "limit": 1})
    encoded_location = quote(location, safe="")
    request = Request(
        f"{GEOCODING_URL}/{encoded_location}.json?{query}",
        method="GET",
    )
    payload = _request_json(request)
    results = payload.get("results")
    if not isinstance(results, list):
        raise RoutingProviderError(
            "provider_invalid_response",
            "The routing provider returned an invalid response.",
            502,
        )
    if not results:
        raise RoutingProviderError(
            "location_not_found",
            "No matching location was found.",
            404,
        )

    result = results[0]
    try:
        position = result["position"]
        address = result["address"]
        latitude = position["lat"]
        longitude = position["lon"]
        display_name = address["freeformAddress"]
    except (KeyError, TypeError, ValueError) as exc:
        raise RoutingProviderError(
            "provider_invalid_response",
            "The routing provider returned an invalid location.",
            502,
        ) from exc
    if (
        not _is_finite_number(latitude)
        or not _is_finite_number(longitude)
        or not -90 <= latitude <= 90
        or not -180 <= longitude <= 180
        or not isinstance(display_name, str)
        or not display_name.strip()
    ):
        raise RoutingProviderError(
            "provider_invalid_response",
            "The routing provider returned an invalid location.",
            502,
        )

    return {
        "latitude": latitude,
        "longitude": longitude,
        "display_name": display_name,
    }


def get_alternative_routes(
    origin: dict[str, float],
    destination: dict[str, float],
    load_weight_lb: float | None = None,
) -> list[dict[str, Any]]:
    api_key = _tomtom_api_key()
    body = {
        "routePlanningLocations": {
            "origin": {
                "type": "Point",
                "coordinates": [origin["longitude"], origin["latitude"]],
            },
            "destination": {
                "type": "Point",
                "coordinates": [
                    destination["longitude"],
                    destination["latitude"],
                ],
            },
        },
        "maxPathAlternativeRoutes": 2,
    }
    if load_weight_lb is not None and load_weight_lb > 0:
        body["vehicleWeightInKilograms"] = round(load_weight_lb * POUNDS_TO_KILOGRAMS)
    request = Request(
        ROUTING_URL,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "TomTom-Api-Key": api_key,
            "TomTom-Api-Version": "3",
            "Attributes": "routes,routes.legs.path",
        },
        method="POST",
    )
    payload = _request_json(request)
    routes = payload.get("routes")
    if not isinstance(routes, list):
        raise RoutingProviderError(
            "provider_invalid_response",
            "The routing provider returned an invalid response.",
            502,
        )
    if not routes:
        raise RoutingProviderError(
            "no_routes_found",
            "The routing provider found no routes for these locations.",
            404,
        )

    normalized_routes = []
    for index, route in enumerate(routes[:3]):
        if not isinstance(route, dict):
            raise RoutingProviderError(
                "provider_invalid_response",
                "The routing provider returned an invalid route.",
                502,
            )
        try:
            provider_summary = route["summary"]
            geometry = _route_geometry(route["legs"])
            distance_meters = provider_summary["lengthInMeters"]
            duration_seconds = provider_summary["travelDurationInSeconds"]
            route_id = route.get("id") or f"route-{index + 1}"
            if (
                not isinstance(provider_summary, dict)
                or not _is_finite_number(distance_meters)
                or distance_meters <= 0
                or not _is_finite_number(duration_seconds)
                or duration_seconds <= 0
            ):
                raise ValueError("Invalid route feature")
            if not isinstance(route_id, (str, int)) or isinstance(route_id, bool):
                raise ValueError("Invalid route ID")
        except (KeyError, TypeError, ValueError) as exc:
            raise RoutingProviderError(
                "provider_invalid_response",
                "The routing provider returned an invalid route.",
                502,
            ) from exc

        summary = {
            **provider_summary,
            "distance": distance_meters,
            "duration": duration_seconds,
        }
        normalized_routes.append(
            {
                "route_id": str(route_id),
                "geometry": geometry,
                "distance_meters": distance_meters,
                "distance_miles": round(distance_meters / METERS_PER_MILE, 2),
                "duration_seconds": duration_seconds,
                "duration_minutes": round(duration_seconds / 60, 2),
                "summary": summary,
            }
        )
    return normalized_routes
