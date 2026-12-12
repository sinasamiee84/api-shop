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
from drf_spectacular.utils import (
    extend_schema,
    OpenApiParameter,
    OpenApiResponse,
    OpenApiTypes,
    inline_serializer,
)
from rest_framework import serializers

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

    @extend_schema(
        tags=["پرداخت (Payments)"],
        summary="شروع فرآیند پرداخت سفارش",
        description="ارسال شناسه سفارش، ایجاد تراکنش اولیه و دریافت لینک هدایت به درگاه پرداخت زرین‌پال",
        request=InitiatePaymentSerializer,
        responses={
            201: inline_serializer(
                name="InitiatePaymentResponse",
                fields={
                    "payment_id": serializers.IntegerField(help_text="شناسه یکتای رکورد پرداخت"),
                    "authority": serializers.CharField(help_text="کد مرجع درگاه زرین‌پال"),
                    "payment_url": serializers.URLField(help_text="لینک مستقیم ورود به صفحه پرداخت"),
                },
            ),
            400: OpenApiResponse(description="خطای اعتبارسنجی (مانند نامعتبر بودن سفارش یا پرداخت مکرر)"),
            401: OpenApiResponse(description="احراز هویت نشده"),
            503: OpenApiResponse(description="عدم دسترسی موقت به وب‌سرویس درگاه پرداخت"),
        },
    )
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

    @extend_schema(
        tags=["پرداخت (Payments)"],
        summary="بازگشت از درگاه پرداخت (Callback)",
        description="تأیید خودکار تراکنش پس از بازگشت کاربر از صفحه درگاه زرین‌پال با پارامترهای Authority و Status",
        parameters=[
            OpenApiParameter(
                name="Authority",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                required=True,
                description="کد مرجع صادرشده توسط زرین‌پال",
            ),
            OpenApiParameter(
                name="Status",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                required=True,
                enum=["OK", "NOK"],
                description="وضعیت پرداخت ارسالی از سمت درگاه (OK یا NOK)",
            ),
        ],
        responses={
            200: inline_serializer(
                name="CallbackVerifyResponse",
                fields={
                    "status": serializers.CharField(help_text="وضعیت نهایی تراکنش (مثلاً success یا paid_needs_review)"),
                    "verification": serializers.CharField(required=False, help_text="در صورت لغو پرداخت توسط کاربر: skipped"),
                },
            ),
            400: OpenApiResponse(description="تراکنش نامعتبر یا پارامترهای ورودی اشتباه"),
            503: OpenApiResponse(description="عدم دسترسی موقت به سرویس وریفای درگاه"),
        },
    )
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

    @extend_schema(
        tags=["پرداخت (Payments)"],
        summary="مشاهده جزئیات یک تراکنش پرداخت",
        description="دریافت اطلاعات ثبت‌شده برای یک پرداخت بر اساس payment_id",
        parameters=[
            OpenApiParameter(
                name="payment_id",
                type=OpenApiTypes.INT,
                location=OpenApiParameter.PATH,
                description="شناسه یکتای پرداخت (Payment ID)",
            ),
        ],
        responses={
            200: PaymentDetailSerializer,
            401: OpenApiResponse(description="احراز هویت نشده"),
            404: OpenApiResponse(description="پرداختی با این شناسه برای کاربر یافت نشد"),
        },
    )
    def get(self, request, payment_id):
        payment = get_object_or_404(Payment, pk=payment_id, user=request.user)
        return Response(PaymentDetailSerializer(payment).data)
