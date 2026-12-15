import io
import json
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from unittest.mock import MagicMock, patch

from django.test import override_settings
from rest_framework.test import APITestCase

from geographiclib.geodesic import Geodesic

from routing.services import METERS_PER_MILE, ROUTING_URL


def route_geometry(distance_miles):
    endpoint = Geodesic.WGS84.Direct(
        0,
        0,
        90,
        distance_miles * METERS_PER_MILE,
    )
    return {
        "type": "LineString",
        "coordinates": [[0, 0], [endpoint["lon2"], endpoint["lat2"]]],
    }


def provider_response(payload):
    response = MagicMock()
    response.__enter__.return_value = response
    response.read.return_value = json.dumps(payload).encode("utf-8")
    return response


def route_feature(route_id, distance, duration):
    return {
        "id": route_id,
        "legs": [
            {
                "path": {
                    "type": "LineString",
                    "coordinates": [[-0.1, 51.5], [-0.12, 51.52]],
                }
            }
        ],
        "summary": {
            "lengthInMeters": distance,
            "travelDurationInSeconds": duration,
        },
    }


@override_settings(TOMTOM_API_KEY="test-api-key")
class RoutingApiTests(APITestCase):
    def test_geocode_success(self):
        payload = {
            "results": [
                {
                    "position": {"lat": 51.5072, "lon": -0.1276},
                    "address": {"freeformAddress": "London, United Kingdom"},
                }
            ]
        }
        with patch(
            "routing.services.urlopen", return_value=provider_response(payload)
        ) as mock_urlopen:
            response = self.client.post(
                "/api/routes/geocode/",
                {"location": "London"},
                format="json",
            )

        provider_request = mock_urlopen.call_args.args[0]
        parsed_url = urlsplit(provider_request.full_url)
        self.assertEqual(
            parsed_url.path,
            "/search/2/geocode/London.json",
        )
        self.assertEqual(parse_qs(parsed_url.query)["key"], ["test-api-key"])
        self.assertEqual(parse_qs(parsed_url.query)["limit"], ["1"])
        self.assertIsNone(provider_request.get_header("Authorization"))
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

    def test_geocode_missing_or_malformed_provider_fields_are_rejected(self):
        for payload in (
            {},
            {
                "results": [
                    {
                        "position": {"lat": 91, "lon": -0.1},
                        "address": {"freeformAddress": "Bad"},
                    }
                ]
            },
            {"results": [{"position": {"lat": 51.5, "lon": -0.1}, "address": {}}]},
        ):
            with self.subTest(payload=payload):
                with patch(
                    "routing.services.urlopen",
                    return_value=provider_response(payload),
                ):
                    response = self.client.post(
                        "/api/routes/geocode/",
                        {"location": "London"},
                        format="json",
                    )

                self.assertEqual(response.status_code, 502)
                self.assertEqual(
                    response.json()["error"]["code"],
                    "provider_invalid_response",
                )

    def test_invalid_location_returns_not_found(self):
        with patch(
            "routing.services.urlopen",
            return_value=provider_response({"results": []}),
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
            "routes": [
                route_feature(f"route-{index}", 1609.344 * index, 60 * index)
                for index in range(1, 4)
            ]
        }
        with patch(
            "routing.services.urlopen", return_value=provider_response(payload)
        ) as mock_urlopen:
            response = self.client.post(
                "/api/routes/alternatives/",
                {
                    "origin": {"latitude": 51.5, "longitude": -0.1},
                    "destination": {"latitude": 51.52, "longitude": -0.12},
                },
                format="json",
            )

        provider_request = mock_urlopen.call_args.args[0]
        self.assertEqual(
            provider_request.full_url,
            ROUTING_URL,
        )
        headers = {
            name.lower(): value for name, value in provider_request.header_items()
        }
        self.assertEqual(headers["tomtom-api-key"], "test-api-key")
        self.assertEqual(headers["tomtom-api-version"], "3")
        self.assertEqual(headers["attributes"], "routes,routes.legs.path")
        self.assertNotIn("authorization", headers)
        request_body = json.loads(provider_request.data.decode("utf-8"))
        self.assertEqual(
            request_body["routePlanningLocations"]["origin"]["coordinates"],
            [-0.1, 51.5],
        )
        self.assertEqual(
            request_body["routePlanningLocations"]["destination"]["coordinates"],
            [-0.12, 51.52],
        )
        self.assertEqual(request_body["maxPathAlternativeRoutes"], 2)
        self.assertEqual(response.status_code, 200)
        routes = response.json()["data"]["routes"]
        self.assertEqual(len(routes), 3)
        self.assertEqual(routes[0]["route_id"], "route-1")
        self.assertEqual(routes[0]["geometry"]["type"], "LineString")
        self.assertEqual(
            routes[0]["geometry"]["coordinates"],
            [[-0.1, 51.5], [-0.12, 51.52]],
        )
        self.assertEqual(
            routes[0]["summary"]["distance"],
            routes[0]["distance_meters"],
        )
        self.assertEqual(
            routes[0]["summary"]["duration"],
            routes[0]["duration_seconds"],
        )

    def test_two_provider_routes_are_returned_without_fabrication(self):
        payload = {
            "routes": [
                route_feature(f"route-{index}", 1000 * index, 60 * index)
                for index in range(1, 3)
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
        self.assertEqual(len(response.json()["data"]["routes"]), 2)

    def test_malformed_route_geometry_or_summary_is_rejected(self):
        valid_route = route_feature("malformed", 1000, 90)
        malformed_routes = (
            {
                **valid_route,
                "legs": [
                    {
                        "path": {
                            "type": "Point",
                            "coordinates": [-0.1, 51.5],
                        }
                    }
                ],
            },
            {
                **valid_route,
                "legs": [
                    {
                        "path": {
                            "type": "LineString",
                            "coordinates": [[181, 51.5], [-0.12, 51.52]],
                        }
                    }
                ],
            },
            {
                **valid_route,
                "summary": {"lengthInMeters": 1000},
            },
            {"summary": valid_route["summary"]},
        )
        for malformed_route in malformed_routes:
            with self.subTest(route=malformed_route):
                with patch(
                    "routing.services.urlopen",
                    return_value=provider_response(
                        {"routes": [malformed_route]}
                    ),
                ):
                    response = self.client.post(
                        "/api/routes/alternatives/",
                        {
                            "origin": {"latitude": 51.5, "longitude": -0.1},
                            "destination": {
                                "latitude": 51.52,
                                "longitude": -0.12,
                            },
                        },
                        format="json",
                    )

                self.assertEqual(response.status_code, 502)
                self.assertEqual(
                    response.json()["error"]["code"],
                    "provider_invalid_response",
                )

    def test_fewer_than_three_provider_routes_are_not_fabricated(self):
        payload = {"routes": [route_feature("only-route", 1000, 90)]}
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
            return_value=provider_response({"routes": []}),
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

    @override_settings(TOMTOM_API_KEY="")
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
        payload = {"routes": [route_feature("conversion", METERS_PER_MILE, 90)]}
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


class CheckpointApiTests(APITestCase):
    def make_request_data(
        self,
        distance_miles=75,
        interval_miles=10,
        duration_seconds=7500,
        departure_datetime="2026-01-01T08:00:00+00:00",
    ):
        return {
            "geometry": route_geometry(distance_miles),
            "distance_meters": distance_miles * METERS_PER_MILE,
            "duration_seconds": duration_seconds,
            "departure_datetime": departure_datetime,
            "checkpoint_interval_miles": interval_miles,
        }

    def post_checkpoints(self, data):
        return self.client.post(
            "/api/routes/checkpoints/",
            data,
            format="json",
        )

    def test_supported_intervals_generate_expected_checkpoints(self):
        expected = {
            10: [10, 20, 30, 40, 50, 60, 70, 75],
            25: [25, 50, 75],
            50: [50, 75],
        }
        for interval, expected_distances in expected.items():
            with self.subTest(interval=interval):
                response = self.post_checkpoints(
                    self.make_request_data(interval_miles=interval)
                )

                self.assertEqual(response.status_code, 200)
                checkpoints = response.json()["data"]["checkpoints"]
                actual_distances = [
                    round(item["cumulative_distance_miles"], 6)
                    for item in checkpoints
                ]
                self.assertEqual(actual_distances, expected_distances)

    def test_checkpoint_coordinates_follow_geodesic_route(self):
        response = self.post_checkpoints(
            self.make_request_data(distance_miles=25, interval_miles=10)
        )
        checkpoint = response.json()["data"]["checkpoints"][0]
        expected = Geodesic.WGS84.Direct(
            0,
            0,
            90,
            10 * METERS_PER_MILE,
        )

        self.assertAlmostEqual(checkpoint["latitude"], expected["lat2"], places=8)
        self.assertAlmostEqual(checkpoint["longitude"], expected["lon2"], places=8)

    def test_cumulative_distances_account_for_route_geometry(self):
        response = self.post_checkpoints(
            self.make_request_data(distance_miles=25, interval_miles=10)
        )
        checkpoints = response.json()["data"]["checkpoints"]

        self.assertEqual(
            [round(item["cumulative_distance_miles"], 6) for item in checkpoints],
            [10, 20, 25],
        )

    def test_eta_uses_distance_proportional_duration(self):
        response = self.post_checkpoints(
            self.make_request_data(
                distance_miles=25,
                interval_miles=10,
                duration_seconds=10_000,
            )
        )
        data = response.json()["data"]

        self.assertEqual(data["eta_method"], "distance_proportional")
        self.assertEqual(
            data["checkpoints"][0]["estimated_arrival_datetime"],
            "2026-01-01T09:06:40+00:00",
        )
        self.assertEqual(
            data["checkpoints"][-1]["estimated_arrival_datetime"],
            "2026-01-01T10:46:40+00:00",
        )

    def test_final_destination_is_added_when_interval_does_not_divide_route(self):
        geometry = route_geometry(23)
        response = self.post_checkpoints(
            self.make_request_data(distance_miles=23, interval_miles=10)
        )
        data = response.json()["data"]
        checkpoints = data["checkpoints"]
        destination_longitude, destination_latitude = geometry["coordinates"][-1]

        self.assertEqual(
            [round(item["cumulative_distance_miles"], 6) for item in checkpoints],
            [10, 20, 23],
        )
        self.assertEqual(checkpoints[-1]["longitude"], destination_longitude)
        self.assertEqual(checkpoints[-1]["latitude"], destination_latitude)
        self.assertEqual(data["geometry"], geometry)

    def test_checkpoints_account_for_each_route_segment(self):
        first_turn = Geodesic.WGS84.Direct(
            0,
            0,
            90,
            10 * METERS_PER_MILE,
        )
        destination = Geodesic.WGS84.Direct(
            first_turn["lat2"],
            first_turn["lon2"],
            0,
            10 * METERS_PER_MILE,
        )
        geometry = {
            "type": "LineString",
            "coordinates": [
                [0, 0],
                [first_turn["lon2"], first_turn["lat2"]],
                [destination["lon2"], destination["lat2"]],
            ],
        }
        response = self.post_checkpoints(
            {
                "geometry": geometry,
                "distance_meters": 20 * METERS_PER_MILE,
                "duration_seconds": 2000,
                "departure_datetime": "2026-01-01T08:00:00+00:00",
                "checkpoint_interval_miles": 10,
            }
        )
        checkpoints = response.json()["data"]["checkpoints"]

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(checkpoints), 2)
        self.assertAlmostEqual(checkpoints[0]["longitude"], first_turn["lon2"])
        self.assertAlmostEqual(checkpoints[0]["latitude"], first_turn["lat2"])
        self.assertAlmostEqual(checkpoints[0]["cumulative_distance_miles"], 10)
        self.assertAlmostEqual(checkpoints[1]["cumulative_distance_miles"], 20)

    def test_timezone_offset_is_preserved_in_arrival_times(self):
        response = self.post_checkpoints(
            self.make_request_data(
                distance_miles=25,
                interval_miles=10,
                duration_seconds=10_000,
                departure_datetime="2026-01-01T08:00:00+05:30",
            )
        )

        self.assertEqual(
            response.json()["data"]["checkpoints"][0]["estimated_arrival_datetime"],
            "2026-01-01T09:06:40+05:30",
        )

    def test_invalid_or_empty_geometry_returns_validation_error(self):
        for geometry in (
            {"type": "LineString", "coordinates": []},
            {"type": "Polygon", "coordinates": []},
            {
                "type": "LineString",
                "coordinates": [[181, 0], [182, 0]],
            },
        ):
            with self.subTest(geometry=geometry):
                data = self.make_request_data()
                data["geometry"] = geometry
                response = self.post_checkpoints(data)

                self.assertEqual(response.status_code, 400)
                self.assertEqual(
                    response.json()["error"]["code"],
                    "validation_error",
                )

    def test_invalid_checkpoint_interval_is_rejected(self):
        response = self.post_checkpoints(
            self.make_request_data(interval_miles=15)
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn(
            "checkpoint_interval_miles",
            response.json()["error"]["details"],
        )

    def test_invalid_departure_datetime_is_rejected(self):
        for departure_datetime in (
            "not-a-datetime",
            "2026-01-01T08:00:00",
        ):
            with self.subTest(departure_datetime=departure_datetime):
                response = self.post_checkpoints(
                    self.make_request_data(departure_datetime=departure_datetime)
                )

                self.assertEqual(response.status_code, 400)
                self.assertIn(
                    "departure_datetime",
                    response.json()["error"]["details"],
                )

    def test_zero_duration_and_inconsistent_distance_are_rejected(self):
        zero_duration = self.make_request_data(duration_seconds=0)
        response = self.post_checkpoints(zero_duration)
        self.assertEqual(response.status_code, 400)
        self.assertIn("duration_seconds", response.json()["error"]["details"])

        inconsistent_distance = self.make_request_data()
        inconsistent_distance["distance_meters"] *= 2
        response = self.post_checkpoints(inconsistent_distance)
        self.assertEqual(response.status_code, 400)
        self.assertIn("distance_meters", response.json()["error"]["details"])


class CorsPreflightTests(APITestCase):
    @override_settings(CORS_ALLOWED_ORIGINS=["https://haul-shield.vercel.app"])
    def test_options_preflight_allows_production_vercel_origin(self):
        response = self.client.options(
            "/api/routes/recommend/",
            HTTP_ORIGIN="https://haul-shield.vercel.app",
            HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
            HTTP_ACCESS_CONTROL_REQUEST_HEADERS="content-type",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["Access-Control-Allow-Origin"],
            "https://haul-shield.vercel.app",
        )

    def test_options_preflight_allows_vercel_preview_origin(self):
        preview_origin = "https://haul-shield-nn1pxgu8n-rajeswaran-ds-projects.vercel.app"
        response = self.client.options(
            "/api/routes/recommend/",
            HTTP_ORIGIN=preview_origin,
            HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
            HTTP_ACCESS_CONTROL_REQUEST_HEADERS="content-type",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["Access-Control-Allow-Origin"],
            preview_origin,
        )


@override_settings(TOMTOM_API_KEY="test-tomtom-key")
class TruckWeightAndProviderErrorTests(APITestCase):
    def _route_payload(self):
        return {
            "routes": [
                route_feature("weighted-route", 10000, 600),
            ]
        }

    def _request_body(self, **extra):
        body = {
            "origin": {"latitude": 41.883229, "longitude": -87.632398},
            "destination": {"latitude": 39.768403, "longitude": -86.158068},
        }
        body.update(extra)
        return body

    @patch("routing.services.urlopen")
    def test_load_weight_lb_is_sent_to_tomtom_as_kilograms(self, mock_urlopen):
        mock_urlopen.return_value = provider_response(self._route_payload())
        response = self.client.post(
            "/api/routes/alternatives/",
            self._request_body(load_weight_lb=42000),
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        sent_request = mock_urlopen.call_args.args[0]
        sent_body = json.loads(sent_request.data.decode("utf-8"))
        self.assertEqual(sent_body["vehicleWeightInKilograms"], 19051)

    @patch("routing.services.urlopen")
    def test_omitting_load_weight_omits_vehicle_weight_parameter(self, mock_urlopen):
        mock_urlopen.return_value = provider_response(self._route_payload())
        response = self.client.post(
            "/api/routes/alternatives/",
            self._request_body(),
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        sent_request = mock_urlopen.call_args.args[0]
        sent_body = json.loads(sent_request.data.decode("utf-8"))
        self.assertNotIn("vehicleWeightInKilograms", sent_body)

    def test_negative_load_weight_is_rejected(self):
        response = self.client.post(
            "/api/routes/alternatives/",
            self._request_body(load_weight_lb=-500),
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    @patch("routing.services.urlopen")
    def test_tomtom_no_route_found_400_returns_clean_404(self, mock_urlopen):
        error_body = json.dumps(
            {
                "detailedError": {
                    "code": "NO_ROUTE_FOUND",
                    "message": "No valid route found",
                }
            }
        ).encode("utf-8")
        mock_urlopen.side_effect = HTTPError(
            ROUTING_URL,
            400,
            "Bad Request",
            {},
            io.BytesIO(error_body),
        )
        response = self.client.post(
            "/api/routes/alternatives/",
            self._request_body(),
            format="json",
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["code"], "no_routes_found")

    @patch("routing.services.urlopen")
    def test_tomtom_generic_400_returns_400_instead_of_502(self, mock_urlopen):
        mock_urlopen.side_effect = HTTPError(
            ROUTING_URL,
            400,
            "Bad Request",
            {},
            io.BytesIO(b'{"detailedError":{"code":"INVALID_PARAMETER"}}'),
        )
        response = self.client.post(
            "/api/routes/alternatives/",
            self._request_body(),
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "provider_invalid_request")
