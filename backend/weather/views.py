from rest_framework.decorators import api_view
from rest_framework.response import Response

from weather.serializers import (
    CheckpointWeatherDataSerializer,
    CheckpointWeatherRequestSerializer,
)
from weather.services import get_checkpoint_weather


@api_view(["POST"])
def checkpoint_weather(request):
    serializer = CheckpointWeatherRequestSerializer(data=request.data)
    if not serializer.is_valid():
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

    results = get_checkpoint_weather(serializer.validated_data["checkpoints"])
    return Response(
        {
            "data": CheckpointWeatherDataSerializer(
                {"checkpoints": results}
            ).data
        }
    )
