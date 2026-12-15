from django.urls import path

from routing.views import alternative_routes, checkpoints, geocode

urlpatterns = [
    path("geocode/", geocode, name="geocode"),
    path("alternatives/", alternative_routes, name="alternative-routes"),
    path("checkpoints/", checkpoints, name="checkpoints"),
]
