from decimal import Decimal
from django.db import transaction
from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.products.models import Product, ProductVariant
from .models import Cart, CartItem, Discount, Order, OrderItem, UserDiscountUsage


SHIPPING_METHOD_CHOICES = [
    ("post", "پست پیشتاز"),
    ("tipax", "تیپاکس"),
    ("chapar", "چاپار"),
    ("peyk", "پیک موتوری"),
]


def get_stock(product, variant=None):
    """
    دریافت موجودی انبار:
    چون در ساختار شما قیمت و موجودی در ProductVariant است.
    """
    if variant is not None:
        return getattr(variant, "stock", 0)
    # اگر کالایی بدون واریانت باشد یا از فیلد مستقیم کالا استفاده کند:
    return getattr(product, "stock", 0)


def get_or_create_cart(request):
    """
    دریافت یا ساخت سبد خرید:
    - اگر کاربر لاگین باشد -> بر اساس user
    - اگر مهمان باشد -> بر اساس session_key
    """
    if request.user.is_authenticated:
        cart, _ = Cart.objects.get_or_create(user=request.user)
        return cart

    # کاربر مهمان:
    if not request.session.session_key:
        request.session.save()
    session_key = request.session.session_key
    cart, _ = Cart.objects.get_or_create(session_key=session_key)
    return cart


def build_cart_summary(cart=None, user=None, *args, **kwargs):
    """
    تولید خلاصه وضعیت مالی و اقلام سبد خرید برای ارسال به فرانت‌اند
    """
    if not cart:
        return {
            "id": None,
            "items": [],
            "total_items_count": 0,
            "raw_total_price": 0,
            "total_product_discount": 0,
            "subtotal_price": 0,
            "cart_discount_amount": 0,
            "final_total_price": 0,
            "cart_discount": None,
        }

    items_data = []
    # بهینه‌سازی با select_related
    items = cart.items.select_related("product", "variant").all()

    for item in items:
        unit_price = item.unit_price or Decimal("0")
        raw_total = item.raw_total_price
        final_total = item.final_total_price
        discount = item.total_discount

        items_data.append({
            "id": item.id,
            "product_id": item.product_id,
            "product_title": item.product.title,
            "variant_id": item.variant_id,
            "variant_title": item.variant.name if item.variant else None,
            "quantity": item.quantity,
            "unit_price": unit_price,
            "raw_total_price": raw_total,
            "total_discount": discount,
            "final_total_price": final_total,
            "available_stock": get_stock(item.product, item.variant),
        })

    return {
        "id": cart.id,
        "items": items_data,
        "total_items_count": cart.total_items_count,
        "raw_total_price": cart.raw_total_price,
        "total_product_discount": cart.total_product_discount,
        "subtotal_price": cart.subtotal_price,
        "cart_discount_amount": cart.cart_discount_amount,
        "final_total_price": cart.final_total_price,
        "cart_discount": {
            "code": cart.cart_discount.code,
            "title": cart.cart_discount.title,
            "discount_type": cart.cart_discount.discount_type,
            "value": cart.cart_discount.value,
        } if cart.cart_discount else None,
    }


@transaction.atomic
def create_pending_order(user, cart, checkout_data):
    """
    تبدیل سبد خرید به رکورد Order و OrderItem در دیتابیس
    """
    if not cart or cart.items.count() == 0:
        raise ValidationError("سبد خرید شما خالی است.")

    # ۱. اعتبارسنجی موجودی انبار تمام اقلام قبل از ثبت سفارش
    for item in cart.items.select_related("product", "variant"):
        stock = get_stock(item.product, item.variant)
        if item.quantity > stock:
            title = f"{item.product.title} ({item.variant.name})" if item.variant else item.product.title
            raise ValidationError(f"موجودی کالای «{title}» کافی نیست (موجودی: {stock} عدد).")

    # ۲. محاسبه مبالغ
    total_price = cart.raw_total_price
    product_discount = cart.total_product_discount
    cart_discount_amount = cart.cart_discount_amount
    final_price = cart.final_total_price

    # ۳. ثبت سفارش اصلی
    full_name = f"{checkout_data.get('first_name', '')} {checkout_data.get('last_name', '')}".strip()
    order = Order.objects.create(
        user=user,
        status=Order.OrderStatus.PENDING,
        total_price=total_price,
        product_discount_amount=product_discount,
        cart_discount_amount=cart_discount_amount,
        shipping_cost=Decimal("0"),  # یا محاسبه هزینه ارسال
        final_price=final_price,
        shipping_method=checkout_data.get("shipping_method", "post"),
        full_name=full_name or user.get_full_name() or "مشتری",
        phone=checkout_data.get("phone_number", getattr(user, "phone_number", "")),
        address=checkout_data.get("address", ""),
        postal_code=checkout_data.get("postal_code", ""),
        cart_discount=cart.cart_discount,
    )

    # ۴. انتقال اقلام به OrderItem و کسر از انبار
    for item in cart.items.select_related("product", "variant"):
        OrderItem.objects.create(
            order=order,
            product=item.product,
            variant=item.variant,
            product_title=item.product.title,
            variant_title=item.variant.name if item.variant else "",
            unit_price=item.unit_price,
            quantity=item.quantity,
            total_price=item.final_total_price,
            discount_amount=item.total_discount,
        )

        # کسر از موجودی انبار
        if item.variant:
            item.variant.stock = max(0, item.variant.stock - item.quantity)
            item.variant.save(update_fields=["stock"])

    # ۵. ثبت تاریخچه استفاده از کوپن (در صورت وجود)
    if cart.cart_discount:
        UserDiscountUsage.objects.create(
            user=user,
            discount=cart.cart_discount,
            order=order,
        )
        cart.cart_discount.used_count += 1
        cart.cart_discount.save(update_fields=["used_count"])

    # ۶. خالی کردن سبد خرید بعد از ثبت موفق
    cart.items.all().delete()
    cart.cart_discount = None
    cart.save(update_fields=["cart_discount"])

    return order
def get_cart_for_request(request, create=False):
    """
    دریافت سبد خرید بر اساس لاگین یا Session کاربر
    """
    if request.user.is_authenticated:
        if create:
            cart, _ = Cart.objects.get_or_create(user=request.user)
            return cart
        return Cart.objects.filter(user=request.user).first()

    # کاربر مهمان با session_key
    if not request.session.session_key:
        if not create:
            return None
        request.session.save()

    session_key = request.session.session_key
    if create:
        cart, _ = Cart.objects.get_or_create(session_key=session_key)
        return cart
    return Cart.objects.filter(session_key=session_key).first()


import inspect

def validate_discount_for_user(discount, user, cart=None):
    """
    اعتبارسنجی جامع تخفیف:
    هماهنگ با فیلدهای مدل و متد is_valid_for_cart
    """
    now = timezone.now()

    # ۱. فعال بودن
    if not getattr(discount, 'is_active', True):
        raise ValidationError("این کد تخفیف فعال نیست.")

    # ۲. بررسی تاریخ شروع
    start = getattr(discount, 'valid_from', None) or getattr(discount, 'start_date', None)
    if start and start > now:
        raise ValidationError("زمان استفاده از این کد تخفیف هنوز شروع نشده است.")

    # ۳. بررسی تاریخ پایان
    end = getattr(discount, 'valid_to', None) or getattr(discount, 'end_date', None)
    if end and end < now:
        raise ValidationError("مهلت استفاده از این کد تخفیف به پایان رسیده است.")

    # ۴. بررسی سقف کل استفاده
    usage_limit = getattr(discount, 'usage_limit', None)
    used_count = getattr(discount, 'used_count', 0)
    if usage_limit is not None and used_count >= usage_limit:
        raise ValidationError("ظرفیت استفاده از این کد تخفیف تکمیل شده است.")

    # ۵. بررسی محدودیت به ازای هر کاربر
    user_limit = getattr(discount, 'user_limit', None)
    if user and user.is_authenticated and user_limit is not None:
        user_usages = UserDiscountUsage.objects.filter(user=user, discount=discount).count()
        if user_usages >= user_limit:
            raise ValidationError("شما قبلاً از حداکثر سقف مجاز این کد تخفیف استفاده کرده‌اید.")

    # ۶. بررسی متد اختصاصی is_valid_for_cart بر اساس امضای واقعی تابع
    if hasattr(discount, 'is_valid_for_cart'):
        # محاسبه مبلغ کل سبد جهت ارسال به عنوان total_amount
        total_amount = Decimal("0")
        if cart:
            total_amount = getattr(cart, 'subtotal_price', None) or getattr(cart, 'raw_total_price', Decimal("0"))

        func = discount.is_valid_for_cart
        sig = inspect.signature(func)
        kwargs = {}

        # تزریق هوشمند پارامترها بر اساس نام‌های مورد انتظار تابع
        for param_name in sig.parameters.keys():
            if param_name in ('total_amount', 'amount', 'total_price'):
                kwargs[param_name] = total_amount
            elif param_name == 'user':
                kwargs[param_name] = user
            elif param_name == 'cart':
                kwargs[param_name] = cart

        try:
            # اگر پارامترها با نام پاس نشدند، تلاش به صورت positional
            if kwargs:
                result = func(**kwargs)
            else:
                result = func(total_amount)
        except Exception:
            # در بدترین حالت پاس دادن total_amount و user به شکل موقعیتی
            try:
                result = func(total_amount, user=user)
            except Exception:
                result = func(total_amount)

        # بررسی خروجی متد
        if isinstance(result, tuple):
            is_valid = result[0]
            reason = result[1] if len(result) > 1 and result[1] else "شرایط استفاده از این کد تخفیف برقرار نیست."
            if not is_valid:
                raise ValidationError(reason)
        elif result is False:
            raise ValidationError("مبلغ سبد خرید یا شرایط لازم برای این کد تخفیف کافی نیست.")

