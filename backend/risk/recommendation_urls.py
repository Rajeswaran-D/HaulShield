from django.urls import path

from risk.recommendation_views import route_recommendation

urlpatterns = [
    path("", route_recommendation, name="route-recommendation"),
]
