import math
from datetime import timezone as datetime_timezone

from rest_framework import serializers

from routing.serializers import TimezoneAwareDateTimeField


class RouteRiskInfoSerializer(serializers.Serializer):
    route_id = serializers.CharField(max_length=100)
    distance_miles = serializers.FloatField(min_value=0)

    def validate_distance_miles(self, value):
        if not math.isfinite(value) or value <= 0:
            raise serializers.ValidationError("Must be greater than zero.")
        return value


class RiskCheckpointInputSerializer(serializers.Serializer):
    checkpoint_id = serializers.CharField(max_length=100)
    sequence_number = serializers.IntegerField(min_value=1)
    cumulative_distance_miles = serializers.FloatField(min_value=0)
    latitude = serializers.FloatField(min_value=-90, max_value=90)
    longitude = serializers.FloatField(min_value=-180, max_value=180)
    estimated_arrival_datetime = TimezoneAwareDateTimeField()


class RiskWeatherCheckpointInputSerializer(serializers.Serializer):
    checkpoint_id = serializers.CharField(max_length=100)
    sequence = serializers.IntegerField(min_value=1)
    latitude = serializers.FloatField(min_value=-90, max_value=90)
    longitude = serializers.FloatField(min_value=-180, max_value=180)
    estimated_arrival = TimezoneAwareDateTimeField()
    forecast_timestamp = serializers.CharField(allow_null=True)
    wind_mph = serializers.FloatField(min_value=0, allow_null=True)
    rain_in_per_hour = serializers.FloatField(min_value=0, allow_null=True)
    snow_in_per_hour = serializers.FloatField(min_value=0, allow_null=True)
    weather_status = serializers.ChoiceField(choices=("available", "unavailable"))
    weather_source = serializers.CharField(max_length=100)
    weather_error = serializers.CharField(allow_null=True)

    def validate(self, attrs):
        if attrs["weather_status"] == "available":
            if attrs["forecast_timestamp"] is None:
                raise serializers.ValidationError(
                    "Available weather must include its forecast timestamp."
                )
            if any(
                attrs[field] is None
                for field in (
                    "wind_mph",
                    "rain_in_per_hour",
                    "snow_in_per_hour",
                )
            ):
                raise serializers.ValidationError(
                    "Available weather must contain wind, rain, and snow values."
                )
        return attrs


class RiskWeatherInputSerializer(serializers.Serializer):
    checkpoints = serializers.ListField(
        child=RiskWeatherCheckpointInputSerializer(),
        allow_empty=False,
        max_length=300,
    )


class RiskCalculationRequestSerializer(serializers.Serializer):
    route = RouteRiskInfoSerializer()
    checkpoints = serializers.ListField(
        child=RiskCheckpointInputSerializer(),
        allow_empty=False,
        max_length=300,
    )
    weather = RiskWeatherInputSerializer()
    load_weight_lb = serializers.FloatField(min_value=0)
    sampling_interval_miles = serializers.FloatField()

    def validate_load_weight_lb(self, value):
        if not math.isfinite(value) or value < 0:
            raise serializers.ValidationError("Load weight must be non-negative.")
        return value

    def validate_sampling_interval_miles(self, value):
        if value not in (10, 25, 50):
            raise serializers.ValidationError("Choose 10, 25, or 50 miles.")
        return value

    def validate(self, attrs):
        checkpoints = attrs["checkpoints"]
        weather_checkpoints = attrs["weather"]["checkpoints"]
        checkpoint_ids = [item["checkpoint_id"] for item in checkpoints]
        weather_ids = [item["checkpoint_id"] for item in weather_checkpoints]
        sequences = [item["sequence_number"] for item in checkpoints]
        cumulative_distances = [
            item["cumulative_distance_miles"] for item in checkpoints
        ]

        if len(set(checkpoint_ids)) != len(checkpoint_ids):
            raise serializers.ValidationError(
                {"checkpoints": "Checkpoint IDs must be unique."}
            )
        if len(set(sequences)) != len(sequences) or any(
            current >= following for current, following in zip(sequences, sequences[1:])
        ):
            raise serializers.ValidationError(
                {"checkpoints": "Checkpoint sequence numbers must be increasing."}
            )
        if any(
            current >= following
            for current, following in zip(
                cumulative_distances, cumulative_distances[1:]
            )
        ):
            raise serializers.ValidationError(
                {"checkpoints": "Cumulative distances must be strictly increasing."}
            )
        if len(set(weather_ids)) != len(weather_ids):
            raise serializers.ValidationError(
                {"weather": "Weather checkpoint IDs must be unique."}
            )
        if set(checkpoint_ids) != set(weather_ids):
            raise serializers.ValidationError(
                {"weather": "Weather must contain exactly one entry per checkpoint."}
            )

        weather_by_id = {item["checkpoint_id"]: item for item in weather_checkpoints}
        for checkpoint in checkpoints:
            weather = weather_by_id[checkpoint["checkpoint_id"]]
            if weather["sequence"] != checkpoint["sequence_number"]:
                raise serializers.ValidationError(
                    {
                        "weather": (
                            f"Weather sequence does not match checkpoint "
                            f"{checkpoint['checkpoint_id']}."
                        )
                    }
                )
            if (
                abs(weather["latitude"] - checkpoint["latitude"]) > 1e-6
                or abs(weather["longitude"] - checkpoint["longitude"]) > 1e-6
            ):
                raise serializers.ValidationError(
                    {
                        "weather": (
                            f"Weather coordinates do not match checkpoint "
                            f"{checkpoint['checkpoint_id']}."
                        )
                    }
                )
            if (
                weather["estimated_arrival"].astimezone(datetime_timezone.utc)
                != checkpoint["estimated_arrival_datetime"].astimezone(
                    datetime_timezone.utc
                )
            ):
                raise serializers.ValidationError(
                    {
                        "weather": (
                            f"Weather arrival does not match checkpoint "
                            f"{checkpoint['checkpoint_id']}."
                        )
                    }
                )

        total_route_miles = attrs["route"]["distance_miles"]
        if cumulative_distances[-1] > total_route_miles + 0.01:
            raise serializers.ValidationError(
                {
                    "checkpoints": (
                        "A checkpoint cumulative distance exceeds the route distance."
                    )
                }
            )
        return attrs


class CheckpointRiskResultSerializer(serializers.Serializer):
    checkpoint_id = serializers.CharField()
    sequence_number = serializers.IntegerField()
    cumulative_distance_miles = serializers.FloatField()
    represented_distance_miles = serializers.FloatField()
    latitude = serializers.FloatField()
    longitude = serializers.FloatField()
    estimated_arrival_datetime = serializers.CharField()
    forecast_timestamp = serializers.CharField(allow_null=True)
    wind_mph = serializers.FloatField(allow_null=True)
    rain_in_per_hour = serializers.FloatField(allow_null=True)
    snow_in_per_hour = serializers.FloatField(allow_null=True)
    weather_status = serializers.ChoiceField(choices=("available", "unavailable"))
    weather_source = serializers.CharField()
    weather_error = serializers.CharField(allow_null=True)
    wind_risk = serializers.CharField(allow_null=True)
    rain_risk = serializers.CharField(allow_null=True)
    snow_risk = serializers.CharField(allow_null=True)
    risk_level = serializers.CharField()
    risk_score = serializers.IntegerField(allow_null=True)


class RouteRiskSummarySerializer(serializers.Serializer):
    low_miles = serializers.FloatField()
    moderate_miles = serializers.FloatField()
    high_miles = serializers.FloatField()
    severe_miles = serializers.FloatField()
    no_travel_miles = serializers.FloatField()
    unavailable_miles = serializers.FloatField()
    average_risk_score = serializers.FloatField(allow_null=True)
    total_route_miles = serializers.FloatField()


class RiskCalculationDataSerializer(serializers.Serializer):
    route_id = serializers.CharField()
    load_weight_lb = serializers.FloatField()
    sampling_interval_miles = serializers.FloatField()
    checkpoints = CheckpointRiskResultSerializer(many=True)
    risk_summary = RouteRiskSummarySerializer()
