from rest_framework.decorators import api_view
from rest_framework.response import Response

from risk.calculations import calculate_route_risk
from risk.serializers import (
    RiskCalculationDataSerializer,
    RiskCalculationRequestSerializer,
)


@api_view(["POST"])
def calculate_risk(request):
    serializer = RiskCalculationRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(
            {
                "error": {
                    "code": "validation_error",
                    "message": "Risk calculation request is invalid.",
                    "details": serializer.errors,
                }
            },
            status=400,
        )

    result = calculate_route_risk(serializer.validated_data)
    return Response({"data": RiskCalculationDataSerializer(result).data})
