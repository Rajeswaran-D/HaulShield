from django.urls import include, path
from rest_framework.decorators import api_view
from rest_framework.response import Response


@api_view(["GET"])
def health_check(request):
    return Response({"status": "ok"})


urlpatterns = [
    path("api/health/", health_check, name="health-check"),
    path(
        "api/routes/recommend/",
        include("risk.recommendation_urls"),
    ),
    path("api/routes/", include("routing.urls")),
    path("api/routing/", include("routing.urls")),
    path("api/weather/", include("weather.urls")),
    path("api/risk/", include("risk.urls")),
]
