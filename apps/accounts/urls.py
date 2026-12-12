from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView , TokenObtainPairView
from .views import (
    LogoutView,
    PasswordLoginView,
    ResetPasswordView,
    SendOtpView,
    VerifyOtpAndLoginView,
ProfileView
)

# FOR FRONT DUC
# ارسال کد تأیید: POST /api/auth/otp/send/
# بررسی کد و لاگین/ثبت‌نام: POST /api/auth/otp/verify/
# لاگین با پسورد: POST /api/auth/login/password/
# تمدید توکن: POST /api/auth/token/refresh/
# خروج (Blacklist): POST /api/auth/logout/
#/PATCH api/auth/profile/ :دیدن و ادیت پروفایل


app_name = "accounts"

urlpatterns = [
    # OTP Flow
    path("otp/send/", SendOtpView.as_view(), name="otp-send"),
    path("otp/verify/", VerifyOtpAndLoginView.as_view(), name="otp-verify"),
    # Password Flow
    path("login/password/", PasswordLoginView.as_view(), name="password-login"),
    path("password/reset/", ResetPasswordView.as_view(), name="password-reset"),
    # Token Management
    path("token/refresh/", TokenRefreshView.as_view(), name="token-refresh"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("profile/", ProfileView.as_view(), name="user-profile"),
]
