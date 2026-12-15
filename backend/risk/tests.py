from django.test import SimpleTestCase
from rest_framework.test import APITestCase

from risk.calculations import classify_rain, classify_snow, classify_wind


def checkpoint(checkpoint_id, sequence, distance, latitude=51.5, longitude=-0.1):
    return {
        "checkpoint_id": checkpoint_id,
        "sequence_number": sequence,
        "cumulative_distance_miles": distance,
        "latitude": latitude,
        "longitude": longitude,
        "estimated_arrival_datetime": "2026-01-01T10:00:00+00:00",
    }


def weather(
    checkpoint_id,
    sequence,
    latitude=51.5,
    longitude=-0.1,
    status="available",
    wind=10,
    rain=0,
    snow=0,
    error=None,
):
    return {
        "checkpoint_id": checkpoint_id,
        "sequence": sequence,
        "latitude": latitude,
        "longitude": longitude,
        "estimated_arrival": "2026-01-01T10:00:00+00:00",
        "forecast_timestamp": "2026-01-01T10:00:00+00:00",
        "wind_mph": wind,
        "rain_in_per_hour": rain,
        "snow_in_per_hour": snow,
        "weather_status": status,
        "weather_source": "open-meteo",
        "weather_error": error,
    }


def risk_request(
    checkpoints,
    weather_checkpoints,
    total_miles=35,
    load_weight=20_000,
    interval=10,
):
    return {
        "route": {"route_id": "route-1", "distance_miles": total_miles},
        "checkpoints": checkpoints,
        "weather": {"checkpoints": weather_checkpoints},
        "load_weight_lb": load_weight,
        "sampling_interval_miles": interval,
    }


def route_alternative(route_id, duration_seconds=3600, distance_miles=100):
    return {
        "route_id": route_id,
        "distance_miles": distance_miles,
        "duration_seconds": duration_seconds,
        "summary": {"distance": distance_miles * 1609.344, "duration": duration_seconds},
    }


def recommendation_risk(
    route_id,
    total_miles=100,
    severe_miles=0,
    high_miles=0,
    no_travel_miles=0,
    unavailable_miles=0,
    average_risk_score=2.5,
):
    low_miles = (
        total_miles
        - severe_miles
        - high_miles
        - no_travel_miles
        - unavailable_miles
    )
    return {
        "route_id": route_id,
        "risk_summary": {
            "low_miles": low_miles,
            "moderate_miles": 0,
            "high_miles": high_miles,
            "severe_miles": severe_miles,
            "no_travel_miles": no_travel_miles,
            "unavailable_miles": unavailable_miles,
            "average_risk_score": average_risk_score,
            "total_route_miles": total_miles,
        },
    }


class RiskClassificationTests(SimpleTestCase):
    def test_wind_thresholds_and_boundaries(self):
        cases = (
            (24.99, "Low"),
            (25, "Moderate"),
            (34.99, "Moderate"),
            (35, "High"),
            (44.99, "High"),
            (45, "Severe"),
            (54.99, "Severe"),
            (55, "No Travel"),
        )
        for value, expected in cases:
            with self.subTest(wind_mph=value):
                self.assertEqual(classify_wind(value, 0), expected)

    def test_rain_thresholds_and_boundaries(self):
        cases = (
            (0.0999, "Low"),
            (0.10, "Moderate"),
            (0.2499, "Moderate"),
            (0.25, "High"),
            (0.4999, "High"),
            (0.50, "Severe"),
            (1.00, "Severe"),
            (1.0001, "No Travel"),
        )
        for value, expected in cases:
            with self.subTest(rain_in_per_hour=value):
                self.assertEqual(classify_rain(value), expected)

    def test_snow_thresholds_and_boundaries(self):
        cases = (
            (0.4999, "Low"),
            (0.5, "Moderate"),
            (0.9999, "Moderate"),
            (1.0, "High"),
            (1.9999, "High"),
            (2.0, "Severe"),
            (3.0, "Severe"),
            (3.0001, "No Travel"),
        )
        for value, expected in cases:
            with self.subTest(snow_in_per_hour=value):
                self.assertEqual(classify_snow(value), expected)

    def test_wind_load_overrides_at_weight_boundaries(self):
        self.assertEqual(classify_wind(55, 0), "No Travel")
        self.assertEqual(classify_wind(45, 30_000), "Severe")
        self.assertEqual(classify_wind(45, 30_000.01), "No Travel")
        self.assertEqual(classify_wind(35, 40_000), "High")
        self.assertEqual(classify_wind(35, 40_000.01), "Severe")


class RiskCalculationApiTests(APITestCase):
    def post_calculation(self, data):
        return self.client.post(
            "/api/risk/calculate/",
            data,
            format="json",
        )

    def test_phase_three_and_four_structures_are_accepted(self):
        route_checkpoint = checkpoint("checkpoint-1", 1, 10)
        weather_checkpoint = weather("checkpoint-1", 1)

        response = self.post_calculation(
            risk_request([route_checkpoint], [weather_checkpoint], total_miles=10)
        )

        self.assertEqual(response.status_code, 200)
        result = response.json()["data"]
        self.assertEqual(result["route_id"], "route-1")
        self.assertEqual(result["checkpoints"][0]["checkpoint_id"], "checkpoint-1")
        self.assertEqual(result["checkpoints"][0]["weather_source"], "open-meteo")

    def test_checkpoint_risk_uses_the_highest_condition(self):
        route_checkpoint = checkpoint("checkpoint-1", 1, 10)
        weather_checkpoint = weather(
            "checkpoint-1",
            1,
            wind=25,
            rain=0.25,
            snow=2.0,
        )
        response = self.post_calculation(
            risk_request(
                [route_checkpoint],
                [weather_checkpoint],
                total_miles=10,
            )
        )
        result = response.json()["data"]["checkpoints"][0]

        self.assertEqual(result["wind_risk"], "Moderate")
        self.assertEqual(result["rain_risk"], "High")
        self.assertEqual(result["snow_risk"], "Severe")
        self.assertEqual(result["risk_level"], "Severe")
        self.assertEqual(result["risk_score"], 4)

    def test_wind_load_override_is_applied_without_changing_other_conditions(self):
        route_checkpoint = checkpoint("checkpoint-1", 1, 10)
        weather_checkpoint = weather(
            "checkpoint-1",
            1,
            wind=45,
            rain=0.1,
            snow=0,
        )
        response = self.post_calculation(
            risk_request(
                [route_checkpoint],
                [weather_checkpoint],
                total_miles=10,
                load_weight=30_001,
            )
        )
        result = response.json()["data"]["checkpoints"][0]

        self.assertEqual(result["wind_risk"], "No Travel")
        self.assertEqual(result["rain_risk"], "Moderate")
        self.assertEqual(result["snow_risk"], "Low")
        self.assertEqual(result["risk_level"], "No Travel")

    def test_unavailable_weather_is_not_classified_or_scored_as_safe(self):
        route_checkpoint = checkpoint("checkpoint-1", 1, 10)
        weather_checkpoint = weather(
            "checkpoint-1",
            1,
            status="unavailable",
            wind=None,
            rain=None,
            snow=None,
            error="forecast_unavailable",
        )
        response = self.post_calculation(
            risk_request(
                [route_checkpoint],
                [weather_checkpoint],
                total_miles=10,
            )
        )
        data = response.json()["data"]
        result = data["checkpoints"][0]

        self.assertEqual(result["risk_level"], "unavailable")
        self.assertIsNone(result["risk_score"])
        self.assertIsNone(result["wind_risk"])
        self.assertEqual(result["weather_status"], "unavailable")
        self.assertEqual(result["weather_error"], "forecast_unavailable")
        self.assertEqual(data["risk_summary"]["unavailable_miles"], 10)
        self.assertIsNone(data["risk_summary"]["average_risk_score"])

    def test_distance_is_allocated_using_next_checkpoint_and_final_remainder(self):
        checkpoints = [
            checkpoint("checkpoint-1", 1, 10),
            checkpoint("checkpoint-2", 2, 20),
            checkpoint("checkpoint-3", 3, 30),
        ]
        weather_data = [
            weather("checkpoint-1", 1, wind=10),
            weather("checkpoint-2", 2, wind=35),
            weather(
                "checkpoint-3",
                3,
                status="unavailable",
                wind=None,
                rain=None,
                snow=None,
                error="forecast_unavailable",
            ),
        ]

        response = self.post_calculation(
            risk_request(checkpoints, weather_data, total_miles=35)
        )
        data = response.json()["data"]

        self.assertEqual(
            [item["represented_distance_miles"] for item in data["checkpoints"]],
            [20, 10, 5],
        )
        summary = data["risk_summary"]
        self.assertEqual(summary["low_miles"], 20)
        self.assertEqual(summary["high_miles"], 10)
        self.assertEqual(summary["unavailable_miles"], 5)
        self.assertEqual(summary["total_route_miles"], 35)

    def test_final_checkpoint_gets_remaining_distance(self):
        checkpoints = [
            checkpoint("checkpoint-1", 1, 10),
            checkpoint("checkpoint-2", 2, 20),
        ]
        weather_data = [
            weather("checkpoint-1", 1),
            weather("checkpoint-2", 2, wind=55),
        ]
        response = self.post_calculation(
            risk_request(checkpoints, weather_data, total_miles=35)
        )
        data = response.json()["data"]

        self.assertEqual(
            [item["represented_distance_miles"] for item in data["checkpoints"]],
            [20, 15],
        )
        self.assertEqual(data["risk_summary"]["low_miles"], 20)
        self.assertEqual(data["risk_summary"]["no_travel_miles"], 15)

    def test_risk_average_is_distance_weighted_and_excludes_unavailable(self):
        checkpoints = [
            checkpoint("checkpoint-1", 1, 10),
            checkpoint("checkpoint-2", 2, 20),
            checkpoint("checkpoint-3", 3, 30),
        ]
        weather_data = [
            weather("checkpoint-1", 1, wind=10),
            weather("checkpoint-2", 2, wind=35),
            weather(
                "checkpoint-3",
                3,
                status="unavailable",
                wind=None,
                rain=None,
                snow=None,
                error="forecast_unavailable",
            ),
        ]
        response = self.post_calculation(
            risk_request(checkpoints, weather_data, total_miles=35)
        )

        self.assertEqual(
            response.json()["data"]["risk_summary"]["average_risk_score"],
            1.67,
        )

    def test_rounding_adjustment_keeps_distance_buckets_equal_to_route_total(self):
        checkpoints = [
            checkpoint("checkpoint-1", 1, 0.001),
            checkpoint("checkpoint-2", 2, 0.006),
            checkpoint("checkpoint-3", 3, 0.012),
        ]
        weather_data = [
            weather("checkpoint-1", 1, wind=0),
            weather("checkpoint-2", 2, wind=35),
            weather(
                "checkpoint-3",
                3,
                status="unavailable",
                wind=None,
                rain=None,
                snow=None,
                error="forecast_unavailable",
            ),
        ]
        response = self.post_calculation(
            risk_request(checkpoints, weather_data, total_miles=0.018)
        )
        summary = response.json()["data"]["risk_summary"]
        bucket_fields = (
            "low_miles",
            "moderate_miles",
            "high_miles",
            "severe_miles",
            "no_travel_miles",
            "unavailable_miles",
        )

        self.assertEqual(sum(summary[field] for field in bucket_fields), 0.02)
        self.assertEqual(summary["total_route_miles"], 0.02)

    def test_single_checkpoint_represents_the_entire_route(self):
        response = self.post_calculation(
            risk_request(
                [checkpoint("checkpoint-1", 1, 10)],
                [weather("checkpoint-1", 1)],
                total_miles=35,
            )
        )

        self.assertEqual(
            response.json()["data"]["checkpoints"][0]["represented_distance_miles"],
            35,
        )
        self.assertEqual(response.json()["data"]["risk_summary"]["low_miles"], 35)

    def test_invalid_load_weight_is_rejected(self):
        data = risk_request(
            [checkpoint("checkpoint-1", 1, 10)],
            [weather("checkpoint-1", 1)],
            total_miles=10,
            load_weight=-1,
        )

        response = self.post_calculation(data)

        self.assertEqual(response.status_code, 400)
        self.assertIn("load_weight_lb", response.json()["error"]["details"])

    def test_invalid_sampling_interval_is_rejected(self):
        data = risk_request(
            [checkpoint("checkpoint-1", 1, 10)],
            [weather("checkpoint-1", 1)],
            total_miles=10,
            interval=15,
        )

        response = self.post_calculation(data)

        self.assertEqual(response.status_code, 400)
        self.assertIn(
            "sampling_interval_miles",
            response.json()["error"]["details"],
        )

    def test_empty_checkpoints_and_malformed_weather_are_rejected(self):
        empty_response = self.post_calculation(
            risk_request([], [], total_miles=10)
        )
        self.assertEqual(empty_response.status_code, 400)

        malformed_data = risk_request(
            [checkpoint("checkpoint-1", 1, 10)],
            [weather("different-checkpoint", 1)],
            total_miles=10,
        )
        malformed_response = self.post_calculation(malformed_data)

        self.assertEqual(malformed_response.status_code, 400)
        self.assertIn("weather", malformed_response.json()["error"]["details"])

    def test_checkpoint_weather_sequence_mismatch_is_rejected(self):
        response = self.post_calculation(
            risk_request(
                [checkpoint("checkpoint-1", 1, 10)],
                [weather("checkpoint-1", 2)],
                total_miles=10,
            )
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("weather", response.json()["error"]["details"])


class RouteRecommendationApiTests(APITestCase):
    def post_recommendation(self, routes, risk_summaries):
        return self.client.post(
            "/api/routes/recommend/",
            {"routes": routes, "risk_summaries": risk_summaries},
            format="json",
        )

    def test_fewer_severe_miles_takes_priority_over_other_metrics(self):
        routes = [
            route_alternative("route-a", duration_seconds=18_000),
            route_alternative("route-b", duration_seconds=21_600),
        ]
        risks = [
            recommendation_risk(
                "route-a",
                severe_miles=5,
                high_miles=10,
                average_risk_score=2.5,
            ),
            recommendation_risk(
                "route-b",
                severe_miles=3,
                high_miles=20,
                average_risk_score=3.0,
            ),
        ]

        response = self.post_recommendation(routes, risks)

        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        self.assertEqual(data["recommended_route_id"], "route-b")
        self.assertIn("lower Severe miles", data["recommendation_reason"])
        self.assertEqual(
            [item["route_id"] for item in data["route_comparison"]],
            ["route-b", "route-a"],
        )
        self.assertEqual(
            data["route_comparison"][0]["route_summary"],
            routes[1]["summary"],
        )
        self.assertEqual(
            data["route_comparison"][0]["risk_summary"],
            risks[1]["risk_summary"],
        )

    def test_high_miles_break_tie_after_severe_miles(self):
        routes = [route_alternative("route-a"), route_alternative("route-b")]
        risks = [
            recommendation_risk("route-a", severe_miles=5, high_miles=10),
            recommendation_risk(
                "route-b",
                severe_miles=5,
                high_miles=5,
                average_risk_score=4,
            ),
        ]

        response = self.post_recommendation(routes, risks)

        self.assertEqual(response.json()["data"]["recommended_route_id"], "route-b")
        self.assertIn("lower High miles", response.json()["data"]["recommendation_reason"])

    def test_average_risk_breaks_severe_and_high_tie(self):
        routes = [route_alternative("route-a"), route_alternative("route-b")]
        risks = [
            recommendation_risk(
                "route-a",
                severe_miles=5,
                high_miles=5,
                average_risk_score=3,
            ),
            recommendation_risk(
                "route-b",
                severe_miles=5,
                high_miles=5,
                average_risk_score=2.5,
            ),
        ]

        response = self.post_recommendation(routes, risks)

        self.assertEqual(response.json()["data"]["recommended_route_id"], "route-b")
        self.assertIn(
            "lower average risk score",
            response.json()["data"]["recommendation_reason"],
        )

    def test_duration_breaks_tie_after_risk_metrics(self):
        routes = [
            route_alternative("route-a", duration_seconds=21_600),
            route_alternative("route-b", duration_seconds=18_000),
        ]
        risks = [
            recommendation_risk(
                "route-a",
                severe_miles=1,
                high_miles=2,
                average_risk_score=2.2,
            ),
            recommendation_risk(
                "route-b",
                severe_miles=1,
                high_miles=2,
                average_risk_score=2.2,
            ),
        ]

        response = self.post_recommendation(routes, risks)

        self.assertEqual(response.json()["data"]["recommended_route_id"], "route-b")
        self.assertIn("lower travel time", response.json()["data"]["recommendation_reason"])

    def test_complete_tie_uses_original_route_order(self):
        routes = [route_alternative("route-a"), route_alternative("route-b")]
        risks = [
            recommendation_risk("route-b"),
            recommendation_risk("route-a"),
        ]

        response = self.post_recommendation(routes, risks)
        data = response.json()["data"]

        self.assertEqual(data["recommended_route_id"], "route-a")
        self.assertEqual(
            [item["rank"] for item in data["route_comparison"]],
            [1, 2],
        )
        self.assertIn("original alternative order", data["recommendation_reason"])

    def test_no_travel_route_loses_to_complete_safe_route(self):
        routes = [route_alternative("dangerous"), route_alternative("safe")]
        risks = [
            recommendation_risk("dangerous", no_travel_miles=2),
            recommendation_risk("safe"),
        ]

        response = self.post_recommendation(routes, risks)
        data = response.json()["data"]

        self.assertEqual(data["recommended_route_id"], "safe")
        self.assertEqual(data["route_comparison"][1]["route_id"], "dangerous")
        self.assertEqual(
            data["route_comparison"][1]["eligibility_status"],
            "ineligible_no_travel",
        )
        self.assertIsNone(data["route_comparison"][1]["rank"])

    def test_all_routes_with_no_travel_produce_no_safe_recommendation(self):
        routes = [route_alternative("route-a"), route_alternative("route-b")]
        risks = [
            recommendation_risk("route-a", no_travel_miles=5),
            recommendation_risk(
                "route-b",
                no_travel_miles=5,
                unavailable_miles=5,
            ),
        ]

        response = self.post_recommendation(routes, risks)
        data = response.json()["data"]

        self.assertIsNone(data["recommended_route_id"])
        self.assertEqual(data["recommendation_status"], "no_safe_route")
        self.assertIn("Every route contains No Travel", data["recommendation_reason"])
        self.assertTrue(all(item["rank"] is None for item in data["route_comparison"]))

    def test_unavailable_weather_route_is_not_labelled_safe(self):
        routes = [route_alternative("safe"), route_alternative("incomplete")]
        risks = [
            recommendation_risk("safe"),
            recommendation_risk("incomplete", unavailable_miles=5),
        ]

        response = self.post_recommendation(routes, risks)
        data = response.json()["data"]
        incomplete = next(
            item
            for item in data["route_comparison"]
            if item["route_id"] == "incomplete"
        )

        self.assertEqual(data["recommended_route_id"], "safe")
        self.assertEqual(
            incomplete["eligibility_status"],
            "ineligible_incomplete_weather",
        )
        self.assertIn("cannot be confirmed", incomplete["eligibility_explanation"])

    def test_no_complete_weather_coverage_has_no_definitive_recommendation(self):
        routes = [route_alternative("route-a"), route_alternative("route-b")]
        risks = [
            recommendation_risk(
                "route-a",
                unavailable_miles=100,
                average_risk_score=None,
            ),
            recommendation_risk(
                "route-b",
                unavailable_miles=100,
                average_risk_score=None,
            ),
        ]

        response = self.post_recommendation(routes, risks)
        data = response.json()["data"]

        self.assertIsNone(data["recommended_route_id"])
        self.assertEqual(
            data["recommendation_status"],
            "no_complete_weather_coverage",
        )

    def test_safe_route_is_selected_when_other_routes_are_unsafe(self):
        routes = [
            route_alternative("no-travel"),
            route_alternative("incomplete"),
            route_alternative("safe"),
        ]
        risks = [
            recommendation_risk("no-travel", no_travel_miles=1),
            recommendation_risk("incomplete", unavailable_miles=1),
            recommendation_risk("safe", severe_miles=2),
        ]

        response = self.post_recommendation(routes, risks)

        self.assertEqual(response.json()["data"]["recommended_route_id"], "safe")

    def test_missing_risk_summaries_are_rejected(self):
        response = self.post_recommendation(
            [route_alternative("route-a"), route_alternative("route-b")],
            [recommendation_risk("route-a")],
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("risk_summaries", response.json()["error"]["details"])

    def test_duplicate_route_ids_are_rejected(self):
        response = self.post_recommendation(
            [route_alternative("route-a"), route_alternative("route-a")],
            [recommendation_risk("route-a")],
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("routes", response.json()["error"]["details"])

    def test_mismatched_route_and_risk_ids_are_rejected(self):
        response = self.post_recommendation(
            [route_alternative("route-a")],
            [recommendation_risk("route-b")],
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("risk_summaries", response.json()["error"]["details"])

    def test_invalid_duration_and_risk_values_are_rejected(self):
        invalid_duration = route_alternative("route-a", duration_seconds=0)
        response = self.post_recommendation(
            [invalid_duration],
            [recommendation_risk("route-a")],
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("routes", response.json()["error"]["details"])

        invalid_risk = recommendation_risk("route-a")
        invalid_risk["risk_summary"]["severe_miles"] = -1
        response = self.post_recommendation(
            [route_alternative("route-a")],
            [invalid_risk],
        )
        self.assertEqual(response.status_code, 400)

        invalid_average = recommendation_risk("route-a", average_risk_score=6)
        response = self.post_recommendation(
            [route_alternative("route-a")],
            [invalid_average],
        )
        self.assertEqual(response.status_code, 400)

    def test_empty_route_list_is_rejected(self):
        response = self.post_recommendation([], [])

        self.assertEqual(response.status_code, 400)
        self.assertIn("routes", response.json()["error"]["details"])

