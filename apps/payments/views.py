from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Payment
from .serializers import (
    InitiatePaymentSerializer,
    PaymentDetailSerializer,
    VerifyPaymentSerializer,
)
from .services import (
    PaymentGatewayUnavailable,
    PaymentVerificationUnavailable,
    initiate_order_payment,
    verify_order_payment,
)


class InitiatePaymentAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = InitiatePaymentSerializer(
            data=request.data,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)

        try:
            result = initiate_order_payment(
                order=serializer.validated_data["order_id"],
                user=request.user,
                callback_url=settings.ZARINPAL_CALLBACK_URL,
            )
        except PaymentGatewayUnavailable:
            return Response(
                {"detail": "درگاه پرداخت موقتاً در دسترس نیست."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except DjangoValidationError as exc:
            raise ValidationError({"detail": exc.messages}) from exc

        return Response(result, status=status.HTTP_201_CREATED)


@method_decorator(never_cache, name="dispatch")
class ZarinpalCallbackAPIView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    http_method_names = ["get", "options"]

    def get(self, request):
        serializer = VerifyPaymentSerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        if data["Status"] == "NOK":
            return Response({"verification": "skipped"})

        try:
            payment = verify_order_payment(
                authority=data["Authority"],
                status_from_gateway=data["Status"],
            )
        except PaymentVerificationUnavailable:
            return Response(
                {"detail": "تأیید پرداخت موقتاً در دسترس نیست."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except DjangoValidationError as exc:
            raise ValidationError({"detail": exc.messages}) from exc

        return Response({"status": payment.status})


class PaymentDetailAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, payment_id):
        payment = get_object_or_404(Payment, pk=payment_id, user=request.user)
        return Response(PaymentDetailSerializer(payment).data)
