from rest_framework.decorators import api_view
from rest_framework.response import Response

from routing.serializers import (
    AlternativeRoutesRequestSerializer,
    AlternativeRoutesResponseSerializer,
    GeocodeRequestSerializer,
    GeocodeResponseSerializer,
)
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
        )
    except RoutingProviderError as error:
        return _provider_error(error)

    response_serializer = AlternativeRoutesResponseSerializer({"routes": routes})
    return Response({"data": response_serializer.data})
