from django.test import TestCase
from django.db import IntegrityError, transaction

from .models import Category, Product, ProductVariant


class ProductVariantModelTests(TestCase):
    def setUp(self):
        self.category = Category.objects.create(
            title="نوشت‌افزار",
            slug="stationery",
        )

        self.product = Product.objects.create(
            category=self.category,
            title="خودکار مدل X",
            slug="x-pen",
        )

    def test_variant_belongs_to_product(self):
        variant = ProductVariant.objects.create(
            product=self.product,
            name="آبی",
            sku="PEN-X-BLUE",
            price=20000,
            stock=5,
        )

        self.assertEqual(variant.product, self.product)
        self.assertEqual(self.product.variants.count(), 1)

    def test_variant_is_in_stock_when_active_and_stock_is_positive(self):
        variant = ProductVariant.objects.create(
            product=self.product,
            name="مشکی",
            sku="PEN-X-BLACK",
            price=20000,
            stock=3,
            is_active=True,
        )

        self.assertTrue(variant.is_in_stock)

    def test_variant_is_not_in_stock_when_stock_is_zero(self):
        variant = ProductVariant.objects.create(
            product=self.product,
            name="قرمز",
            sku="PEN-X-RED",
            price=20000,
            stock=0,
            is_active=True,
        )

        self.assertFalse(variant.is_in_stock)
#________________________________________ view and serializer__________________________________________
from django.contrib.auth.models import User
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from apps.products.models import Brand, Category, Product, ProductVariant


class ProductAPITestCase(APITestCase):

  def setUp(self):
    # ۱. ایجاد دیتای نمونه برای تست
    self.category = Category.objects.create(
        title="دفتر و کاغذ", slug="notebook-paper"
    )
    self.brand = Brand.objects.create(title="پاپکو")

    self.product = Product.objects.create(
        title="دفتر مشق ۸۰ برگ",
        slug="notebook-80-barg",
        description="دفتر خط‌دار مناسب مدرسه",
        category=self.category,
        brand=self.brand,
        is_active=True,
    )

    # ایجاد یک واریانت برای تست محاسبه min_price
    self.variant = ProductVariant.objects.create(
        product=self.product,
        name="آبی",
        sku="PAP-NB-80-BLU",
        price=45000,
        stock=10,
        is_active=True,
    )

    # ۲. ایجاد یوزر ادمین و عادی برای تست پرمیشن‌ها
    self.admin_user = User.objects.create_superuser(
        username="admin", password="adminpassword"
    )
    self.normal_user = User.objects.create_user(
        username="user", password="userpassword"
    )

    self.list_url = reverse("products:product-list")
    self.detail_url = reverse(
        "products:product-detail", kwargs={"pk": self.product.pk}
    )

  def test_get_product_list_allow_any(self):
    """همه کاربران (حتی ناشناس) باید بتوانند لیست محصولات فعال را ببینند."""
    response = self.client.get(self.list_url)
    self.assertEqual(response.status_code, status.HTTP_200_OK)
    # بررسی اینکه خروجی شامل محصول ایجاد شده است
    data = response.json()
    results = data.get("results", data)  # پشتیبانی از حالت صفحه‌بندی‌شده یا ساده
    self.assertGreaterEqual(len(results), 1)
    self.assertEqual(results[0]["title"], self.product.title)
    # بررسی محاسبه min_price در لیست
    self.assertEqual(results[0]["min_price"], 45000.0)

  def test_get_product_detail(self):
    """دریافت جزئیات کامل یک محصول با تصاویر و واریانت‌ها."""
    response = self.client.get(self.detail_url)
    self.assertEqual(response.status_code, status.HTTP_200_OK)
    self.assertEqual(response.json()["title"], self.product.title)
    self.assertIn("variants", response.json())
    self.assertIn("images", response.json())

  def test_create_product_forbidden_for_normal_user(
      self,
  ):
    """کاربر عادی نباید بتواند محصول جدید بسازد (IsAdminUser)."""
    self.client.force_authenticate(user=self.normal_user)
    payload = {
        "title": "خودکار",
        "slug": "pen",
        "category": self.category.id,
        "brand": self.brand.id,
        "is_active": True,
    }
    response = self.client.post(self.list_url, payload)
    self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

  def test_create_product_allowed_for_admin(self):
    """ادمین باید بتواند محصول جدید ثبت کند."""
    self.client.force_authenticate(user=self.admin_user)
    payload = {
        "title": "مداد مشکی",
        "slug": "black-pencil",
        "category": self.category.id,
        "brand": self.brand.id,
        "is_active": True,
    }
    response = self.client.post(self.list_url, payload)
    self.assertEqual(response.status_code, status.HTTP_201_CREATED)
    self.assertEqual(Product.objects.count(), 2)
