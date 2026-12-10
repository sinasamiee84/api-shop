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
