from datetime import datetime

from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import serializers


class TimezoneAwareDateTimeField(serializers.DateTimeField):
    def to_internal_value(self, value):
        if isinstance(value, datetime):
            parsed = value
        elif isinstance(value, str):
            try:
                parsed = parse_datetime(value)
            except ValueError:
                parsed = None
        else:
            parsed = None

        if parsed is not None:
            if timezone.is_naive(parsed):
                raise serializers.ValidationError(
                    "Datetime must include a timezone offset."
                )
            return parsed
        return super().to_internal_value(value)


class CheckpointWeatherInputSerializer(serializers.Serializer):
    checkpoint_id = serializers.CharField(max_length=100)
    sequence_number = serializers.IntegerField(min_value=1)
    latitude = serializers.FloatField(min_value=-90, max_value=90)
    longitude = serializers.FloatField(min_value=-180, max_value=180)
    estimated_arrival_datetime = TimezoneAwareDateTimeField()


class CheckpointWeatherRequestSerializer(serializers.Serializer):
    checkpoints = serializers.ListField(
        child=CheckpointWeatherInputSerializer(),
        allow_empty=False,
        max_length=300,
    )

    def validate_checkpoints(self, checkpoints):
        checkpoint_ids = [item["checkpoint_id"] for item in checkpoints]
        sequences = [item["sequence_number"] for item in checkpoints]
        if len(set(checkpoint_ids)) != len(checkpoint_ids):
            raise serializers.ValidationError("Checkpoint IDs must be unique.")
        if len(set(sequences)) != len(sequences):
            raise serializers.ValidationError(
                "Checkpoint sequence numbers must be unique."
            )
        return checkpoints


class CheckpointWeatherResponseSerializer(serializers.Serializer):
    checkpoint_id = serializers.CharField()
    sequence = serializers.IntegerField()
    latitude = serializers.FloatField()
    longitude = serializers.FloatField()
    estimated_arrival = serializers.CharField()
    forecast_timestamp = serializers.CharField(allow_null=True)
    wind_mph = serializers.FloatField(allow_null=True)
    rain_in_per_hour = serializers.FloatField(allow_null=True)
    snow_in_per_hour = serializers.FloatField(allow_null=True)
    weather_status = serializers.ChoiceField(choices=("available", "unavailable"))
    weather_source = serializers.CharField()
    weather_error = serializers.CharField(allow_null=True)


class CheckpointWeatherDataSerializer(serializers.Serializer):
    checkpoints = CheckpointWeatherResponseSerializer(many=True)
