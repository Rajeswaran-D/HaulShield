from rest_framework import serializers


class GeocodeRequestSerializer(serializers.Serializer):
    location = serializers.CharField(max_length=255, trim_whitespace=True)


class CoordinateSerializer(serializers.Serializer):
    latitude = serializers.FloatField(min_value=-90, max_value=90)
    longitude = serializers.FloatField(min_value=-180, max_value=180)


class AlternativeRoutesRequestSerializer(serializers.Serializer):
    origin = CoordinateSerializer()
    destination = CoordinateSerializer()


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
