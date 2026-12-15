from django.urls import path

from routing.views import alternative_routes, geocode

urlpatterns = [
    path("geocode/", geocode, name="geocode"),
    path("alternatives/", alternative_routes, name="alternative-routes"),
]
