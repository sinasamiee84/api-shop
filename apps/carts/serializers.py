from decimal import Decimal
from rest_framework import serializers

from apps.products.models import Product, ProductVariant
from .models import Cart, CartItem, Discount, Order, OrderItem
from .services import (
    get_stock,
    build_cart_summary,
    SHIPPING_METHOD_CHOICES,
)


# =====================================================================
# 1. سریالایزرهای آیتم‌های سبد خرید (CartItem)
# =====================================================================

class CartItemSerializer(serializers.ModelSerializer):
    """نمایش یک ردیف کالا در سبد خرید با جزئیات کامل"""
    product_title = serializers.CharField(source='product.title', read_only=True)
    product_slug = serializers.CharField(source='product.slug', read_only=True)
    product_image = serializers.SerializerMethodField()
    variant_title = serializers.SerializerMethodField()
    unit_price = serializers.DecimalField(max_digits=12, decimal_places=0, read_only=True)
    raw_total_price = serializers.DecimalField(max_digits=12, decimal_places=0, read_only=True)
    final_total_price = serializers.DecimalField(max_digits=12, decimal_places=0, read_only=True)
    total_discount = serializers.DecimalField(max_digits=12, decimal_places=0, read_only=True)
    available_stock = serializers.SerializerMethodField()

    class Meta:
        model = CartItem
        fields = [
            'id',
            'product',
            'product_title',
            'product_slug',
            'product_image',
            'variant',
            'variant_title',
            'quantity',
            'unit_price',
            'raw_total_price',
            'final_total_price',
            'total_discount',
            'available_stock',
        ]

    def get_product_image(self, obj):
        image = getattr(obj.product, 'main_image', None) or getattr(obj.product, 'image', None)
        if image:
            request = self.context.get('request')
            return request.build_absolute_uri(image.url) if request else image.url
        return None

    def get_variant_title(self, obj):
        return str(obj.variant) if obj.variant else None

    def get_available_stock(self, obj):
        return get_stock(obj.product, obj.variant)


class AddToCartSerializer(serializers.Serializer):
    """سریالایزر افزودن کالا به سبد خرید"""
    product_id = serializers.IntegerField()
    variant_id = serializers.IntegerField(required=False, allow_null=True)
    quantity = serializers.IntegerField(default=1, min_value=1)

    def validate(self, attrs):
        product_id = attrs.get('product_id')
        variant_id = attrs.get('variant_id')
        quantity = attrs.get('quantity')

        try:
            product = Product.objects.get(pk=product_id, is_active=True)
        except Product.DoesNotExist:
            raise serializers.ValidationError({"product_id": "محصول مورد نظر یافت نشد یا غیرفعال است."})

        variant = None
        if variant_id:
            try:
                variant = ProductVariant.objects.get(pk=variant_id, product=product)
            except ProductVariant.DoesNotExist:
                raise serializers.ValidationError({"variant_id": "واریانت انتخاب‌شده برای این محصول معتبر نیست."})

        stock = get_stock(product, variant)
        if stock <= 0:
            raise serializers.ValidationError("این محصول در حال حاضر در انبار موجود نیست.")

        if quantity > stock:
            raise serializers.ValidationError({
                "quantity": f"تعداد درخواستی بیشتر از موجودی انبار ({stock} عدد) است."
            })

        attrs['product'] = product
        attrs['variant'] = variant
        return attrs


class UpdateCartItemQuantitySerializer(serializers.Serializer):
    """سریالایزر تغییر تعداد کالا در سبد"""
    quantity = serializers.IntegerField(min_value=1)

    def validate_quantity(self, value):
        cart_item = self.context.get('cart_item')
        if cart_item:
            stock = get_stock(cart_item.product, cart_item.variant)
            if value > stock:
                raise serializers.ValidationError(f"موجودی انبار فقط {stock} عدد است.")
        return value


# =====================================================================
# 2. سریالایزر کد تخفیف (Discount Coupon)
# =====================================================================

class ApplyCouponSerializer(serializers.Serializer):
    """سریالایزر اعمال یا بررسی کد تخفیف روی فاکتور"""
    code = serializers.CharField(max_length=50, trim_whitespace=True)

    def validate_code(self, value):
        try:
            discount = Discount.objects.get(
                code__iexact=value,
                apply_type=Discount.ApplyType.CART,
                is_active=True,
            )
        except Discount.DoesNotExist:
            raise serializers.ValidationError("کد تخفیف واردشده نامعتبر است.")

        self.context['discount'] = discount
        return value


# =====================================================================
# 3. سریالایزر خلاصه و فاکتور سبد خرید (Cart Detail & Summary)
# =====================================================================

class CartSummaryLineSerializer(serializers.Serializer):
    """ردیف‌های محاسباتی سبد خرید مطابق خروجی build_cart_summary"""
    item_id = serializers.IntegerField(source='item.id')
    product_title = serializers.CharField(source='product.title')
    variant_title = serializers.SerializerMethodField()
    quantity = serializers.IntegerField()
    unit_price = serializers.DecimalField(max_digits=12, decimal_places=0)
    line_subtotal = serializers.DecimalField(max_digits=12, decimal_places=0)
    product_discount_amount = serializers.DecimalField(max_digits=12, decimal_places=0)
    line_total = serializers.DecimalField(max_digits=12, decimal_places=0)

    def get_variant_title(self, obj):
        return str(obj['variant']) if obj.get('variant') else None


class CartDetailSerializer(serializers.ModelSerializer):
    """نمایش جامع سبد خرید به همراه فاکتور محاسبه‌شده و تخفیف‌ها"""
    items = CartItemSerializer(many=True, read_only=True)
    summary = serializers.SerializerMethodField()
    applied_coupon = serializers.SerializerMethodField()
    total_items_count = serializers.SerializerMethodField()

    class Meta:
        model = Cart
        fields = [
            'id',
            'total_items_count',
            'applied_coupon',
            'items',
            'summary',
        ]

    def get_summary(self, obj):
        request = self.context.get('request')
        user = request.user if request and request.user.is_authenticated else None
        return build_cart_summary(obj, user=user)

    def get_applied_coupon(self, obj):
        if obj.cart_discount:
            return {
                'id': obj.cart_discount.id,
                'code': obj.cart_discount.code,
                'title': obj.cart_discount.title,
                'discount_type': obj.cart_discount.discount_type,
                'value': obj.cart_discount.value,
            }
        return None

    def get_total_items_count(self, obj):
        return sum(item.quantity for item in obj.items.all())


# =====================================================================
# 4. سریالایزرهای سفارش (Order & Checkout)
# =====================================================================

class CreateOrderSerializer(serializers.Serializer):
    """ثبت اطلاعات ارسال و نهایی‌سازی سفارش"""
    first_name = serializers.CharField(max_length=100)
    last_name = serializers.CharField(max_length=100)
    phone_number = serializers.CharField(max_length=15)
    province = serializers.CharField(max_length=100)
    city = serializers.CharField(max_length=100)
    address = serializers.CharField(max_length=500)
    postal_code = serializers.CharField(max_length=20)
    shipping_method = serializers.ChoiceField(choices=SHIPPING_METHOD_CHOICES)
    customer_note = serializers.CharField(required=False, allow_blank=True, max_length=500)


class OrderItemDetailSerializer(serializers.ModelSerializer):
    product_title = serializers.CharField(source='product.title', read_only=True)
    variant_title = serializers.SerializerMethodField()

    class Meta:
        model = OrderItem
        fields = [
            'id',
            'product',
            'product_title',
            'variant',
            'variant_title',
            'quantity',
            'unit_price',
            'discount_amount',
            'total_price',  # ✅ اصلاح شد (به‌جای final_price)
        ]

    def get_variant_title(self, obj):
        return str(obj.variant) if obj.variant else None


class OrderListSerializer(serializers.ModelSerializer):
    order_number = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = [
            "id",
            "order_number",
            "status",
            "total_price",
            "final_price",
            "created_at",
        ]

    def get_order_number(self, obj):
        return f"ORD-{obj.id}"


class OrderDetailSerializer(serializers.ModelSerializer):
    order_number = serializers.SerializerMethodField()
    items = OrderItemDetailSerializer(many=True, read_only=True)  # ✅ نام کلاس اصلاح شد

    class Meta:
        model = Order
        fields = [
            "id",
            "order_number",
            "status",
            "paid_at",
            "total_price",
            "product_discount_amount",
            "shipping_cost",
            "cart_discount_amount",
            "final_price",
            "shipping_method",
            "full_name",
            "phone",
            "address",
            "postal_code",
            "tracking_code",
            "created_at",
            "items",
        ]

    def get_order_number(self, obj):
        return f"ORD-{obj.id}"
