from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from apps.carts.models import Cart, CartItem, Discount, Order
from apps.products.models import Brand, Category, Product, ProductVariant

User = get_user_model()


class BaseOrderTestCase(APITestCase):
    """کلاس پایه برای ساخت داده‌های تست واقعی منطبق بر مدل‌های پروژه"""

    @classmethod
    def setUpTestData(cls):
        # ۱. ساخت کاربران
        cls.user = User.objects.create_user(
            phone_number="09121111111",
            first_name="مهدی",
            last_name="احمدی",
        )
        cls.other_user = User.objects.create_user(
            phone_number="09122222222",
            first_name="رضا",
            last_name="محمدی",
        )

        # ۲. دسته‌بندی و برند
        cls.category = Category.objects.create(
            title="لوازم تحریر",
            slug="stationery",
        )
        cls.brand = Brand.objects.create(
            title="پاپکو",
        )

        # ۳. محصول ساده (دارای واریانت پایه)
        cls.product = Product.objects.create(
            category=cls.category,
            brand=cls.brand,
            title="دفتر مشق ۴۰ برگ",
            slug="daftare-mashgh-40",
            is_active=True,
        )
        cls.product_variant = ProductVariant.objects.create(
            product=cls.product,
            name="ساده",
            sku="NOTE-40-SIMPLE",
            price=Decimal("20000"),
            stock=10,
            is_active=True,
        )

        # ۴. محصول دارای واریانت‌های خاص
        cls.variant_product = Product.objects.create(
            category=cls.category,
            brand=cls.brand,
            title="مداد نوکی",
            slug="mechanical-pencil",
            is_active=True,
        )
        cls.variant = ProductVariant.objects.create(
            product=cls.variant_product,
            name="۰.۵ میلی‌متر آبی",
            sku="MP-05-BLUE",
            price=Decimal("55000"),
            stock=3,
            is_active=True,
        )

        # ۵. محصول غیرفعال برای تست اعتبارسنجی
        cls.inactive_product = Product.objects.create(
            category=cls.category,
            title="پاک‌کن قدیمی",
            slug="old-eraser",
            is_active=False,
        )
        cls.inactive_variant = ProductVariant.objects.create(
            product=cls.inactive_product,
            name="پیش‌فرض",
            sku="ERASER-OLD",
            price=Decimal("5000"),
            stock=10,
            is_active=True,
        )


class CartAPITests(BaseOrderTestCase):
    """تست‌های سبد خرید، افزودن، ویرایش و حذف آیتم‌ها"""

    def setUp(self):
        self.cart_url = reverse("orders:cart-list")
        self.add_item_url = reverse("orders:cart-add-item")

    def test_get_empty_cart_returns_default_summary(self):
        """درخواست GET روی سبد خالی نباید رکوردی در دیتابیس ایجاد کند"""
        response = self.client.get(self.cart_url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIsNone(response.data["id"])
        self.assertEqual(response.data["items"], [])
        self.assertEqual(response.data["total_items_count"], 0)
        self.assertFalse(Cart.objects.exists())

    def test_add_item_to_cart_success(self):
        """افزودن موفق کالا و واریانت به سبد خرید"""
        payload = {
            "product_id": self.product.id,
            "variant_id": self.product_variant.id,
            "quantity": 2,
        }
        response = self.client.post(self.add_item_url, payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        cart = Cart.objects.get(id=response.data["cart"]["id"])
        self.assertEqual(cart.items.count(), 1)
        item = cart.items.first()
        self.assertEqual(item.product, self.product)
        self.assertEqual(item.variant, self.product_variant)
        self.assertEqual(item.quantity, 2)

    def test_cannot_add_inactive_product(self):
        """کالای غیرفعال نباید افزوده شود"""
        payload = {
            "product_id": self.inactive_product.id,
            "variant_id": self.inactive_variant.id,
            "quantity": 1,
        }
        response = self.client.post(self.add_item_url, payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("product_id", response.data)

    def test_add_exceeding_stock_rejected(self):
        """افزودن کالایی با تعداد بیشتر از موجودی انبار باید با خطا رد شود"""
        payload = {
            "product_id": self.variant_product.id,
            "variant_id": self.variant.id,
            "quantity": 5,  # موجودی ۳ است
        }
        response = self.client.post(self.add_item_url, payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("quantity", response.data)

    def test_add_same_product_accumulates_quantity(self):
        """افزودن مجدد همان کالا باید تعداد را جمع بزند"""
        payload = {
            "product_id": self.product.id,
            "variant_id": self.product_variant.id,
            "quantity": 2,
        }
        self.client.post(self.add_item_url, payload, format="json")
        response = self.client.post(self.add_item_url, payload, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        cart = Cart.objects.get(id=response.data["cart"]["id"])
        self.assertEqual(cart.items.count(), 1)
        self.assertEqual(cart.items.first().quantity, 4)

    def test_accumulated_quantity_cannot_exceed_stock(self):
        """مجموع دفعات افزودن نباید از موجودی انبار فراتر رود"""
        self.client.post(
            self.add_item_url,
            {"product_id": self.variant_product.id, "variant_id": self.variant.id, "quantity": 2},
            format="json",
        )
        response = self.client.post(
            self.add_item_url,
            {"product_id": self.variant_product.id, "variant_id": self.variant.id, "quantity": 2},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_update_cart_item_quantity(self):
        """تغییر تعداد آیتم با متد PATCH"""
        add_res = self.client.post(
            self.add_item_url,
            {"product_id": self.product.id, "variant_id": self.product_variant.id, "quantity": 2},
            format="json",
        )
        item = CartItem.objects.get(cart_id=add_res.data["cart"]["id"])

        update_url = reverse("orders:cart-manage-item", kwargs={"item_id": item.id})
        response = self.client.patch(update_url, {"quantity": 5}, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        item.refresh_from_db()
        self.assertEqual(item.quantity, 5)

    def test_delete_cart_item(self):
        """حذف ردیف از سبد با DELETE"""
        add_res = self.client.post(
            self.add_item_url,
            {"product_id": self.product.id, "variant_id": self.product_variant.id, "quantity": 1},
            format="json",
        )
        item = CartItem.objects.get(cart_id=add_res.data["cart"]["id"])

        delete_url = reverse("orders:cart-manage-item", kwargs={"item_id": item.id})
        response = self.client.delete(delete_url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(CartItem.objects.filter(id=item.id).exists())


class CouponAPITests(BaseOrderTestCase):
    """تست‌های اعمال و حذف کد تخفیف فاکتور"""

    def setUp(self):
        self.apply_url = reverse("orders:cart-apply-coupon")
        self.remove_url = reverse("orders:cart-remove-coupon")

        self.coupon = Discount.objects.create(
            title="تخفیف ویژه",
            code="OFF20",
            apply_type=Discount.ApplyType.CART,
            discount_type=Discount.DiscountType.PERCENTAGE,
            value=Decimal("20"),
            is_active=True,
        )

    def test_guest_cannot_apply_coupon(self):
        """کاربر مهمان اجازه اعمال کد تخفیف ندارد"""
        response = self.client.post(self.apply_url, {"code": "OFF20"}, format="json")
        self.assertIn(response.status_code, [status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN])

    def test_apply_coupon_success_for_authenticated_user(self):
        """اعمال موفق کد تخفیف توسط کاربر لاگین‌شده"""
        self.client.force_authenticate(user=self.user)
        self.client.post(
            reverse("orders:cart-add-item"),
            {"product_id": self.product.id, "variant_id": self.product_variant.id, "quantity": 1},
            format="json",
        )

        response = self.client.post(self.apply_url, {"code": "off20"}, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        cart = Cart.objects.get(user=self.user)
        self.assertEqual(cart.cart_discount, self.coupon)

    def test_remove_coupon_success(self):
        """حذف کوپن تخفیف اعمال‌شده"""
        self.client.force_authenticate(user=self.user)
        self.client.post(
            reverse("orders:cart-add-item"),
            {"product_id": self.product.id, "variant_id": self.product_variant.id, "quantity": 1},
            format="json",
        )
        self.client.post(self.apply_url, {"code": "OFF20"}, format="json")

        response = self.client.delete(self.remove_url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        cart = Cart.objects.get(user=self.user)
        self.assertIsNone(cart.cart_discount)


class OrderAPITests(BaseOrderTestCase):
    """تست‌های ایجاد سفارش و مشاهده لیست آن دقیقاً منطبق بر مدل Order"""

    def setUp(self):
        self.order_url = reverse("orders:order-list")

    def test_guest_cannot_checkout(self):
        """کاربر مهمان اجازه صدور سفارش ندارد"""
        response = self.client.post(self.order_url, {}, format="json")
        self.assertIn(response.status_code, [status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN])

    def test_checkout_with_empty_cart_fails(self):
        """ثبت سفارش با سبد خالی باید رد شود"""
        self.client.force_authenticate(user=self.user)
        payload = {
            "first_name": "مهدی",
            "last_name": "احمدی",
            "phone_number": "09121111111",
            "province": "تهران",
            "city": "تهران",
            "address": "خیابان آزادی، کوچه اول",
            "postal_code": "1234567890",
            "shipping_method": "post",
        }
        response = self.client.post(self.order_url, payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    @patch("apps.carts.views.create_pending_order")
    def test_checkout_calls_service_and_creates_order(self, mock_create_pending_order):
        """ثبت سفارش با متصل شدن به سرویس صدور سفارش"""
        self.client.force_authenticate(user=self.user)
        self.client.post(
            reverse("orders:cart-add-item"),
            {"product_id": self.product.id, "variant_id": self.product_variant.id, "quantity": 1},
            format="json",
        )

        # ساخت نمونه مدل Order دقیقاً با فیلدهای واقعی مدل شما
        fake_order = Order.objects.create(
            user=self.user,
            status=Order.OrderStatus.PENDING,
            total_price=Decimal("20000"),
            product_discount_amount=Decimal("0"),
            cart_discount_amount=Decimal("0"),
            shipping_cost=Decimal("0"),
            final_price=Decimal("20000"),
            full_name="مهدی احمدی",
            phone="09121111111",
            address="خیابان آزادی",
            postal_code="1234567890",
            shipping_method="post",
        )
        mock_create_pending_order.return_value = fake_order

        payload = {
            "first_name": "مهدی",
            "last_name": "احمدی",
            "phone_number": "09121111111",
            "province": "تهران",
            "city": "تهران",
            "address": "خیابان آزادی",
            "postal_code": "1234567890",
            "shipping_method": "post",
        }

        response = self.client.post(self.order_url, payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["order"]["id"], fake_order.id)
        mock_create_pending_order.assert_called_once()

    def test_user_can_only_see_their_own_orders(self):
        """کاربر فقط سفارش‌های متعلق به خودش را مشاهده می‌کند"""
        my_order = Order.objects.create(
            user=self.user,
            status=Order.OrderStatus.PENDING,
            total_price=Decimal("10000"),
            final_price=Decimal("10000"),
            full_name="مهدی احمدی",
            phone="09121111111",
            address="تهران",
            postal_code="1234567890",
            shipping_method="post",
        )
        Order.objects.create(
            user=self.other_user,
            status=Order.OrderStatus.PENDING,
            total_price=Decimal("20000"),
            final_price=Decimal("20000"),
            full_name="رضا محمدی",
            phone="09122222222",
            address="تهران",
            postal_code="9876543210",
            shipping_method="post",
        )

        self.client.force_authenticate(user=self.user)
        response = self.client.get(self.order_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        results = response.data.get("results", response.data)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["id"], my_order.id)
