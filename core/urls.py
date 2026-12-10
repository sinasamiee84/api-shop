from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView



urlpatterns = [
    path('admin/', admin.site.urls),
    # مسیرهای احراز هویت و کاربران
    path('api/auth/', include('apps.accounts.urls', namespace='accounts')),
    # مسیرهای محصولات، دسته‌بندی‌ها و برندها
    path('api/products/', include('apps.products.urls', namespace='products')),
    path('api/orders/', include('apps.carts.urls', namespace='orders')),
    path('api/payments/', include('apps.payments.urls', namespace='payments')),

    path('api/schema/', SpectacularAPIView.as_view(), name='schema'),
    path(
        'api/docs/',
        SpectacularSwaggerView.as_view(url_name='schema'),
        name='swagger-ui',
    ),
]

# سرو کردن فایل‌های مدیا در محیط توسعه (Local)
if settings.DEBUG:
  urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
