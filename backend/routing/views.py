from rest_framework.decorators import api_view
from rest_framework.response import Response

from routing.serializers import (
    AlternativeRoutesRequestSerializer,
    AlternativeRoutesResponseSerializer,
    CheckpointRequestSerializer,
    CheckpointsResponseSerializer,
    GeocodeRequestSerializer,
    GeocodeResponseSerializer,
)
from routing.checkpoints import CheckpointCalculationError, generate_checkpoints
from routing.services import (
    RoutingProviderError,
    geocode_location,
    get_alternative_routes,
)


def _validation_error(serializer):
    return Response(
        {
            "error": {
                "code": "validation_error",
                "message": "Request validation failed.",
                "details": serializer.errors,
            }
        },
        status=400,
    )


def _provider_error(error):
    return Response(
        {"error": {"code": error.code, "message": error.message}},
        status=error.status_code,
    )


@api_view(["POST"])
def geocode(request):
    serializer = GeocodeRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return _validation_error(serializer)

    try:
        result = geocode_location(serializer.validated_data["location"])
    except RoutingProviderError as error:
        return _provider_error(error)

    return Response({"data": GeocodeResponseSerializer(result).data})


@api_view(["POST"])
def alternative_routes(request):
    serializer = AlternativeRoutesRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return _validation_error(serializer)

    try:
        routes = get_alternative_routes(
            serializer.validated_data["origin"],
            serializer.validated_data["destination"],
            serializer.validated_data.get("load_weight_lb"),
        )
    except RoutingProviderError as error:
        return _provider_error(error)

    response_serializer = AlternativeRoutesResponseSerializer({"routes": routes})
    return Response({"data": response_serializer.data})


@api_view(["POST"])
def checkpoints(request):
    serializer = CheckpointRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return _validation_error(serializer)

    validated_data = serializer.validated_data
    try:
        generated = generate_checkpoints(
            geometry=validated_data["geometry"],
            distance_meters=validated_data["distance_meters"],
            duration_seconds=validated_data["duration_seconds"],
            departure_datetime=validated_data["departure_datetime"],
            checkpoint_interval_miles=validated_data["checkpoint_interval_miles"],
        )
    except CheckpointCalculationError as error:
        return Response(
            {
                "error": {
                    "code": "validation_error",
                    "message": "Checkpoint request is invalid.",
                    "details": {error.field: [error.message]},
                }
            },
            status=400,
        )

    result = {
        "geometry": validated_data["geometry"],
        "eta_method": "distance_proportional",
        "checkpoints": generated,
    }
    return Response({"data": CheckpointsResponseSerializer(result).data})
