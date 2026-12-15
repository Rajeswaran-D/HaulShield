import io
import json
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APITestCase


def hourly_location(
    times,
    wind=(10,),
    rain=(2,),
    snowfall=(0.5,),
):
    return {
        "hourly_units": {
            "time": "iso8601",
            "wind_speed_10m": "km/h",
            "rain": "mm",
            "snowfall": "cm",
        },
        "hourly": {
            "time": list(times),
            "wind_speed_10m": list(wind),
            "rain": list(rain),
            "snowfall": list(snowfall),
        },
    }


def mock_response(payload):
    response = MagicMock()
    response.__enter__.return_value = response
    response.read.return_value = json.dumps(payload).encode("utf-8")
    return response


def checkpoint(
    checkpoint_id="checkpoint-1",
    sequence_number=1,
    latitude=51.5,
    longitude=-0.1,
    arrival="2026-01-01T10:30:00+00:00",
):
    return {
        "checkpoint_id": checkpoint_id,
        "sequence_number": sequence_number,
        "latitude": latitude,
        "longitude": longitude,
        "estimated_arrival_datetime": arrival,
    }


@override_settings(WEATHERAPI_KEY="", OPENWEATHER_API_KEY="")
class CheckpointWeatherApiTests(APITestCase):
    def setUp(self):
        cache.clear()
    def post_checkpoints(self, checkpoints):
        return self.client.post(
            "/api/weather/checkpoints/",
            {"checkpoints": checkpoints},
            format="json",
        )

    def test_successful_weather_retrieval(self):
        provider_data = hourly_location(
            ["2026-01-01T10:00"],
            wind=(10,),
            rain=(2,),
            snowfall=(0.5,),
        )
        with patch(
            "weather.services.urlopen",
            return_value=mock_response(provider_data),
        ):
            response = self.post_checkpoints([checkpoint()])

        self.assertEqual(response.status_code, 200)
        item = response.json()["data"]["checkpoints"][0]
        self.assertEqual(item["checkpoint_id"], "checkpoint-1")
        self.assertEqual(item["sequence"], 1)
        self.assertEqual(item["weather_status"], "available")
        self.assertEqual(item["weather_source"], "open-meteo")
        self.assertEqual(item["forecast_timestamp"], "2026-01-01T10:00:00+00:00")
        self.assertIsNone(item["weather_error"])

    def test_wind_speed_is_converted_from_kmh_to_mph(self):
        with patch(
            "weather.services.urlopen",
            return_value=mock_response(
                hourly_location(["2026-01-01T10:00"], wind=(100,))
            ),
        ):
            response = self.post_checkpoints([checkpoint()])

        item = response.json()["data"]["checkpoints"][0]
        self.assertEqual(item["wind_mph"], 62.14)

    def test_rainfall_is_converted_from_mm_to_inches_per_hour(self):
        with patch(
            "weather.services.urlopen",
            return_value=mock_response(
                hourly_location(["2026-01-01T10:00"], rain=(25.4,))
            ),
        ):
            response = self.post_checkpoints([checkpoint()])

        item = response.json()["data"]["checkpoints"][0]
        self.assertEqual(item["rain_in_per_hour"], 1)

    def test_snowfall_is_converted_from_cm_to_inches_per_hour(self):
        with patch(
            "weather.services.urlopen",
            return_value=mock_response(
                hourly_location(["2026-01-01T10:00"], snowfall=(2.54,))
            ),
        ):
            response = self.post_checkpoints([checkpoint()])

        item = response.json()["data"]["checkpoints"][0]
        self.assertEqual(item["snow_in_per_hour"], 1)

    def test_each_checkpoint_uses_its_own_arrival_hour(self):
        locations = [
            hourly_location(
                ["2026-01-01T10:00", "2026-01-01T11:00"],
                wind=(10, 20),
            ),
            hourly_location(
                ["2026-01-01T10:00", "2026-01-01T11:00"],
                wind=(30, 40),
            ),
        ]
        checkpoints = [
            checkpoint(arrival="2026-01-01T10:15:00+00:00"),
            checkpoint(
                checkpoint_id="checkpoint-2",
                sequence_number=2,
                arrival="2026-01-01T11:45:00+00:00",
            ),
        ]
        with patch(
            "weather.services.urlopen",
            return_value=mock_response(locations),
        ):
            response = self.post_checkpoints(checkpoints)

        items = response.json()["data"]["checkpoints"]
        self.assertEqual(
            [item["forecast_timestamp"] for item in items],
            [
                "2026-01-01T10:00:00+00:00",
                "2026-01-01T11:00:00+00:00",
            ],
        )
        self.assertEqual([item["wind_mph"] for item in items], [6.21, 24.85])

    def test_multiple_checkpoints_are_batched_into_one_request(self):
        provider_data = [
            hourly_location(["2026-01-01T10:00"]),
            hourly_location(["2026-01-01T10:00"]),
        ]
        checkpoints = [
            checkpoint(latitude=1, longitude=2),
            checkpoint(
                checkpoint_id="checkpoint-2",
                sequence_number=2,
                latitude=3,
                longitude=4,
            ),
        ]
        with patch(
            "weather.services.urlopen",
            return_value=mock_response(provider_data),
        ) as mock_urlopen:
            response = self.post_checkpoints(checkpoints)

        self.assertEqual(response.status_code, 200)
        mock_urlopen.assert_called_once()
        request = mock_urlopen.call_args.args[0]
        query = parse_qs(urlsplit(request.full_url).query)
        self.assertEqual(query["latitude"], ["1.00000000,3.00000000"])
        self.assertEqual(query["longitude"], ["2.00000000,4.00000000"])
        self.assertEqual(query["timezone"], ["UTC"])

    def test_missing_hourly_value_marks_checkpoint_unavailable(self):
        provider_data = hourly_location(
            ["2026-01-01T10:00"],
            wind=(10,),
            rain=(None,),
            snowfall=(0.5,),
        )
        with patch(
            "weather.services.urlopen",
            return_value=mock_response(provider_data),
        ):
            response = self.post_checkpoints([checkpoint()])

        item = response.json()["data"]["checkpoints"][0]
        self.assertEqual(item["weather_status"], "unavailable")
        self.assertEqual(item["weather_error"], "missing_hourly_value")
        self.assertIsNone(item["rain_in_per_hour"])
        self.assertIsNotNone(item["wind_mph"])

    def test_arrival_outside_forecast_window_is_unavailable(self):
        provider_data = hourly_location(["2026-01-01T10:00"])
        with patch(
            "weather.services.urlopen",
            return_value=mock_response(provider_data),
        ):
            response = self.post_checkpoints(
                [checkpoint(arrival="2026-01-20T10:30:00+00:00")]
            )

        item = response.json()["data"]["checkpoints"][0]
        self.assertEqual(item["weather_status"], "unavailable")
        self.assertEqual(item["weather_error"], "forecast_unavailable")
        self.assertIsNone(item["forecast_timestamp"])
        self.assertIsNone(item["wind_mph"])

    def test_provider_timeout_marks_weather_unavailable(self):
        with patch(
            "weather.services.urlopen",
            side_effect=TimeoutError("internal timeout detail"),
        ):
            response = self.post_checkpoints([checkpoint()])

        item = response.json()["data"]["checkpoints"][0]
        self.assertEqual(response.status_code, 200)
        self.assertEqual(item["weather_status"], "unavailable")
        self.assertEqual(item["weather_error"], "provider_timeout")
        self.assertNotIn("internal timeout detail", response.content.decode())

    def test_provider_http_error_marks_weather_unavailable(self):
        provider_error = HTTPError(
            "https://api.open-meteo.com",
            503,
            "Service Unavailable",
            None,
            io.BytesIO(b"private provider response"),
        )
        with patch(
            "weather.services.urlopen",
            side_effect=provider_error,
        ):
            response = self.post_checkpoints([checkpoint()])

        item = response.json()["data"]["checkpoints"][0]
        self.assertEqual(item["weather_status"], "unavailable")
        self.assertEqual(item["weather_error"], "provider_http_error")
        self.assertNotIn("private provider response", response.content.decode())

    def test_invalid_provider_response_marks_weather_unavailable(self):
        with patch(
            "weather.services.urlopen",
            return_value=mock_response({"unexpected": "shape"}),
        ):
            response = self.post_checkpoints([checkpoint()])

        item = response.json()["data"]["checkpoints"][0]
        self.assertEqual(item["weather_status"], "unavailable")
        self.assertEqual(item["weather_error"], "provider_invalid_response")

    def test_timezone_is_sent_as_utc_and_arrival_offset_is_preserved(self):
        provider_data = hourly_location(["2026-01-01T10:00"])
        with patch(
            "weather.services.urlopen",
            return_value=mock_response(provider_data),
        ) as mock_urlopen:
            response = self.post_checkpoints(
                [
                    checkpoint(
                        arrival="2026-01-01T15:45:00+05:30",
                    )
                ]
            )

        item = response.json()["data"]["checkpoints"][0]
        self.assertEqual(
            item["estimated_arrival"],
            "2026-01-01T15:45:00+05:30",
        )
        self.assertEqual(
            item["forecast_timestamp"],
            "2026-01-01T10:00:00+00:00",
        )
        request = mock_urlopen.call_args.args[0]
        self.assertEqual(
            parse_qs(urlsplit(request.full_url).query)["timezone"],
            ["UTC"],
        )

    def test_empty_or_invalid_checkpoint_input_is_rejected(self):
        empty_response = self.post_checkpoints([])
        self.assertEqual(empty_response.status_code, 400)

        invalid_response = self.post_checkpoints(
            [
                checkpoint(
                    latitude=91,
                    arrival="2026-01-01T10:30:00",
                )
            ]
        )
        self.assertEqual(invalid_response.status_code, 400)
        self.assertEqual(
            invalid_response.json()["error"]["code"],
            "validation_error",
        )

    def test_missing_hourly_arrays_are_unavailable(self):
        incomplete = {
            "hourly_units": {
                "wind_speed_10m": "km/h",
                "rain": "mm",
                "snowfall": "cm",
            },
            "hourly": {"time": ["2026-01-01T10:00"]},
        }
        with patch(
            "weather.services.urlopen",
            return_value=mock_response(incomplete),
        ):
            response = self.post_checkpoints([checkpoint()])

        item = response.json()["data"]["checkpoints"][0]
        self.assertEqual(item["weather_error"], "missing_hourly_value")

    def test_unexpected_batch_size_is_unavailable(self):
        incomplete = hourly_location(["2026-01-01T10:00"])
        with patch(
            "weather.services.urlopen",
            return_value=mock_response([incomplete, incomplete]),
        ):
            response = self.post_checkpoints([checkpoint()])

        item = response.json()["data"]["checkpoints"][0]
        self.assertEqual(item["weather_error"], "provider_invalid_response")


    @patch("weather.services.urlopen")
    def test_cached_forecast_avoids_duplicate_provider_calls(self, mock_urlopen):
        mock_urlopen.return_value = mock_response(
            hourly_location(["2026-01-01T10:00"], wind=(20,), rain=(0,), snowfall=(0,))
        )
        payload = {
            "checkpoints": [
                {
                    "checkpoint_id": "cp-1",
                    "sequence_number": 1,
                    "latitude": 41.881,
                    "longitude": -87.631,
                    "estimated_arrival_datetime": "2026-01-01T10:00:00Z",
                }
            ]
        }
        first = self.client.post("/api/weather/checkpoints/", payload, format="json")
        second = self.client.post("/api/weather/checkpoints/", payload, format="json")
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(mock_urlopen.call_count, 1)

    @patch("weather.services.time.sleep")
    @patch("weather.services.urlopen")
    def test_rate_limit_429_retries_once_and_does_not_cache_error(
        self, mock_urlopen, mock_sleep
    ):
        mock_urlopen.side_effect = HTTPError(
            "https://api.open-meteo.com/v1/forecast",
            429,
            "Too Many Requests",
            {"Retry-After": "1"},
            io.BytesIO(b""),
        )
        payload = {
            "checkpoints": [
                {
                    "checkpoint_id": "cp-1",
                    "sequence_number": 1,
                    "latitude": 41.881,
                    "longitude": -87.631,
                    "estimated_arrival_datetime": "2026-01-01T10:00:00Z",
                }
            ]
        }
        first = self.client.post("/api/weather/checkpoints/", payload, format="json")
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.data["data"]["checkpoints"][0]["weather_status"], "unavailable")
        self.assertEqual(first.data["data"]["checkpoints"][0]["weather_error"], "provider_rate_limited")
        self.assertEqual(mock_urlopen.call_count, 2)
        mock_sleep.assert_called_once_with(1.0)


@override_settings(OPENWEATHER_API_KEY="")
class WeatherApiPrimaryAndFallbackTests(APITestCase):
    def setUp(self):
        cache.clear()

    def _weatherapi_payload(self, epoch_seconds, wind_mph=18.5, precip_in=0.25, snow_cm=2.54):
        return {
            "forecast": {
                "forecastday": [
                    {
                        "hour": [
                            {
                                "time_epoch": epoch_seconds,
                                "wind_mph": wind_mph,
                                "precip_in": precip_in,
                                "snow_cm": snow_cm,
                            }
                        ]
                    }
                ]
            }
        }

    @patch("weather.services.urlopen")
    def test_weatherapi_primary_success_and_unit_conversions(self, mock_urlopen):
        mock_urlopen.return_value = mock_response(
            self._weatherapi_payload(1767261600, wind_mph=22.3, precip_in=0.15, snow_cm=2.54)
        )
        payload = {
            "checkpoints": [
                {
                    "checkpoint_id": "cp-1",
                    "sequence_number": 1,
                    "latitude": 41.883229,
                    "longitude": -87.632398,
                    "estimated_arrival_datetime": "2026-01-01T10:30:00Z",
                }
            ]
        }
        with self.settings(WEATHERAPI_KEY="test-weatherapi-key"):
            response = self.client.post("/api/weather/checkpoints/", payload, format="json")

        self.assertEqual(response.status_code, 200)
        item = response.data["data"]["checkpoints"][0]
        self.assertEqual(item["weather_status"], "available")
        self.assertEqual(item["weather_source"], "weatherapi")
        self.assertEqual(item["forecast_timestamp"], "2026-01-01T10:00:00+00:00")
        self.assertEqual(item["wind_mph"], 22.3)
        self.assertEqual(item["rain_in_per_hour"], 0.15)
        self.assertEqual(item["snow_in_per_hour"], 1.0)

    @patch("weather.services.urlopen")
    def test_weatherapi_429_triggers_open_meteo_fallback(self, mock_urlopen):
        mock_urlopen.side_effect = [
            HTTPError(
                "https://api.weatherapi.com/v1/forecast.json",
                429,
                "Too Many Requests",
                {},
                io.BytesIO(b""),
            ),
            mock_response(
                hourly_location(["2026-01-01T10:00"], wind=(30,), rain=(2.54,), snowfall=(0,))
            ),
        ]
        payload = {
            "checkpoints": [
                {
                    "checkpoint_id": "cp-1",
                    "sequence_number": 1,
                    "latitude": 41.883229,
                    "longitude": -87.632398,
                    "estimated_arrival_datetime": "2026-01-01T10:00:00Z",
                }
            ]
        }
        with self.settings(WEATHERAPI_KEY="test-weatherapi-key"):
            response = self.client.post("/api/weather/checkpoints/", payload, format="json")

        self.assertEqual(response.status_code, 200)
        item = response.data["data"]["checkpoints"][0]
        self.assertEqual(item["weather_status"], "available")
        self.assertEqual(item["weather_source"], "open-meteo")

    @patch("weather.services.urlopen")
    def test_weatherapi_timeout_triggers_open_meteo_fallback_and_handles_both_failing(
        self, mock_urlopen
    ):
        mock_urlopen.side_effect = [
            TimeoutError("timed out"),
            TimeoutError("open-meteo timed out"),
        ]
        payload = {
            "checkpoints": [
                {
                    "checkpoint_id": "cp-1",
                    "sequence_number": 1,
                    "latitude": 41.883229,
                    "longitude": -87.632398,
                    "estimated_arrival_datetime": "2026-01-01T10:00:00Z",
                }
            ]
        }
        with self.settings(WEATHERAPI_KEY="test-weatherapi-key"):
            response = self.client.post("/api/weather/checkpoints/", payload, format="json")

        self.assertEqual(response.status_code, 200)
        item = response.data["data"]["checkpoints"][0]
        self.assertEqual(item["weather_status"], "unavailable")
        self.assertEqual(item["weather_error"], "provider_timeout")

    @patch("weather.services.urlopen")
    def test_weatherapi_missing_hour_does_not_fallback_and_supports_partial_coverage(
        self, mock_urlopen
    ):
        mock_urlopen.side_effect = [
            mock_response(self._weatherapi_payload(1767261600)),
            mock_response(self._weatherapi_payload(1767261600)),
            mock_response(hourly_location(["2026-01-01T10:00"])),
        ]
        payload = {
            "checkpoints": [
                {
                    "checkpoint_id": "cp-1",
                    "sequence_number": 1,
                    "latitude": 41.883229,
                    "longitude": -87.632398,
                    "estimated_arrival_datetime": "2026-01-01T10:00:00Z",
                },
                {
                    "checkpoint_id": "cp-2",
                    "sequence_number": 2,
                    "latitude": 40.0,
                    "longitude": -86.0,
                    "estimated_arrival_datetime": "2026-01-01T15:00:00Z",
                },
            ]
        }
        with self.settings(WEATHERAPI_KEY="test-weatherapi-key"):
            response = self.client.post("/api/weather/checkpoints/", payload, format="json")

        self.assertEqual(response.status_code, 200)
        items = response.data["data"]["checkpoints"]
        self.assertEqual(items[0]["weather_status"], "available")
        self.assertEqual(items[1]["weather_status"], "unavailable")
        self.assertEqual(items[1]["weather_error"], "forecast_unavailable")
        self.assertEqual(mock_urlopen.call_count, 3)


class GlobalWeatherMatchingAndFallbackTests(APITestCase):
    def setUp(self):
        cache.clear()

    def _weatherapi_payload(self, epochs, wind_mph=12.0, precip_in=0.1, snow_cm=0.0):
        return {
            "forecast": {
                "forecastday": [
                    {
                        "hour": [
                            {
                                "time_epoch": ep,
                                "wind_mph": wind_mph,
                                "precip_in": precip_in,
                                "snow_cm": snow_cm,
                            }
                            for ep in epochs
                        ]
                    }
                ]
            }
        }

    def _openweather_payload(self, entries):
        return {"list": entries}

    @patch("weather.services.urlopen")
    def test_weatherapi_half_hour_timezone_matches_nearest_hour(self, mock_urlopen):
        # 2026-12-15T12:30:00Z (Asia/Kolkata local hour :30 UTC)
        epoch_1130 = 1797334200
        epoch_1230 = 1797337800
        mock_urlopen.return_value = mock_response(
            self._weatherapi_payload([epoch_1130, epoch_1230], wind_mph=9.5, precip_in=0.0, snow_cm=0.0)
        )
        payload = {
            "checkpoints": [
                {
                    "checkpoint_id": "cp-india",
                    "sequence_number": 1,
                    "latitude": 30.8165,
                    "longitude": 75.1717,
                    "estimated_arrival_datetime": "2026-12-15T12:41:00Z",
                }
            ]
        }
        with self.settings(WEATHERAPI_KEY="wa-key", OPENWEATHER_API_KEY=""):
            response = self.client.post("/api/weather/checkpoints/", payload, format="json")

        self.assertEqual(response.status_code, 200)
        item = response.data["data"]["checkpoints"][0]
        self.assertEqual(item["weather_status"], "available")
        self.assertEqual(item["weather_source"], "weatherapi")
        self.assertEqual(item["forecast_timestamp"], "2026-12-15T12:30:00+00:00")
        self.assertEqual(item["wind_mph"], 9.5)

    @patch("weather.services.urlopen")
    def test_weatherapi_45min_timezone_matches_nearest_hour(self, mock_urlopen):
        # 2026-12-15T12:15:00Z (Asia/Kathmandu +05:45 local hour)
        epoch_1215 = 1797336900
        mock_urlopen.return_value = mock_response(
            self._weatherapi_payload([epoch_1215], wind_mph=6.2, precip_in=0.0, snow_cm=0.0)
        )
        payload = {
            "checkpoints": [
                {
                    "checkpoint_id": "cp-nepal",
                    "sequence_number": 1,
                    "latitude": 27.7172,
                    "longitude": 85.324,
                    "estimated_arrival_datetime": "2026-12-15T12:00:00Z",
                }
            ]
        }
        with self.settings(WEATHERAPI_KEY="wa-key", OPENWEATHER_API_KEY=""):
            response = self.client.post("/api/weather/checkpoints/", payload, format="json")

        self.assertEqual(response.status_code, 200)
        item = response.data["data"]["checkpoints"][0]
        self.assertEqual(item["weather_status"], "available")
        self.assertEqual(item["weather_source"], "weatherapi")
        self.assertEqual(item["forecast_timestamp"], "2026-12-15T12:15:00+00:00")
        self.assertEqual(item["wind_mph"], 6.2)

    @patch("weather.services.urlopen")
    def test_weatherapi_403_falls_back_to_openweather_with_leading_window(self, mock_urlopen):
        # 2026-12-15T15:00:00Z = 1797346800 (covers leading 12:00Z-15:00Z window)
        ow_1500 = 1797346800
        mock_urlopen.side_effect = [
            HTTPError(
                "https://api.weatherapi.com/v1/forecast.json",
                403,
                "Forbidden",
                {},
                io.BytesIO(b""),
            ),
            mock_response(
                self._openweather_payload(
                    [
                        {
                            "dt": ow_1500,
                            "wind": {"speed": 11.4},
                            "rain": {"3h": 7.62},
                            "snow": {"3h": 0.0},
                        }
                    ]
                )
            ),
        ]
        payload = {
            "checkpoints": [
                {
                    "checkpoint_id": "cp-now",
                    "sequence_number": 1,
                    "latitude": 30.8165,
                    "longitude": 75.1717,
                    "estimated_arrival_datetime": "2026-12-15T12:05:00Z",
                }
            ]
        }
        with self.settings(WEATHERAPI_KEY="wa-key", OPENWEATHER_API_KEY="ow-key"):
            response = self.client.post("/api/weather/checkpoints/", payload, format="json")

        self.assertEqual(response.status_code, 200)
        item = response.data["data"]["checkpoints"][0]
        self.assertEqual(item["weather_status"], "available")
        self.assertEqual(item["weather_source"], "openweathermap")
        self.assertEqual(item["forecast_timestamp"], "2026-12-15T15:00:00+00:00")
        self.assertEqual(item["wind_mph"], 11.4)
        self.assertEqual(item["rain_in_per_hour"], 0.1)

    @patch("weather.services.urlopen")
    def test_openweather_rejects_arrival_before_leading_window(self, mock_urlopen):
        # 2026-12-15T15:00:00Z = 1797346800; arrival at 11:00Z is 4h earlier (>3h)
        ow_1500 = 1797346800
        mock_urlopen.side_effect = [
            mock_response(self._openweather_payload([{"dt": ow_1500, "wind": {"speed": 8.0}}])),
            mock_response(hourly_location(["2026-12-15T20:00"])),
        ]
        payload = {
            "checkpoints": [
                {
                    "checkpoint_id": "cp-old",
                    "sequence_number": 1,
                    "latitude": 30.8165,
                    "longitude": 75.1717,
                    "estimated_arrival_datetime": "2026-12-15T11:00:00Z",
                }
            ]
        }
        with self.settings(WEATHERAPI_KEY="", OPENWEATHER_API_KEY="ow-key"):
            response = self.client.post("/api/weather/checkpoints/", payload, format="json")

        self.assertEqual(response.status_code, 200)
        item = response.data["data"]["checkpoints"][0]
        self.assertEqual(item["weather_status"], "unavailable")
        self.assertEqual(item["weather_error"], "forecast_unavailable")

    @patch("weather.services.urlopen")
    def test_weatherapi_deduplicates_nearby_coordinates_in_single_batch(self, mock_urlopen):
        epoch_1000 = 1767261600
        mock_urlopen.return_value = mock_response(
            self._weatherapi_payload([epoch_1000], wind_mph=14.0, precip_in=0.0, snow_cm=0.0)
        )
        payload = {
            "checkpoints": [
                {
                    "checkpoint_id": "cp-1",
                    "sequence_number": 1,
                    "latitude": 41.8811,
                    "longitude": -87.6311,
                    "estimated_arrival_datetime": "2026-01-01T10:00:00Z",
                },
                {
                    "checkpoint_id": "cp-2",
                    "sequence_number": 2,
                    "latitude": 41.8822,
                    "longitude": -87.6322,
                    "estimated_arrival_datetime": "2026-01-01T10:15:00Z",
                },
            ]
        }
        with self.settings(WEATHERAPI_KEY="wa-key", OPENWEATHER_API_KEY=""):
            response = self.client.post("/api/weather/checkpoints/", payload, format="json")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(mock_urlopen.call_count, 1)
        items = response.data["data"]["checkpoints"]
        self.assertEqual([item["weather_status"] for item in items], ["available", "available"])

    @patch("weather.services.urlopen")
    def test_over_100_checkpoints_are_accepted_and_chunked_for_open_meteo(self, mock_urlopen):
        def fake_open_meteo(request, timeout):
            params = parse_qs(urlsplit(request.full_url).query)
            count = len(params["latitude"][0].split(","))
            return mock_response(
                [hourly_location(["2026-01-01T10:00"], wind=(15,), rain=(0,), snowfall=(0,)) for _ in range(count)]
            )

        mock_urlopen.side_effect = fake_open_meteo
        checkpoints = [
            {
                "checkpoint_id": f"cp-{index}",
                "sequence_number": index + 1,
                "latitude": 35.0 + index * 0.05,
                "longitude": -100.0 + index * 0.05,
                "estimated_arrival_datetime": "2026-01-01T10:00:00Z",
            }
            for index in range(120)
        ]
        with self.settings(WEATHERAPI_KEY="", OPENWEATHER_API_KEY=""):
            response = self.client.post(
                "/api/weather/checkpoints/",
                {"checkpoints": checkpoints},
                format="json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["data"]["checkpoints"]), 120)
        self.assertEqual(mock_urlopen.call_count, 3)
        self.assertTrue(
            all(item["weather_status"] == "available" for item in response.data["data"]["checkpoints"])
        )
