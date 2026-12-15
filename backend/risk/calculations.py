from decimal import Decimal, ROUND_HALF_UP
from typing import Any


RISK_SCORES = {
    "Low": 1,
    "Moderate": 2,
    "High": 3,
    "Severe": 4,
    "No Travel": 5,
}
RISK_BUCKETS = {
    "Low": "low_miles",
    "Moderate": "moderate_miles",
    "High": "high_miles",
    "Severe": "severe_miles",
    "No Travel": "no_travel_miles",
    "unavailable": "unavailable_miles",
}
CENT_MILE = Decimal("0.01")


def classify_wind(wind_mph: float, load_weight_lb: float) -> str:
    if wind_mph >= 55:
        return "No Travel"
    if 45 <= wind_mph < 55:
        return "No Travel" if load_weight_lb > 30_000 else "Severe"
    if 35 <= wind_mph < 45:
        return "Severe" if load_weight_lb > 40_000 else "High"
    if wind_mph >= 25:
        return "Moderate"
    return "Low"


def classify_rain(rain_in_per_hour: float) -> str:
    if rain_in_per_hour > 1.0:
        return "No Travel"
    if rain_in_per_hour >= 0.5:
        return "Severe"
    if rain_in_per_hour >= 0.25:
        return "High"
    if rain_in_per_hour >= 0.10:
        return "Moderate"
    return "Low"


def classify_snow(snow_in_per_hour: float) -> str:
    if snow_in_per_hour > 3.0:
        return "No Travel"
    if snow_in_per_hour >= 2.0:
        return "Severe"
    if snow_in_per_hour >= 1.0:
        return "High"
    if snow_in_per_hour >= 0.5:
        return "Moderate"
    return "Low"


def _allocate_checkpoint_distances(
    checkpoints: list[dict[str, Any]],
    total_route_miles: Decimal,
) -> list[Decimal]:
    cumulative = [
        min(
            Decimal(str(checkpoint["cumulative_distance_miles"])),
            total_route_miles,
        )
        for checkpoint in checkpoints
    ]
    if len(cumulative) == 1:
        return [total_route_miles]

    represented = [cumulative[1]]
    represented.extend(
        cumulative[index + 1] - cumulative[index]
        for index in range(1, len(cumulative) - 1)
    )
    represented.append(max(Decimal("0"), total_route_miles - cumulative[-1]))
    return represented


def _rounded_bucket_totals(
    raw_totals: dict[str, Decimal],
    total_route_miles: Decimal,
) -> dict[str, float]:
    rounded = {
        bucket: value.quantize(CENT_MILE, rounding=ROUND_HALF_UP)
        for bucket, value in raw_totals.items()
    }
    rounded_total = total_route_miles.quantize(CENT_MILE, rounding=ROUND_HALF_UP)
    adjustment = rounded_total - sum(rounded.values(), Decimal("0"))
    if adjustment:
        largest_bucket = max(raw_totals, key=raw_totals.get)
        rounded[largest_bucket] += adjustment
    return {bucket: float(value) for bucket, value in rounded.items()}


def calculate_route_risk(data: dict[str, Any]) -> dict[str, Any]:
    route = data["route"]
    checkpoints = data["checkpoints"]
    weather_by_id = {
        item["checkpoint_id"]: item for item in data["weather"]["checkpoints"]
    }
    total_route_miles = Decimal(str(route["distance_miles"]))
    represented_distances = _allocate_checkpoint_distances(
        checkpoints,
        total_route_miles,
    )
    raw_totals = {bucket: Decimal("0") for bucket in RISK_BUCKETS.values()}
    available_distance = Decimal("0")
    weighted_risk_score = Decimal("0")
    results = []

    for checkpoint, represented_distance in zip(
        checkpoints, represented_distances
    ):
        weather = weather_by_id[checkpoint["checkpoint_id"]]
        if weather["weather_status"] == "available":
            wind_risk = classify_wind(weather["wind_mph"], data["load_weight_lb"])
            rain_risk = classify_rain(weather["rain_in_per_hour"])
            snow_risk = classify_snow(weather["snow_in_per_hour"])
            risk_level = max(
                (wind_risk, rain_risk, snow_risk),
                key=RISK_SCORES.__getitem__,
            )
            risk_score = RISK_SCORES[risk_level]
            category = risk_level
            available_distance += represented_distance
            weighted_risk_score += represented_distance * risk_score
        else:
            wind_risk = rain_risk = snow_risk = None
            risk_level = "unavailable"
            risk_score = None
            category = "unavailable"

        raw_totals[RISK_BUCKETS[category]] += represented_distance
        results.append(
            {
                "checkpoint_id": checkpoint["checkpoint_id"],
                "sequence_number": checkpoint["sequence_number"],
                "cumulative_distance_miles": checkpoint[
                    "cumulative_distance_miles"
                ],
                "represented_distance_miles": float(
                    represented_distance.quantize(
                        Decimal("0.0001"),
                        rounding=ROUND_HALF_UP,
                    )
                ),
                "latitude": checkpoint["latitude"],
                "longitude": checkpoint["longitude"],
                "estimated_arrival_datetime": checkpoint[
                    "estimated_arrival_datetime"
                ].isoformat(),
                "forecast_timestamp": weather["forecast_timestamp"],
                "wind_mph": weather["wind_mph"],
                "rain_in_per_hour": weather["rain_in_per_hour"],
                "snow_in_per_hour": weather["snow_in_per_hour"],
                "weather_status": weather["weather_status"],
                "weather_source": weather["weather_source"],
                "weather_error": weather["weather_error"],
                "wind_risk": wind_risk,
                "rain_risk": rain_risk,
                "snow_risk": snow_risk,
                "risk_level": risk_level,
                "risk_score": risk_score,
            }
        )

    average_risk_score = None
    if available_distance:
        average_risk_score = float(
            (weighted_risk_score / available_distance).quantize(
                Decimal("0.01"),
                rounding=ROUND_HALF_UP,
            )
        )

    bucket_totals = _rounded_bucket_totals(raw_totals, total_route_miles)
    summary = {
        **bucket_totals,
        "average_risk_score": average_risk_score,
        "total_route_miles": float(
            total_route_miles.quantize(CENT_MILE, rounding=ROUND_HALF_UP)
        ),
    }
    return {
        "route_id": route["route_id"],
        "load_weight_lb": data["load_weight_lb"],
        "sampling_interval_miles": data["sampling_interval_miles"],
        "checkpoints": results,
        "risk_summary": summary,
    }
