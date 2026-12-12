import re
from django.contrib.auth import get_user_model
from rest_framework import serializers

User = get_user_model()


def validate_iranian_phone(value):
  if not re.fullmatch(r"09\d{9}", value):
    raise serializers.ValidationError(
        "شماره موبایل نامعتبر است (باید با 09 شروع شود و ۱۱ رقم باشد)."
    )
  return value


class SendOtpSerializer(serializers.Serializer):
  """درخواست ارسال کد: باید مشخص کند هدف ثبت‌نام است یا فراموشی رمز"""

  phone_number = serializers.CharField(
      max_length=11, validators=[validate_iranian_phone]
  )
  purpose = serializers.ChoiceField(
      choices=["register", "reset_password"], default="register"
  )


class VerifyOtpLoginSerializer(serializers.Serializer):
  """تأیید کد برای ثبت‌نام و ورود مستقیم بدون پسورد"""

  phone_number = serializers.CharField(
      max_length=11, validators=[validate_iranian_phone]
  )
  code = serializers.CharField(max_length=6)


class PasswordLoginSerializer(serializers.Serializer):
  """ورود معمولی با رمز عبور"""

  phone_number = serializers.CharField(
      max_length=11, validators=[validate_iranian_phone]
  )
  password = serializers.CharField(
      write_only=True, style={"input_type": "password"}
  )


class ResetPasswordWithOtpSerializer(serializers.Serializer):
  """تغییر رمز با استفاده از OTP"""

  phone_number = serializers.CharField(
      max_length=11, validators=[validate_iranian_phone]
  )
  code = serializers.CharField(max_length=6)
  new_password = serializers.CharField(
      min_length=8, write_only=True, style={"input_type": "password"}
  )
class ProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "phone_number", "first_name", "last_name"]
        read_only_fields = ["id", "phone_number"]