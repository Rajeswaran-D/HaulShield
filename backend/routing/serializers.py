from datetime import datetime

from django.utils import timezone
from django.utils.dateparse import parse_datetime
import math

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
                    "Departure datetime must include a timezone offset."
                )
            return parsed
        return super().to_internal_value(value)


class GeocodeRequestSerializer(serializers.Serializer):
    location = serializers.CharField(max_length=255, trim_whitespace=True)


class CoordinateSerializer(serializers.Serializer):
    latitude = serializers.FloatField(min_value=-90, max_value=90)
    longitude = serializers.FloatField(min_value=-180, max_value=180)


class AlternativeRoutesRequestSerializer(serializers.Serializer):
    origin = CoordinateSerializer()
    destination = CoordinateSerializer()
    load_weight_lb = serializers.FloatField(
        min_value=0,
        required=False,
        allow_null=True,
    )

    def validate_load_weight_lb(self, value):
        if value is not None and (not math.isfinite(value) or value < 0):
            raise serializers.ValidationError("Load weight must be non-negative.")
        return value


class GeocodeResponseSerializer(serializers.Serializer):
    latitude = serializers.FloatField()
    longitude = serializers.FloatField()
    display_name = serializers.CharField()


class RouteResponseSerializer(serializers.Serializer):
    route_id = serializers.CharField()
    geometry = serializers.JSONField()
    distance_meters = serializers.FloatField()
    distance_miles = serializers.FloatField()
    duration_seconds = serializers.FloatField()
    duration_minutes = serializers.FloatField()
    summary = serializers.JSONField()


class AlternativeRoutesResponseSerializer(serializers.Serializer):
    routes = RouteResponseSerializer(many=True)


class CheckpointRequestSerializer(serializers.Serializer):
    geometry = serializers.JSONField()
    distance_meters = serializers.FloatField(min_value=0)
    duration_seconds = serializers.FloatField(min_value=0)
    departure_datetime = TimezoneAwareDateTimeField()
    checkpoint_interval_miles = serializers.FloatField()

    def validate_distance_meters(self, value):
        if value <= 0:
            raise serializers.ValidationError("Must be greater than zero.")
        return value

    def validate_duration_seconds(self, value):
        if value <= 0:
            raise serializers.ValidationError("Must be greater than zero.")
        return value

    def validate_checkpoint_interval_miles(self, value):
        if value not in (10, 25, 50):
            raise serializers.ValidationError("Choose 10, 25, or 50 miles.")
        return value


class CheckpointResponseSerializer(serializers.Serializer):
    checkpoint_id = serializers.CharField()
    sequence_number = serializers.IntegerField()
    cumulative_distance_miles = serializers.FloatField()
    latitude = serializers.FloatField()
    longitude = serializers.FloatField()
    estimated_arrival_datetime = serializers.CharField()


class CheckpointsResponseSerializer(serializers.Serializer):
    geometry = serializers.JSONField()
    eta_method = serializers.CharField()
    checkpoints = CheckpointResponseSerializer(many=True)
