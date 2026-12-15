import json
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings

from routing.units import METERS_PER_MILE


GEOCODING_URL = "https://api.openrouteservice.org/geocode/search"
DIRECTIONS_URL = "https://api.openrouteservice.org/v2/directions/driving-car/geojson"
REQUEST_TIMEOUT_SECONDS = 10


class RoutingProviderError(Exception):
    def __init__(self, code: str, message: str, status_code: int) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def _request_json(request: Request) -> dict[str, Any]:
    api_key = settings.OPENROUTESERVICE_API_KEY
    if not api_key:
        raise RoutingProviderError(
            "provider_not_configured",
            "Routing services are not configured.",
            503,
        )

    request.add_header("Authorization", api_key)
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
    query = urlencode({"text": location, "size": 1})
    request = Request(f"{GEOCODING_URL}?{query}", method="GET")
    payload = _request_json(request)
    features = payload.get("features")
    if not isinstance(features, list):
        raise RoutingProviderError(
            "provider_invalid_response",
            "The routing provider returned an invalid response.",
            502,
        )
    if not features:
        raise RoutingProviderError(
            "location_not_found",
            "No matching location was found.",
            404,
        )

    feature = features[0]
    try:
        coordinates = feature["geometry"]["coordinates"]
        properties = feature["properties"]
        longitude, latitude = coordinates
        display_name = properties.get("label") or properties.get("name")
        if not display_name:
            raise KeyError("display_name")
    except (KeyError, TypeError, ValueError) as exc:
        raise RoutingProviderError(
            "provider_invalid_response",
            "The routing provider returned an invalid location.",
            502,
        ) from exc
    if (
        not isinstance(latitude, (int, float))
        or not isinstance(longitude, (int, float))
        or not isinstance(display_name, str)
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
    origin: dict[str, float], destination: dict[str, float]
) -> list[dict[str, Any]]:
    body = {
        "coordinates": [
            [origin["longitude"], origin["latitude"]],
            [destination["longitude"], destination["latitude"]],
        ],
        "alternative_routes": {
            "target_count": 3,
            "share_factor": 0.6,
            "weight_factor": 1.4,
        },
    }
    request = Request(
        DIRECTIONS_URL,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    payload = _request_json(request)
    features = payload.get("features")
    if not isinstance(features, list):
        raise RoutingProviderError(
            "provider_invalid_response",
            "The routing provider returned an invalid response.",
            502,
        )
    if not features:
        raise RoutingProviderError(
            "no_routes_found",
            "The routing provider found no routes for these locations.",
            404,
        )

    routes = []
    for index, feature in enumerate(features[:3]):
        try:
            geometry = feature["geometry"]
            properties = feature["properties"]
            summary = properties["summary"]
            distance_meters = summary["distance"]
            duration_seconds = summary["duration"]
            route_id = feature.get("id") or f"route-{index + 1}"
            if (
                not isinstance(geometry, dict)
                or not isinstance(geometry.get("type"), str)
                or "coordinates" not in geometry
                or not isinstance(distance_meters, (int, float))
                or not isinstance(duration_seconds, (int, float))
                or not isinstance(summary, dict)
            ):
                raise ValueError("Invalid route feature")
        except (KeyError, TypeError, ValueError) as exc:
            raise RoutingProviderError(
                "provider_invalid_response",
                "The routing provider returned an invalid route.",
                502,
            ) from exc

        routes.append(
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
    return routes
