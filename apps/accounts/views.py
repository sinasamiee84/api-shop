from django.contrib.auth import get_user_model
from drf_spectacular.contrib.rest_auth import RestAuthLogoutView
from rest_framework import permissions, status, viewsets, generics
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenRefreshView

from .serializer import (
    PasswordLoginSerializer,
    ResetPasswordWithOtpSerializer,
    SendOtpSerializer,
    VerifyOtpLoginSerializer,  ProfileSerializer,
)
from .services import (
    ActiveOtpExists,
    UnknownPhoneNumber,
    create_otp,
    verify_otp_code,
)

User = get_user_model()


class SendOtpView(APIView):
  """۱. ارسال کد OTP هم برای ثبت‌نام/ورود هم فراموشی رمز"""

  permission_classes = [permissions.AllowAny]
  serializer_class = SendOtpSerializer

  def post(self, request):
    serializer = SendOtpSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    phone_number = serializer.validated_data["phone_number"]
    purpose = serializer.validated_data["purpose"]

    try:
      create_otp(phone_number, purpose=purpose)
      return Response(
          {"message": f"کد تأیید برای {purpose} با موفقیت ارسال شد."},
          status=status.HTTP_200_OK,
      )
    except ActiveOtpExists as e:
      return Response(
          {"error": str(e)}, status=status.HTTP_429_TOO_MANY_REQUESTS
      )
    except UnknownPhoneNumber as e:
      return Response({"error": str(e)}, status=status.HTTP_404_NOT_FOUND)
    except ValueError as e:
      return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
    except Exception:
      return Response(
          {"error": "خطای سیستمی در ارسال پیامک."},
          status=status.HTTP_500_INTERNAL_SERVER_ERROR,
      )


class VerifyOtpAndLoginView(APIView):
  """۲. ورود یا ثبت‌نام مستقیم با کد OTP"""
  serializer_class = VerifyOtpLoginSerializer
  permission_classes = [permissions.AllowAny]

  def post(self, request):
    serializer = VerifyOtpLoginSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    phone_number = serializer.validated_data["phone_number"]
    code = serializer.validated_data["code"]

    if not verify_otp_code(phone_number, purpose="register", raw_code=code):
      return Response(
          {"error": "کد تأیید نامعتبر است یا منقضی شده است."},
          status=status.HTTP_400_BAD_REQUEST,
      )

    user, created = User.objects.get_or_create(phone_number=phone_number)
    refresh = RefreshToken.for_user(user)

    return Response(
        {
            "message": (
                "ثبت‌نام با موفقیت انجام شد."
                if created
                else "ورود با موفقیت انجام شد."
            ),
            "access": str(refresh.access_token),
            "refresh": str(refresh),
            "is_new_user": created,
        },
        status=status.HTTP_200_OK,
    )


class PasswordLoginView(APIView):
  """۳. ورود سنتی با رمز عبور"""
  serializer_class = PasswordLoginSerializer
  permission_classes = [permissions.AllowAny]

  def post(self, request):
    serializer = PasswordLoginSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    phone_number = serializer.validated_data["phone_number"]
    password = serializer.validated_data["password"]

    user = User.objects.filter(
        phone_number=phone_number, is_active=True
    ).first()
    if user is None or not user.check_password(password):
      return Response(
          {"error": "شماره موبایل یا رمز عبور اشتباه است."},
          status=status.HTTP_401_UNAUTHORIZED,
      )

    refresh = RefreshToken.for_user(user)
    return Response({
        "access": str(refresh.access_token),
        "refresh": str(refresh),
    })


class ResetPasswordView(APIView):
  """۴. بازنشانی رمز عبور با OTP"""
  serializer_class = ResetPasswordWithOtpSerializer
  permission_classes = [permissions.AllowAny]

  def post(self, request):
    serializer = ResetPasswordWithOtpSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    phone_number = serializer.validated_data["phone_number"]
    code = serializer.validated_data["code"]
    new_password = serializer.validated_data["new_password"]

    # بررسی صحت کد برای هدف فراموشی رمز
    if not verify_otp_code(
        phone_number, purpose="reset_password", raw_code=code
    ):
      return Response(
          {"error": "کد تأیید بازیابی رمز نامعتبر یا منقضی شده است."},
          status=status.HTTP_400_BAD_REQUEST,
      )

    user = User.objects.filter(
        phone_number=phone_number, is_active=True
    ).first()
    if not user:
      return Response(
          {"error": "کاربری با این شماره پیدا نشد."},
          status=status.HTTP_404_NOT_FOUND,
      )

    user.set_password(new_password)
    user.save()

    return Response(
        {"message": "رمز عبور با موفقیت تغییر کرد. اکنون می‌توانید وارد شوید."},
        status=status.HTTP_200_OK,
    )


class LogoutView(APIView):
  """۵. خروج کاربر (ابطال توکن Refresh)"""
  permission_classes = [permissions.IsAuthenticated]

  def post(self, request):
    try:
      refresh_token = request.data.get("refresh")
      if not refresh_token:
        return Response(
            {"error": "ارسال توکن refresh الزامی است."},
            status=status.HTTP_400_BAD_REQUEST,
        )

      token = RefreshToken(refresh_token)
      token.blacklist()  # توکن به لیست سیاه اضافه می‌شود تا دیگر قابل استفاده نباشد

      return Response(
          {"message": "خروج با موفقیت انجام شد."}, status=status.HTTP_200_OK
      )
    except Exception:
      return Response(
          {"error": "توکن ارسالی نامعتبر یا قبلاً باطل شده است."},
          status=status.HTTP_400_BAD_REQUEST,
      )

class ProfileView(generics.RetrieveAPIView):
    serializer_class = ProfileSerializer
    permission_classes = [permissions.IsAuthenticated]
    def get_object(self):
        return self.request.user
