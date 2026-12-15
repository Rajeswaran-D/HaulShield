from rest_framework.decorators import api_view
from rest_framework.response import Response

from risk.recommendation_serializers import (
    RouteRecommendationRequestSerializer,
    RouteRecommendationResponseSerializer,
)
from risk.recommendations import recommend_route


@api_view(["POST"])
def route_recommendation(request):
    serializer = RouteRecommendationRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(
            {
                "error": {
                    "code": "validation_error",
                    "message": "Route recommendation request is invalid.",
                    "details": serializer.errors,
                }
            },
            status=400,
        )

    result = recommend_route(serializer.validated_data)
    return Response({"data": RouteRecommendationResponseSerializer(result).data})
