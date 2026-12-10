from decimal import Decimal

import requests
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.carts.models import Order
from .models import Payment


class PaymentGatewayUnavailable(Exception):
    pass


class PaymentVerificationUnavailable(PaymentGatewayUnavailable):
    pass


def _gateway_base_url():
    if getattr(settings, "ZARINPAL_SANDBOX", True):
        return "https://sandbox.zarinpal.com"
    return "https://payment.zarinpal.com"


def _amount_in_rial(final_price):
    unit = settings.ORDER_PRICE_UNIT
    if unit not in ("IRT", "IRR"):
        raise ImproperlyConfigured("ORDER_PRICE_UNIT must be IRT or IRR.")

    amount = Decimal(final_price)
    if unit == "IRT":
        amount *= 10

    if not amount.is_finite() or amount <= 0 or amount != amount.to_integral_value():
        raise ValidationError("مبلغ سفارش باید عدد صحیح مثبت به ریال باشد.")
    return int(amount)


def _gateway_post(operation, payload):
    try:
        response = requests.post(
            f"{_gateway_base_url()}/pg/v4/payment/{operation}.json",
            json=payload,
            headers={"Accept": "application/json"},
            timeout=10,
        )
        if response.status_code == 429 or response.status_code >= 500:
            raise PaymentGatewayUnavailable()
        body = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise PaymentGatewayUnavailable() from exc

    if not isinstance(body, dict):
        raise PaymentGatewayUnavailable()

    data = body.get("data")
    errors = body.get("errors")
    return (
        data if isinstance(data, dict) else {},
        errors if isinstance(errors, dict) else {},
    )


def _mark_initiation_failed(payment, message):
    payment.status = Payment.Status.FAILED
    payment.gateway_message = message
    payment.save(update_fields=["status", "gateway_message", "updated_at"])


def initiate_order_payment(order: Order, user, callback_url: str) -> dict:
    merchant_id = settings.ZARINPAL_MERCHANT_ID

    with transaction.atomic():
        order = Order.objects.select_for_update().get(pk=order.pk)
        if order.user_id != user.pk:
            raise ValidationError("سفارش مورد نظر یافت نشد.")

        if order.status == Order.OrderStatus.PAID or order.payments.filter(
            status=Payment.Status.SUCCESS
        ).exists():
            raise ValidationError("این سفارش قبلاً پرداخت شده است.")

        if order.payments.filter(
            status__in=[Payment.Status.PENDING, Payment.Status.PAID_NEEDS_REVIEW]
        ).exists():
            raise ValidationError("برای این سفارش یک پرداخت در انتظار یا نیازمند پیگیری است.")

        payment = Payment.objects.create(
            order=order,
            user=user,
            gateway=Payment.Gateway.ZARINPAL,
            amount=_amount_in_rial(order.final_price),
        )

    payload = {
        "merchant_id": merchant_id,
        "amount": payment.amount,
        "callback_url": callback_url,
        "description": f"پرداخت سفارش شماره #{order.pk}",
    }

    try:
        data, errors = _gateway_post("request", payload)
    except PaymentGatewayUnavailable:
        _mark_initiation_failed(payment, "خطا در برقراری ارتباط با درگاه.")
        raise

    if data.get("code") != 100:
        code = errors.get("code", data.get("code"))
        if not isinstance(code, int) or isinstance(code, bool):
            _mark_initiation_failed(payment, "پاسخ درخواست پرداخت نامعتبر بود.")
            raise PaymentGatewayUnavailable()
        _mark_initiation_failed(
            payment, str(errors.get("message") or "درخواست پرداخت توسط درگاه رد شد.")
        )
        raise ValidationError("درگاه درخواست پرداخت را نپذیرفت.")

    authority = data.get("authority")
    if not isinstance(authority, str) or not authority.strip() or len(authority) > 100:
        _mark_initiation_failed(payment, "درگاه شناسه پرداخت معتبر برنگرداند.")
        raise PaymentGatewayUnavailable()

    payment.authority = authority
    payment.gateway_message = "شناسه پرداخت ایجاد شد."
    payment.save(update_fields=["authority", "gateway_message", "updated_at"])

    return {
        "payment_id": payment.pk,
        "authority": authority,
        "payment_url": f"{_gateway_base_url()}/pg/StartPay/{authority}",
    }


@transaction.atomic
def verify_order_payment(authority: str, status_from_gateway: str) -> Payment:
    if status_from_gateway != "OK":
        raise ValidationError("این Callback برای تأیید پرداخت قابل استفاده نیست.")

    try:
        payment_record = Payment.objects.only("id", "order_id").get(authority=authority)
    except Payment.DoesNotExist:
        raise ValidationError("تراکنشی با این شناسه یافت نشد.") from None

    # ترتیب قفل‌گیری با شروع پرداخت مشترک است: ابتدا سفارش.
    order = Order.objects.select_for_update().get(pk=payment_record.order_id)
    payment = Payment.objects.select_for_update().get(pk=payment_record.pk)

    if payment.status in (Payment.Status.SUCCESS, Payment.Status.PAID_NEEDS_REVIEW):
        return payment

    payload = {
        "merchant_id": settings.ZARINPAL_MERCHANT_ID,
        "amount": payment.amount,
        "authority": payment.authority,
    }
    try:
        data, errors = _gateway_post("verify", payload)
    except PaymentGatewayUnavailable as exc:
        raise PaymentVerificationUnavailable() from exc

    code = data.get("code", errors.get("code"))
    if not isinstance(code, int) or isinstance(code, bool):
        raise PaymentVerificationUnavailable()

    if code not in (100, 101):
        payment.gateway_message = str(
            errors.get("message") or "درگاه هنوز پرداخت را تأیید نکرده است."
        )
        payment.save(update_fields=["gateway_message", "updated_at"])
        return payment

    ref_id = data.get("ref_id")
    if ref_id is None or not str(ref_id).strip() or len(str(ref_id)) > 100:
        raise PaymentVerificationUnavailable()

    payment.ref_id = str(ref_id)
    payment.paid_at = timezone.now()

    if order.status == Order.OrderStatus.PAID or order.payments.filter(
        status=Payment.Status.SUCCESS
    ).exists():
        payment.status = Payment.Status.PAID_NEEDS_REVIEW
        payment.gateway_message = "درگاه پرداخت را تأیید کرد و سفارش قبلاً پرداخت شده بود."
    else:
        payment.status = Payment.Status.SUCCESS
        payment.gateway_message = "پرداخت با موفقیت تأیید شد."
        order.status = Order.OrderStatus.PAID
        order.save(update_fields=["status"])

    payment.save(
        update_fields=["status", "ref_id", "paid_at", "gateway_message", "updated_at"]
    )
    return payment
