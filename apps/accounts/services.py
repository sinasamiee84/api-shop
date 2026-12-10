import logging
import math
import re
import secrets
from datetime import timedelta
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password, make_password
from django.core.cache import cache
from django.db.models import F
from django.utils import timezone
from django.utils.crypto import salted_hmac
from .models import OtpCode


logger = logging.getLogger(__name__)

PURPOSE_PASSWORD_RESET = "password_reset"

OTP_VALIDITY = timedelta(minutes=2)
MAX_OTP_ATTEMPTS = 5

# محدودیت ارسال برای هر شماره، مستقل از purpose
MAX_OTP_PER_HOUR = 3
MAX_OTP_PER_DAY = 10

SEND_LOCK_SECONDS = 30


class ActiveOtpExists(Exception):
    """هنوز امکان ارسال کد جدید به این شماره وجود ندارد."""

    def __init__(
        self,
        message="فعلاً امکان ارسال کد جدید وجود ندارد.",
        remaining_seconds=0,
    ):
        super().__init__(message)
        self.remaining_seconds = remaining_seconds


class UnknownPhoneNumber(Exception):
    """برای بازیابی رمز، حساب فعالی با این شماره وجود ندارد."""


class OtpSendError(Exception):
    """ارسال پیامک OTP ناموفق بوده است."""


def normalize_digits(text: str) -> str:
    """تبدیل ارقام فارسی و عربی به انگلیسی."""
    if not text:
        return ""

    fa_digits = "۰۱۲۳۴۵۶۷۸۹"
    ar_digits = "٠١٢٣٤٥٦٧٨٩"
    en_digits = "0123456789"

    translation = str.maketrans(
        fa_digits + ar_digits,
        en_digits + en_digits,
    )
    return str(text).translate(translation).strip()


def generate_otp_code() -> str:
    """تولید کد تصادفی شش‌رقمی."""
    return str(secrets.randbelow(900000) + 100000)

#ارسال کد
def send_otp_sms(phone_number: str, raw_code: str) -> None:
    """
    ارسال OTP با الگوی کاوه‌نگار.

    در DEBUG، اگر کلید خالی باشد یا OTP_TEST_MODE فعال باشد،
    کد فقط در ترمینال چاپ می‌شود و پیامک واقعی ارسال نمی‌شود.
    """
    clean_phone = normalize_digits(phone_number)



    test_mode = bool(getattr(settings, "OTP_TEST_MODE", False))

    if settings.DEBUG and (test_mode or not api_key):
        logger.info("[DEV OTP] Phone: %s | Code: %s", clean_phone, raw_code)
        print(
            f"\n[DEV OTP] شماره: {clean_phone}"
            f" | کد تأیید: {raw_code}\n"
        )
        return



def _remaining_seconds(until, now) -> int:
    return max(1, math.ceil((until - now).total_seconds()))


def _check_send_limits(phone_number: str, now) -> None:
    """
    محدودیت بر اساس تاریخچهٔ کدهای ثبت‌شده برای شماره است؛
    کدهای مصرف‌شده یا باطل‌شده نیز در سهمیه حساب می‌شوند.
    """
    latest = (
        OtpCode.objects
        .filter(phone_number=phone_number)
        .order_by("-created_at")
        .first()
    )

    # فاصلهٔ دو دقیقه‌ای پس از آخرین ارسال
    if latest is not None:
        next_send_at = latest.created_at + OTP_VALIDITY

        if next_send_at > now:
            remaining = _remaining_seconds(next_send_at, now)
            raise ActiveOtpExists(
                f"لطفاً {remaining} ثانیه دیگر برای ارسال کد جدید تلاش کنید.",
                remaining_seconds=remaining,
            )

    limits = (
        (timedelta(hours=1), MAX_OTP_PER_HOUR, "یک ساعت"),
        (timedelta(days=1), MAX_OTP_PER_DAY, "یک روز"),
    )

    for window, maximum, label in limits:
        recent = (
            OtpCode.objects
            .filter(
                phone_number=phone_number,
                created_at__gt=now - window,
            )
            .order_by("created_at")
        )

        if recent.count() >= maximum:
            oldest = recent.first()
            remaining = _remaining_seconds(
                oldest.created_at + window,
                now,
            )
            raise ActiveOtpExists(
                f"سقف ارسال کد برای این شماره در {label} تکمیل شده است. "
                f"لطفاً {remaining} ثانیه دیگر تلاش کنید.",
                remaining_seconds=remaining,
            )


def create_otp(phone_number: str, purpose: str, user=None) -> str:
    """
    ساخت و ارسال OTP.

    - بازیابی رمز فقط برای حساب فعال مجاز است.
    - فاصلهٔ دو دقیقه‌ای و سقف ساعتی/روزانه اعمال می‌شود.
    - اگر ارسال شکست بخورد، کد جدید حذف می‌شود.
    - کد قبلی فقط پس از موفقیت ارسال کد جدید باطل می‌شود.
    """
    phone_number = normalize_digits(phone_number)

    if not re.fullmatch(r"09[0-9]{9}", phone_number):
        raise ValueError("شماره موبایل معتبر نیست.")

    if purpose == PURPOSE_PASSWORD_RESET:
        account = (
            get_user_model()
            .objects
            .filter(phone_number=phone_number, is_active=True)
            .first()
        )

        if account is None:
            raise UnknownPhoneNumber(
                "حساب کاربری فعالی با این شماره موبایل وجود ندارد."
            )

        if user is not None and user.pk != account.pk:
            raise ValueError(
                "کاربر معرفی‌شده با شماره موبایل مطابقت ندارد."
            )

        user = account

    # شمارهٔ خام را در کلید cache قرار نمی‌دهیم.
    phone_key = salted_hmac(
        "accounts.otp.send-lock",
        phone_number,
    ).hexdigest()
    lock_key = f"otp-send-lock:{phone_key}"

    if not cache.add(
        lock_key,
        True,
        timeout=SEND_LOCK_SECONDS,
    ):
        raise ActiveOtpExists(
            "درخواست ارسال دیگری برای این شماره در حال پردازش است. "
            "لطفاً کمی بعد دوباره تلاش کنید.",
            remaining_seconds=SEND_LOCK_SECONDS,
        )

    completed = False

    try:
        now = timezone.now()
        _check_send_limits(phone_number, now)

        raw_code = generate_otp_code()

        otp = OtpCode.objects.create(
            user=user,
            phone_number=phone_number,
            purpose=purpose,
            code_hash=make_password(raw_code),
            expires_at=now + OTP_VALIDITY,
        )

        try:
            send_otp_sms(phone_number, raw_code)
        except Exception:
            # ارسال ناموفق نباید سهمیه را مصرف کند.
            # کد قبلی نیز در این حالت باطل نمی‌شود.
            otp.delete()
            raise

        # فقط بعد از ارسال موفق، کدهای قبلی همین purpose باطل شوند.
        OtpCode.objects.filter(
            phone_number=phone_number,
            purpose=purpose,
            is_used=False,
        ).exclude(pk=otp.pk).update(is_used=True)

        completed = True
        return raw_code

    finally:
        # اگر محدودیت فعال بود یا ارسال شکست خورد، قفل موقت باقی نماند.
        # در ارسال موفق، قفل تا پایان مهلت کوتاه خود باقی می‌ماند.
        if not completed:
            cache.delete(lock_key)

# برسی درست بودن کد
def verify_otp_code(
    phone_number: str,
    purpose: str,
    raw_code: str,
) -> bool:
    """بررسی کد؛ حداکثر پنج تلاش اشتباه برای هر OTP."""
    phone_number = normalize_digits(phone_number)
    raw_code = normalize_digits(raw_code)

    otp = (
        OtpCode.objects
        .filter(
            phone_number=phone_number,
            purpose=purpose,
            is_used=False,
            expires_at__gt=timezone.now(),
        )
        .order_by("-created_at")
        .first()
    )

    if otp is None:
        return False

    if otp.attempts >= MAX_OTP_ATTEMPTS:
        OtpCode.objects.filter(
            pk=otp.pk,
            is_used=False,
        ).update(is_used=True)
        return False

    if check_password(raw_code, otp.code_hash):
        updated = OtpCode.objects.filter(
            pk=otp.pk,
            is_used=False,
            attempts__lt=MAX_OTP_ATTEMPTS,
            expires_at__gt=timezone.now(),
        ).update(is_used=True)

        return updated == 1

    OtpCode.objects.filter(
        pk=otp.pk,
        is_used=False,
        attempts__lt=MAX_OTP_ATTEMPTS,
        expires_at__gt=timezone.now(),
    ).update(attempts=F("attempts") + 1)

    # پنجمین تلاش اشتباه، کد را فوراً باطل می‌کند.
    OtpCode.objects.filter(
        pk=otp.pk,
        is_used=False,
        attempts__gte=MAX_OTP_ATTEMPTS,
    ).update(is_used=True)

    return False