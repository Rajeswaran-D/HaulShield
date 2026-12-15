from django.urls import path

from weather.views import checkpoint_weather

urlpatterns = [
    path("checkpoints/", checkpoint_weather, name="checkpoint-weather"),
]
