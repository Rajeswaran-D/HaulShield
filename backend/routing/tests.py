import io
import json
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError

from django.test import override_settings
from rest_framework.test import APITestCase

from routing.services import METERS_PER_MILE


def provider_response(payload):
    response = MagicMock()
    response.__enter__.return_value = response
    response.read.return_value = json.dumps(payload).encode("utf-8")
    return response


def route_feature(route_id, distance, duration):
    return {
        "type": "Feature",
        "id": route_id,
        "geometry": {
            "type": "LineString",
            "coordinates": [[-0.1, 51.5], [-0.12, 51.52]],
        },
        "properties": {
            "summary": {"distance": distance, "duration": duration},
        },
    }


@override_settings(OPENROUTESERVICE_API_KEY="test-api-key")
class RoutingApiTests(APITestCase):
    def test_geocode_success(self):
        payload = {
            "features": [
                {
                    "geometry": {"coordinates": [-0.1276, 51.5072]},
                    "properties": {"label": "London, United Kingdom"},
                }
            ]
        }
        with patch(
            "routing.services.urlopen", return_value=provider_response(payload)
        ):
            response = self.client.post(
                "/api/routes/geocode/",
                {"location": "London"},
                format="json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "data": {
                    "latitude": 51.5072,
                    "longitude": -0.1276,
                    "display_name": "London, United Kingdom",
                }
            },
        )

    def test_invalid_location_returns_not_found(self):
        with patch(
            "routing.services.urlopen",
            return_value=provider_response({"features": []}),
        ):
            response = self.client.post(
                "/api/routes/geocode/",
                {"location": "No such place"},
                format="json",
            )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["code"], "location_not_found")

    def test_empty_location_is_rejected(self):
        response = self.client.post(
            "/api/routes/geocode/",
            {"location": "   "},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "validation_error")

    def test_three_routes_are_returned(self):
        payload = {
            "features": [
                route_feature(f"route-{index}", 1609.344 * index, 60 * index)
                for index in range(1, 4)
            ]
        }
        with patch(
            "routing.services.urlopen", return_value=provider_response(payload)
        ):
            response = self.client.post(
                "/api/routes/alternatives/",
                {
                    "origin": {"latitude": 51.5, "longitude": -0.1},
                    "destination": {"latitude": 51.52, "longitude": -0.12},
                },
                format="json",
            )

        self.assertEqual(response.status_code, 200)
        routes = response.json()["data"]["routes"]
        self.assertEqual(len(routes), 3)
        self.assertEqual(routes[0]["route_id"], "route-1")
        self.assertEqual(routes[0]["geometry"]["type"], "LineString")

    def test_fewer_than_three_provider_routes_are_not_fabricated(self):
        payload = {"features": [route_feature("only-route", 1000, 90)]}
        with patch(
            "routing.services.urlopen", return_value=provider_response(payload)
        ):
            response = self.client.post(
                "/api/routes/alternatives/",
                {
                    "origin": {"latitude": 51.5, "longitude": -0.1},
                    "destination": {"latitude": 51.52, "longitude": -0.12},
                },
                format="json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["data"]["routes"]), 1)

    def test_no_routes_returns_not_found(self):
        with patch(
            "routing.services.urlopen",
            return_value=provider_response({"features": []}),
        ):
            response = self.client.post(
                "/api/routes/alternatives/",
                {
                    "origin": {"latitude": 51.5, "longitude": -0.1},
                    "destination": {"latitude": 51.52, "longitude": -0.12},
                },
                format="json",
            )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["code"], "no_routes_found")

    def test_invalid_coordinates_are_rejected(self):
        response = self.client.post(
            "/api/routes/alternatives/",
            {
                "origin": {"latitude": 91, "longitude": -0.1},
                "destination": {"latitude": 51.52, "longitude": -0.12},
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "validation_error")

    def test_provider_authentication_error_is_sanitized(self):
        provider_error = HTTPError(
            "https://provider.invalid",
            401,
            "Unauthorized",
            None,
            io.BytesIO(b"secret provider response"),
        )
        with patch("routing.services.urlopen", side_effect=provider_error):
            response = self.client.post(
                "/api/routes/geocode/",
                {"location": "London"},
                format="json",
            )

        self.assertEqual(response.status_code, 502)
        self.assertEqual(
            response.json()["error"]["code"],
            "provider_authentication_failed",
        )
        self.assertNotIn("secret", response.content.decode("utf-8"))
        self.assertNotIn("test-api-key", response.content.decode("utf-8"))

    def test_provider_network_failure_is_sanitized(self):
        with patch(
            "routing.services.urlopen",
            side_effect=URLError("internal connection detail"),
        ):
            response = self.client.post(
                "/api/routes/geocode/",
                {"location": "London"},
                format="json",
            )

        self.assertEqual(response.status_code, 502)
        self.assertEqual(
            response.json()["error"]["code"],
            "provider_unavailable",
        )
        self.assertNotIn("internal connection detail", response.content.decode())

    def test_provider_timeout_returns_gateway_timeout(self):
        with patch(
            "routing.services.urlopen",
            side_effect=TimeoutError("internal timeout detail"),
        ):
            response = self.client.post(
                "/api/routes/geocode/",
                {"location": "London"},
                format="json",
            )

        self.assertEqual(response.status_code, 504)
        self.assertEqual(response.json()["error"]["code"], "provider_timeout")

    def test_provider_rate_limit_is_reported(self):
        provider_error = HTTPError(
            "https://provider.invalid",
            429,
            "Too Many Requests",
            None,
            io.BytesIO(b"provider details"),
        )
        with patch("routing.services.urlopen", side_effect=provider_error):
            response = self.client.post(
                "/api/routes/geocode/",
                {"location": "London"},
                format="json",
            )

        self.assertEqual(response.status_code, 429)
        self.assertEqual(
            response.json()["error"]["code"],
            "provider_rate_limited",
        )

    @override_settings(OPENROUTESERVICE_API_KEY="")
    def test_missing_api_key_returns_configuration_error(self):
        with patch("routing.services.urlopen") as mock_urlopen:
            response = self.client.post(
                "/api/routes/geocode/",
                {"location": "London"},
                format="json",
            )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json()["error"]["code"],
            "provider_not_configured",
        )
        mock_urlopen.assert_not_called()

    def test_distance_and_duration_conversions(self):
        payload = {"features": [route_feature("conversion", METERS_PER_MILE, 90)]}
        with patch(
            "routing.services.urlopen", return_value=provider_response(payload)
        ):
            response = self.client.post(
                "/api/routes/alternatives/",
                {
                    "origin": {"latitude": 51.5, "longitude": -0.1},
                    "destination": {"latitude": 51.52, "longitude": -0.12},
                },
                format="json",
            )

        route = response.json()["data"]["routes"][0]
        self.assertEqual(route["distance_miles"], 1)
        self.assertEqual(route["duration_minutes"], 1.5)
