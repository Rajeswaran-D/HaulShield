from decimal import Decimal

from rest_framework import serializers


RISK_DISTANCE_FIELDS = (
    "low_miles",
    "moderate_miles",
    "high_miles",
    "severe_miles",
    "no_travel_miles",
    "unavailable_miles",
)


class RouteAlternativeInputSerializer(serializers.Serializer):
    route_id = serializers.CharField(max_length=100)
    distance_miles = serializers.FloatField(min_value=0)
    duration_seconds = serializers.FloatField(min_value=0)
    summary = serializers.JSONField()

    def validate(self, attrs):
        if attrs["distance_miles"] <= 0:
            raise serializers.ValidationError(
                {"distance_miles": "Route distance must be greater than zero."}
            )
        if attrs["duration_seconds"] <= 0:
            raise serializers.ValidationError(
                {"duration_seconds": "Route duration must be greater than zero."}
            )
        return attrs


class RouteRiskSummaryInputSerializer(serializers.Serializer):
    low_miles = serializers.FloatField(min_value=0)
    moderate_miles = serializers.FloatField(min_value=0)
    high_miles = serializers.FloatField(min_value=0)
    severe_miles = serializers.FloatField(min_value=0)
    no_travel_miles = serializers.FloatField(min_value=0)
    unavailable_miles = serializers.FloatField(min_value=0)
    average_risk_score = serializers.FloatField(
        min_value=1,
        max_value=5,
        allow_null=True,
    )
    total_route_miles = serializers.FloatField(min_value=0)

    def validate(self, attrs):
        bucket_total = sum(
            (Decimal(str(attrs[field])) for field in RISK_DISTANCE_FIELDS),
            Decimal("0"),
        )
        total_route_miles = Decimal(str(attrs["total_route_miles"]))
        if total_route_miles <= 0:
            raise serializers.ValidationError(
                {"total_route_miles": "Total route distance must be greater than zero."}
            )
        if abs(bucket_total - total_route_miles) > Decimal("0.01"):
            raise serializers.ValidationError(
                "Risk distance buckets do not reconcile with total route miles."
            )
        if attrs["average_risk_score"] is None and Decimal(
            str(attrs["unavailable_miles"])
        ) != total_route_miles:
            raise serializers.ValidationError(
                "Average risk score is required when any weather is available."
            )
        return attrs


class RouteRiskInputSerializer(serializers.Serializer):
    route_id = serializers.CharField(max_length=100)
    risk_summary = RouteRiskSummaryInputSerializer()


class RouteRecommendationRequestSerializer(serializers.Serializer):
    routes = serializers.ListField(
        child=RouteAlternativeInputSerializer(),
        allow_empty=False,
        max_length=100,
    )
    risk_summaries = serializers.ListField(
        child=RouteRiskInputSerializer(),
        allow_empty=False,
        max_length=100,
    )

    def validate(self, attrs):
        routes = attrs["routes"]
        risk_summaries = attrs["risk_summaries"]
        route_ids = [route["route_id"] for route in routes]
        risk_ids = [item["route_id"] for item in risk_summaries]

        if len(set(route_ids)) != len(route_ids):
            raise serializers.ValidationError(
                {"routes": "Route IDs must be unique."}
            )
        if len(set(risk_ids)) != len(risk_ids):
            raise serializers.ValidationError(
                {"risk_summaries": "Risk summary route IDs must be unique."}
            )
        if set(route_ids) != set(risk_ids):
            raise serializers.ValidationError(
                {
                    "risk_summaries": (
                        "Provide exactly one risk summary for every route."
                    )
                }
            )

        risk_by_id = {item["route_id"]: item["risk_summary"] for item in risk_summaries}
        for route in routes:
            summary = risk_by_id[route["route_id"]]
            if (
                abs(summary["total_route_miles"] - route["distance_miles"]) > 0.01
            ):
                raise serializers.ValidationError(
                    {
                        "risk_summaries": (
                            f"Risk summary distance does not match route "
                            f"{route['route_id']}."
                        )
                    }
                )
        return attrs


class RouteComparisonSerializer(serializers.Serializer):
    route_id = serializers.CharField()
    distance_miles = serializers.FloatField()
    duration_seconds = serializers.FloatField()
    duration_minutes = serializers.FloatField()
    severe_miles = serializers.FloatField()
    high_miles = serializers.FloatField()
    no_travel_miles = serializers.FloatField()
    unavailable_miles = serializers.FloatField()
    average_risk_score = serializers.FloatField(allow_null=True)
    rank = serializers.IntegerField(allow_null=True)
    eligibility_status = serializers.CharField()
    eligibility_explanation = serializers.CharField()
    route_summary = serializers.JSONField()
    risk_summary = serializers.JSONField()


class RouteRecommendationResponseSerializer(serializers.Serializer):
    recommended_route_id = serializers.CharField(allow_null=True)
    recommendation_status = serializers.CharField()
    recommendation_reason = serializers.CharField()
    route_comparison = RouteComparisonSerializer(many=True)
