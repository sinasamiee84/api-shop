from django.test import TestCase

# models
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password, make_password
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import OtpCode

User = get_user_model()


class CustomUserModelTests(TestCase):
    def test_create_user_hashes_password_and_uses_phone_as_identifier(self):
        user = User.objects.create_user(
            phone_number=" 09123456789 ",
            password="Test-password-482!",
        )

        self.assertEqual(User.USERNAME_FIELD, "phone_number")
        self.assertEqual(user.phone_number, "09123456789")
        self.assertTrue(user.check_password("Test-password-482!"))
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)

    def test_phone_number_is_unique(self):
        User.objects.create_user(phone_number="09123456789")

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.create_user(phone_number="09123456789")

    def test_create_superuser_sets_admin_flags(self):
        user = User.objects.create_superuser(
            phone_number="09123456789",
            password="Test-password-482!",
        )

        self.assertTrue(user.is_staff)
        self.assertTrue(user.is_superuser)


class OtpCodeModelTests(TestCase):
    def test_register_otp_can_exist_before_user_is_created(self):
        otp = OtpCode.objects.create(
            phone_number="09123456789",
            purpose=OtpCode.Purpose.REGISTER,
            code_hash=make_password("123456"),
            expires_at=timezone.now() + timedelta(minutes=2),
        )
        otp.refresh_from_db()

        self.assertIsNone(otp.user_id)
        self.assertFalse(otp.is_used)
        self.assertEqual(otp.attempts, 0)
        self.assertTrue(check_password("123456", otp.code_hash))
#___________________________ views___________________________
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password
from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts.models import OtpCode

User = get_user_model()


@override_settings(CACHES={
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "accounts-auth-tests",
    },
})
class AuthAPITests(APITestCase):
    phone = "09123456789"
    password = "Old-test-password-482!"
    new_password = "New-test-password-963!"

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def post(self, name, data):
        return self.client.post(reverse(f"accounts:{name}"), data, format="json")

    def request_otp(self, purpose=OtpCode.Purpose.REGISTER):
        with patch("apps.accounts.services.send_otp_sms") as send_sms:
            response = self.post("otp-send", {
                "phone_number": self.phone,
                "purpose": purpose,
            })

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        send_sms.assert_called_once()
        phone, code = send_sms.call_args.args
        self.assertEqual(phone, self.phone)
        self.assertRegex(code, r"^[0-9]{6}$")
        otp = OtpCode.objects.get(phone_number=self.phone, purpose=purpose)
        self.assertTrue(check_password(code, otp.code_hash))
        return otp, code

    def test_send_otp_rejects_invalid_phone(self):
        response = self.post("otp-send", {"phone_number": "123"})

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(OtpCode.objects.exists())

    def test_send_otp_is_limited_for_same_phone(self):
        self.request_otp()

        response = self.post("otp-send", {"phone_number": self.phone})

        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertEqual(OtpCode.objects.filter(phone_number=self.phone).count(), 1)

    def test_register_creates_user_and_consumes_otp(self):
        otp, code = self.request_otp()
        data = {"phone_number": self.phone, "code": code}

        response = self.post("otp-verify", data)

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertTrue(response.data["is_new_user"])
        self.assertIn("refresh", response.data)
        user = User.objects.get(phone_number=self.phone)
        self.assertEqual(AccessToken(response.data["access"])["user_id"], str(user.pk))
        otp.refresh_from_db()
        self.assertTrue(otp.is_used)

        replay = self.post("otp-verify", data)
        self.assertEqual(replay.status_code, status.HTTP_400_BAD_REQUEST)

    def test_otp_login_uses_existing_account(self):
        user = User.objects.create_user(phone_number=self.phone)
        _, code = self.request_otp()

        response = self.post("otp-verify", {"phone_number": self.phone, "code": code})

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertFalse(response.data["is_new_user"])
        self.assertEqual(AccessToken(response.data["access"])["user_id"], str(user.pk))

    def test_verify_rejects_expired_otp(self):
        otp, code = self.request_otp()
        OtpCode.objects.filter(pk=otp.pk).update(
            expires_at=timezone.now() - timedelta(seconds=1),
        )

        response = self.post("otp-verify", {"phone_number": self.phone, "code": code})

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(User.objects.filter(phone_number=self.phone).exists())

    def test_fifth_wrong_code_invalidates_otp(self):
        otp, code = self.request_otp()
        wrong_code = "111111" if code != "111111" else "222222"

        for attempt in range(1, 6):
            with self.subTest(attempt=attempt):
                response = self.post("otp-verify", {
                    "phone_number": self.phone,
                    "code": wrong_code,
                })
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

        otp.refresh_from_db()
        self.assertEqual(otp.attempts, 5)
        self.assertTrue(otp.is_used)
        response = self.post("otp-verify", {"phone_number": self.phone, "code": code})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_password_login_rejects_wrong_password(self):
        User.objects.create_user(phone_number=self.phone, password=self.password)

        response = self.post("password-login", {
            "phone_number": self.phone,
            "password": "Incorrect-password!",
        })

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertNotIn("access", response.data)

    def test_password_login_can_refresh_access_token(self):
        User.objects.create_user(phone_number=self.phone, password=self.password)
        login = self.post("password-login", {
            "phone_number": self.phone,
            "password": self.password,
        })
        self.assertEqual(login.status_code, status.HTTP_200_OK, login.data)
        self.assertIn("access", login.data)

        response = self.post("token-refresh", {"refresh": login.data["refresh"]})

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertIn("access", response.data)

    def test_reset_otp_cannot_log_in_and_can_reset_password(self):
        user = User.objects.create_user(phone_number=self.phone, password=self.password)
        otp, code = self.request_otp(purpose="reset_password")

        data = {"phone_number": self.phone, "code": code}

        login = self.post("otp-verify", data)
        self.assertEqual(login.status_code, status.HTTP_400_BAD_REQUEST)

        reset = self.post("password-reset", {**data, "new_password": self.new_password})
        self.assertEqual(reset.status_code, status.HTTP_200_OK, reset.data)
        user.refresh_from_db()
        self.assertTrue(user.check_password(self.new_password))
        self.assertFalse(user.check_password(self.password))
        otp.refresh_from_db()
        self.assertTrue(otp.is_used)

    def test_logout_blocks_future_refresh(self):
        User.objects.create_user(phone_number=self.phone, password=self.password)
        login = self.post("password-login", {
            "phone_number": self.phone,
            "password": self.password,
        })
        self.assertEqual(login.status_code, status.HTTP_200_OK, login.data)
        data = {"refresh": login.data["refresh"]}
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {login.data["access"]}')

        logout = self.post("logout", data)
        self.assertEqual(logout.status_code, status.HTTP_200_OK, logout.data)

        self.client.credentials()
        refresh = self.post("token-refresh", data)
        self.assertEqual(refresh.status_code, status.HTTP_401_UNAUTHORIZED)
