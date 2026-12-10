from decimal import Decimal
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
import requests
from rest_framework import status
from rest_framework.test import APIClient

from apps.carts.models import Order
from apps.payments.models import Payment

User = get_user_model()


@override_settings(
    ZARINPAL_SANDBOX=True,
    ZARINPAL_MERCHANT_ID="00000000-0000-0000-0000-000000000000",
    ZARINPAL_CALLBACK_URL="http://testserver/api/payments/callback/",
    ORDER_PRICE_UNIT="IRT",  # فرض: تومان، تبدیل به ریال (x10)
)
class PaymentFlowAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()

        # ساخت دو کاربر برای تست دسترسی‌ها (IDOR)
        user_kwargs = {"password": "password123"}
        other_user_kwargs = {"password": "password123"}

        # اگر نام فیلد اصلی احراز هویت phone_number است:
        if hasattr(User, "phone_number"):
            user_kwargs["phone_number"] = "09120000001"
            other_user_kwargs["phone_number"] = "09120000002"
        elif hasattr(User, "USERNAME_FIELD") and User.USERNAME_FIELD != "username":
            user_kwargs[User.USERNAME_FIELD] = "buyer"
            other_user_kwargs[User.USERNAME_FIELD] = "intruder"
        else:
            user_kwargs["username"] = "buyer"
            other_user_kwargs["username"] = "intruder"

        self.user = User.objects.create_user(**user_kwargs)
        self.other_user = User.objects.create_user(**other_user_kwargs)

        # سفارش در انتظار پرداخت برای کاربر اصلی
        # نکته: اگر OrderStatus در مدل شما مقادیر دیگری دارد آن را مطابقت دهید
        pending_status = getattr(Order.OrderStatus, "PENDING", "pending")
        self.order = Order.objects.create(
            user=self.user,
            status=pending_status,
            total_price=Decimal("50000"),
            final_price=Decimal("50000"),  # ۵۰ هزار تومان
        )
        self.initiate_url = reverse("payments:initiate")
        self.callback_url = reverse("payments:callback")

    # =====================================================================
    # ۱. تست‌های اندپوینت شروع پرداخت (Initiate)
    # =====================================================================

    def test_initiate_payment_requires_authentication(self):
        """کاربر بدون لاگین نمی‌تواند درخواست پرداخت ثبت کند."""
        response = self.client.post(self.initiate_url, {"order_id": self.order.id})
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_initiate_payment_cannot_pay_others_order(self):
        """کاربر حق پرداخت سفارش دیگران را ندارد."""
        self.client.force_authenticate(user=self.other_user)
        response = self.client.post(self.initiate_url, {"order_id": self.order.id})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    @patch("apps.payments.services.requests.post")
    def test_initiate_payment_success(self, mock_post):
        """سناریوی موفق دریافت لینک درگاه و ایجاد رکورد Payment."""
        self.client.force_authenticate(user=self.user)

        # شبیه‌سازی پاسخ موفق درگاه زرین‌پال v4
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "data": {
                "code": 100,
                "authority": "A00000000000000000000000000000123456",
                "fee_type": "Merchant",
                "fee": 0,
            },
            "errors": [],
        }
        mock_post.return_value = mock_response

        response = self.client.post(self.initiate_url, {"order_id": self.order.id})

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertIn("payment_url", response.data)
        self.assertIn("authority", response.data)

        # اعتبارسنجی ثبت در دیتابیس
        payment = Payment.objects.get(order=self.order)
        self.assertEqual(payment.status, Payment.Status.PENDING)
        self.assertEqual(payment.amount, 500000)  # ۵۰,۰۰۰ تومان ضربدر ۱۰ = ۵۰۰,۰۰۰ ریال
        self.assertEqual(payment.authority, "A00000000000000000000000000000123456")

    @patch("apps.payments.services.requests.post")
    def test_initiate_payment_handles_gateway_failure(self, mock_post):
        """در صورت قطعی ارتباط با زرین‌پال، وضعیت 503 برمی‌گردد."""
        self.client.force_authenticate(user=self.user)
        mock_post.side_effect = requests.RequestException("Network Error")

        response = self.client.post(self.initiate_url, {"order_id": self.order.id})
        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)

        payment = Payment.objects.get(order=self.order)
        self.assertEqual(payment.status, Payment.Status.FAILED)

    def test_cannot_initiate_when_pending_payment_exists(self):
        """اگر یک پرداخت PENDING باز وجود داشته باشد، لینک دوم صادر نمی‌شود."""
        Payment.objects.create(
            order=self.order,
            user=self.user,
            gateway=Payment.Gateway.ZARINPAL,
            amount=500000,
            status=Payment.Status.PENDING,
            authority="PENDING_AUTH_123",
        )
        self.client.force_authenticate(user=self.user)

        response = self.client.post(self.initiate_url, {"order_id": self.order.id})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    # =====================================================================
    # ۲. تست‌های اندپوینت Callback زرین‌پال
    # =====================================================================

    def test_callback_when_user_cancels(self):
        """اگر کاربر پرداخت را لغو کند (Status=NOK)، پردازش verify انجام نمی‌شود."""
        response = self.client.get(
            self.callback_url,
            {"Authority": "AUTH_SAMPLE_123", "Status": "NOK"},
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data.get("verification"), "skipped")

    @patch("apps.payments.services.requests.post")
    def test_callback_verify_success(self, mock_post):
        """سناریوی وریفای موفق، تغییر وضعیت Payment به SUCCESS و Order به PAID."""
        payment = Payment.objects.create(
            order=self.order,
            user=self.user,
            gateway=Payment.Gateway.ZARINPAL,
            amount=500000,
            status=Payment.Status.PENDING,
            authority="A00000000000000000000000000000999999",
        )

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "data": {
                "code": 100,
                "ref_id": 987654321,
                "card_pan": "502229******1234",
            },
            "errors": [],
        }
        mock_post.return_value = mock_response

        response = self.client.get(
            self.callback_url,
            {"Authority": payment.authority, "Status": "OK"},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data.get("status"), Payment.Status.SUCCESS)

        # بررسی اعمال در دیتابیس
        payment.refresh_from_db()
        self.order.refresh_from_db()

        self.assertEqual(payment.status, Payment.Status.SUCCESS)
        self.assertEqual(payment.ref_id, "987654321")
        self.assertIsNotNone(payment.paid_at)
        self.assertEqual(self.order.status, Order.OrderStatus.PAID)

    @patch("apps.payments.services.requests.post")
    def test_callback_verify_gateway_unavailable(self, mock_post):
        """اگر موقع وریفای زرین‌پال قطع شود، باید 503 داده و وضعیت تراکنش تغییر نکند تا کاربر بتونه دوباره استعلام بگیره."""
        payment = Payment.objects.create(
            order=self.order,
            user=self.user,
            gateway=Payment.Gateway.ZARINPAL,
            amount=500000,
            status=Payment.Status.PENDING,
            authority="AUTH_SERVER_DOWN",
        )

        mock_post.side_effect = requests.RequestException("Timeout on verify")

        response = self.client.get(
            self.callback_url,
            {"Authority": payment.authority, "Status": "OK"},
        )
        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)

        payment.refresh_from_db()
        # وضعیت همچنان PENDING باقی می‌ماند تا لغو یا باطل نشود
        self.assertEqual(payment.status, Payment.Status.PENDING)

    # =====================================================================
    # ۳. تست اندپوینت جزئیات پرداخت (Detail)
    # =====================================================================

    def test_payment_detail_ownership(self):
        """کاربر فقط می‌تواند وضعیت پرداخت‌های خودش را ببیند."""
        payment = Payment.objects.create(
            order=self.order,
            user=self.user,
            gateway=Payment.Gateway.ZARINPAL,
            amount=500000,
            status=Payment.Status.PENDING,
            authority="AUTH_FOR_DETAIL",
        )

        detail_url = reverse("payments:detail", kwargs={"payment_id": payment.id})

        # کاربر غریبه درخواست می‌دهد ➔ 404
        self.client.force_authenticate(user=self.other_user)
        response = self.client.get(detail_url)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

        # صاحب پرداخت درخواست می‌دهد ➔ 200 و تبدیل درست به تومان
        self.client.force_authenticate(user=self.user)
        response = self.client.get(detail_url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["amount_in_toman"], 50000)
