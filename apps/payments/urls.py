# apps/payments/urls.py
from django.urls import path
from .views import (
    InitiatePaymentAPIView,
    PaymentDetailAPIView,
    ZarinpalCallbackAPIView,
)

app_name = "payments"

urlpatterns = [
    path("initiate/", InitiatePaymentAPIView.as_view(), name="initiate"),
    path("callback/", ZarinpalCallbackAPIView.as_view(), name="callback"),
    path("<int:payment_id>/", PaymentDetailAPIView.as_view(), name="detail"),
]
