from decimal import Decimal, ROUND_HALF_UP
from typing import Any


PRIORITY_FIELDS = (
    ("severe_miles", "Severe miles"),
    ("high_miles", "High miles"),
    ("average_risk_score", "average risk score"),
    ("duration_seconds", "travel time"),
)


def _decimal(value: Any) -> Decimal:
    return Decimal(str(value))


def _eligibility(risk_summary: dict[str, Any]) -> tuple[bool, str, str]:
    has_no_travel = risk_summary["no_travel_miles"] > 0
    has_unavailable_weather = risk_summary["unavailable_miles"] > 0
    if has_no_travel and has_unavailable_weather:
        return (
            False,
            "ineligible_no_travel_and_incomplete_weather",
            "Contains No Travel miles and unavailable-weather miles.",
        )
    if has_no_travel:
        return False, "ineligible_no_travel", "Contains No Travel miles."
    if has_unavailable_weather:
        return (
            False,
            "ineligible_incomplete_weather",
            "Weather coverage is incomplete; safety cannot be confirmed.",
        )
    return True, "eligible", "Complete weather coverage and zero No Travel miles."


def _recommendation_reason(
    winner: dict[str, Any],
    runner_up: dict[str, Any] | None,
) -> str:
    if runner_up is None:
        return (
            f"Route {winner['route_id']} is the only route with complete weather "
            "coverage and zero No Travel miles."
        )

    for field, label in PRIORITY_FIELDS:
        winner_value = _decimal(winner[field])
        runner_up_value = _decimal(runner_up[field])
        if winner_value != runner_up_value:
            return (
                f"Route {winner['route_id']} ranks first with lower {label} "
                f"({winner_value} vs {runner_up_value})."
            )
    return (
        f"Risk and travel-time metrics tie; route {winner['route_id']} ranks first "
        "by original alternative order."
    )


def recommend_route(data: dict[str, Any]) -> dict[str, Any]:
    risk_by_id = {
        item["route_id"]: item["risk_summary"]
        for item in data["risk_summaries"]
    }
    eligible = []
    ineligible = []
    for original_index, route in enumerate(data["routes"]):
        risk_summary = risk_by_id[route["route_id"]]
        is_eligible, eligibility_status, explanation = _eligibility(risk_summary)
        comparison = {
            "route_id": route["route_id"],
            "distance_miles": route["distance_miles"],
            "duration_seconds": route["duration_seconds"],
            "duration_minutes": float(
                (_decimal(route["duration_seconds"]) / Decimal("60")).quantize(
                    Decimal("0.01"),
                    rounding=ROUND_HALF_UP,
                )
            ),
            "severe_miles": risk_summary["severe_miles"],
            "high_miles": risk_summary["high_miles"],
            "no_travel_miles": risk_summary["no_travel_miles"],
            "unavailable_miles": risk_summary["unavailable_miles"],
            "average_risk_score": risk_summary["average_risk_score"],
            "rank": None,
            "eligibility_status": eligibility_status,
            "eligibility_explanation": explanation,
            "route_summary": route["summary"],
            "risk_summary": risk_summary,
            "_original_index": original_index,
        }
        (eligible if is_eligible else ineligible).append(comparison)

    eligible.sort(
        key=lambda route: (
            _decimal(route["severe_miles"]),
            _decimal(route["high_miles"]),
            _decimal(route["average_risk_score"]),
            _decimal(route["duration_seconds"]),
            route["_original_index"],
        )
    )
    for rank, route in enumerate(eligible, start=1):
        route["rank"] = rank
    comparison = eligible + ineligible
    for route in comparison:
        route.pop("_original_index")

    if eligible:
        winner = eligible[0]
        runner_up = eligible[1] if len(eligible) > 1 else None
        recommended_route_id = winner["route_id"]
        recommendation_status = "recommended"
        recommendation_reason = _recommendation_reason(winner, runner_up)
    else:
        recommended_route_id = None
        complete_coverage_routes = [
            item
            for item in data["risk_summaries"]
            if item["risk_summary"]["unavailable_miles"] == 0
        ]
        every_route_has_no_travel = all(
            risk_by_id[route["route_id"]]["no_travel_miles"] > 0
            for route in data["routes"]
        )
        if every_route_has_no_travel:
            recommendation_status = "no_safe_route"
            recommendation_reason = (
                "Every route contains No Travel miles; no safe recommendation is "
                "available."
            )
        elif complete_coverage_routes:
            recommendation_status = "no_safe_route"
            recommendation_reason = (
                "No route has both complete weather coverage and zero No Travel miles."
            )
        else:
            recommendation_status = "no_complete_weather_coverage"
            recommendation_reason = (
                "No route has complete weather coverage; a definitive safe "
                "recommendation is unavailable."
            )

    return {
        "recommended_route_id": recommended_route_id,
        "recommendation_status": recommendation_status,
        "recommendation_reason": recommendation_reason,
        "route_comparison": comparison,
    }
