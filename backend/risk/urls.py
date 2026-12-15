from django.urls import path

from risk.views import calculate_risk

urlpatterns = [
    path("calculate/", calculate_risk, name="calculate-risk"),
]
