from decimal import Decimal
from django.db import models
from django.core.validators import MinValueValidator, MaxValueValidator
from django.core.exceptions import ValidationError
from django.utils import timezone
from apps.products.models import Product, ProductVariant
from core import settings


# _________________________________________________ مدل تخفیف _____________________________________________________

class Discount(models.Model):
    class DiscountType(models.TextChoices):
        PERCENTAGE = 'percentage', 'درصدی'
        FIXED_AMOUNT = 'fixed_amount', 'مبلغ ثابت (تومان)'

    class ApplyType(models.TextChoices):
        PRODUCT = 'product', 'روی محصول (تخفیف مستقیم روی قیمت کالا)'
        CART = 'cart', 'روی کل فاکتور (کد تخفیف سبد خرید)'

    title = models.CharField(
        max_length=255,
        verbose_name='عنوان تخفیف',
        help_text='مثلاً: تخفیف بلک فرایدی یا حراج عینک‌های ریبن'
    )

    code = models.CharField(
        max_length=50,
        unique=True,
        null=True,
        blank=True,
        verbose_name='کد تخفیف',
        help_text='فقط برای تخفیف‌های فاکتور وارد شود. تخفیف‌های مستقیم محصول نیازی به کد ندارند.'
    )

    apply_type = models.CharField(
        max_length=20,
        choices=ApplyType.choices,
        default=ApplyType.CART,
        verbose_name='محل اعمال تخفیف',
    )

    discount_type = models.CharField(
        max_length=20,
        choices=DiscountType.choices,
        default=DiscountType.PERCENTAGE,
        verbose_name='نوع محاسبه تخفیف',
    )

    value = models.DecimalField(
        max_digits=12,
        decimal_places=0,
        validators=[MinValueValidator(1)],
        verbose_name='مقدار تخفیف',
        help_text='اگر درصدی است عددی بین ۱ تا ۱۰۰، و اگر مبلغ ثابت است مبلغ به تومان وارد شود.'
    )

    max_discount_amount = models.DecimalField(
        max_digits=12,
        decimal_places=0,
        null=True,
        blank=True,
        verbose_name='سقف مبلغ تخفیف (تومان)',
        help_text='اختیاری؛ فقط در تخفیف‌های درصدی کاربرد دارد (مثلاً ۲۰٪ تا سقف ۳۰۰ هزار تومان).',
    )

    products = models.ManyToManyField(
        Product,
        blank=True,
        related_name='discounts',
        verbose_name='محصولات مشمول تخفیف',
    )

    min_purchase_amount = models.DecimalField(
        max_digits=12,
        decimal_places=0,
        default=0,
        verbose_name='حداقل مبلغ خرید (تومان)',
    )

    usage_limit = models.PositiveIntegerField(
        null=True,
        blank=True,
        verbose_name='سقف استفاده کل',
        help_text='این کوپن در کل سایت چند بار می‌تواند مصرف شود؟ (خالی = نامحدود)'
    )

    user_usage_limit = models.PositiveIntegerField(
        default=1,
        verbose_name='سقف استفاده به ازای هر کاربر',
        help_text='هر کاربر مجاز است چند بار از این تخفیف استفاده کند؟ (پیش‌فرض: ۱ بار)'
    )

    used_count = models.PositiveIntegerField(
        default=0,
        editable=False,
        verbose_name='تعداد دفعات استفاده‌شده کل'
    )

    active_from = models.DateTimeField(
        null=True, blank=True, verbose_name='معتبر از تاریخ'
    )
    active_to = models.DateTimeField(
        null=True, blank=True, verbose_name='معتبر تا تاریخ'
    )
    is_active = models.BooleanField(default=True, verbose_name='فعال')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='تاریخ ایجاد')

    class Meta:
        verbose_name = 'تخفیف'
        verbose_name_plural = 'تخفیف‌ها'

    def __str__(self):
        if self.code:
            return f"{self.title} ({self.code})"
        return f"{self.title} [تخفیف محصول]"

    def clean(self):
        super().clean()
        if self.apply_type == self.ApplyType.CART and not self.code:
            raise ValidationError({
                'code': 'برای تخفیف‌های روی فاکتور، وارد کردن «کد تخفیف» الزامی است.'
            })

        if self.discount_type == self.DiscountType.PERCENTAGE and self.value > 100:
            raise ValidationError({
                'value': 'درصد تخفیف نمی‌تواند بیشتر از ۱۰۰ باشد.'
            })

    def is_valid_for_cart(self, user, total_amount):
        """بررسی جامع برای اعمال کد روی سبد خرید"""
        now = timezone.now()
        if not self.is_active:
            return False, "این کد تخفیف غیرفعال است."
        if self.active_from and now < self.active_from:
            return False, "مهلت استفاده از این کد تخفیف هنوز آغاز نشده است."
        if self.active_to and now > self.active_to:
            return False, "مهلت استفاده از این کد تخفیف به پایان رسیده است."
        if self.usage_limit and self.used_count >= self.usage_limit:
            return False, "ظرفیت استفاده از این کد تخفیف به اتمام رسیده است."
        if total_amount < self.min_purchase_amount:
            return False, f"حداقل مبلغ خرید برای استفاده از این کد {self.min_purchase_amount:,.0f} تومان است."

        if user and user.is_authenticated:
            user_used = self.usages.filter(user=user).count()
            if user_used >= self.user_usage_limit:
                return False, f"شما قبلاً سقف مجاز ({self.user_usage_limit} بار) از این کد استفاده کرده‌اید."
        return True, "معتبر است."

    def calculate_discount(self, total_amount):
        """محاسبه مبلغ تخفیف بر اساس مقدار فاکتور"""
        if self.discount_type == self.DiscountType.PERCENTAGE:
            discount = (Decimal(total_amount) * Decimal(self.value)) / Decimal(100)
            if self.max_discount_amount and discount > self.max_discount_amount:
                discount = Decimal(self.max_discount_amount)
            return discount
        else:
            return min(Decimal(self.value), Decimal(total_amount))


# _________________________________________________ سبد خرید _____________________________________________________

class Cart(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='carts',
        verbose_name='کاربر',
    )
    session_key = models.CharField(
        max_length=255, null=True, blank=True, db_index=True, verbose_name='شناسه جلسه مهمان'
    )
    cart_discount = models.ForeignKey(
        Discount,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        limit_choices_to={'apply_type': Discount.ApplyType.CART},
        verbose_name='تخفیف روی فاکتور',
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='تاریخ ایجاد')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='تاریخ بروزرسانی')

    class Meta:
        verbose_name = "سبد خرید"
        verbose_name_plural = "سبدهای خرید"
        constraints = [
            models.UniqueConstraint(
                fields=["user"],
                condition=models.Q(user__isnull=False),
                name="unique_user_cart",
            ),
            models.UniqueConstraint(
                fields=["session_key"],
                condition=models.Q(user__isnull=True, session_key__isnull=False),
                name="unique_guest_session_cart",
            ),
        ]

    def __str__(self):
        return f'سبد خرید #{self.id} - {self.user or self.session_key}'

    def clean(self):
        super().clean()
        if not self.user and not self.session_key:
            raise ValidationError("سبد خرید باید یا کاربر داشته باشد یا شناسه نشست (session_key).")

    @property
    def total_items_count(self):
        """مجموع تعداد اقلام داخل سبد"""
        return sum(item.quantity for item in self.items.all())

    @property
    def raw_total_price(self):
        """مجموع قیمت اقلام بر اساس قیمت اصلی (بدون هیچ تخفیفی)"""
        return sum(item.raw_total_price for item in self.items.all())

    @property
    def total_product_discount(self):
        """مجموع تخفیف‌های مستقیم اعمال‌شده روی کالاها"""
        return sum(item.total_discount for item in self.items.all())

    @property
    def subtotal_price(self):
        """مجموع قیمت اقلام پس از کسر تخفیف‌های مستقیم کالاها"""
        return sum(item.final_total_price for item in self.items.all())

    @property
    def cart_discount_amount(self):
        """مبلغ تخفیف کوپن فاکتور"""
        if self.cart_discount:
            is_valid, _ = self.cart_discount.is_valid_for_cart(self.user, self.subtotal_price)
            if is_valid:
                return self.cart_discount.calculate_discount(self.subtotal_price)
        return Decimal(0)

    @property
    def final_total_price(self):
        """مبلغ نهایی قابل پرداخت سبد خرید"""
        total = self.subtotal_price - self.cart_discount_amount
        return max(Decimal(0), total)


class CartItem(models.Model):
    cart = models.ForeignKey(
        Cart,
        on_delete=models.CASCADE,
        related_name='items',
        verbose_name='سبد خرید',
    )
    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, verbose_name='محصول'
    )
    variant = models.ForeignKey(
        ProductVariant,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        verbose_name='نوع/متغیر محصول',
    )
    quantity = models.PositiveIntegerField(
        default=1,
        validators=[MinValueValidator(1)],
        verbose_name='تعداد'
    )

    class Meta:
        verbose_name = 'آیتم سبد خرید'
        verbose_name_plural = 'آیتم‌های سبد خرید'
        constraints = [
            # حالت اول: محصولاتی که واریانت دارند
            models.UniqueConstraint(
                fields=['cart', 'product', 'variant'],
                condition=models.Q(variant__isnull=False),
                name='unique_cart_product_with_variant'
            ),
            # حالت دوم: محصولاتی که ساده هستند و واریانت ندارند
            models.UniqueConstraint(
                fields=['cart', 'product'],
                condition=models.Q(variant__isnull=True),
                name='unique_cart_product_simple'
            ),
        ]

    def __str__(self):
        return f'{self.quantity} عدد از {self.product.title}'

    @property
    def unit_price(self):
        """قیمت پایه واحد محصول یا واریانت"""
        if self.variant and hasattr(self.variant, 'price') and self.variant.price:
            return self.variant.price
        return self.product.price

    @property
    def unit_discounted_price(self):
        """قیمت نهایی هر واحد (با احتساب تخفیف مستقیم محصول اگر متدی در مدل داری)"""
        # اگر در مدل Product یا ProductVariant متدی مثل get_final_price داری:
        if hasattr(self.product, 'get_final_price'):
            return self.product.get_final_price()
        return self.unit_price

    @property
    def raw_total_price(self):
        return self.unit_price * self.quantity

    @property
    def final_total_price(self):
        return self.unit_discounted_price * self.quantity

    @property
    def total_discount(self):
        return self.raw_total_price - self.final_total_price


# _________________________________________________ سفارش و پرداخت _____________________________________________________

class Order(models.Model):
    class OrderStatus(models.TextChoices):
        PENDING = 'pending', 'در انتظار پرداخت'
        PAID = 'paid', 'پرداخت‌شده'
        CANCELLED = 'cancelled', 'لغوشده'
        POSTED = 'posted', 'ارسال‌شده'


    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='orders',
        verbose_name='کاربر',
    )
    status = models.CharField(
        max_length=20,
        choices=OrderStatus.choices,
        default=OrderStatus.PENDING,
        verbose_name='وضعیت سفارش',
    )
    paid_at = models.DateTimeField(null=True, blank=True, verbose_name="تاریخ پرداخت")

    # مبالغ مالی
    total_price = models.DecimalField(
        max_digits=12, decimal_places=0, verbose_name='مجموع کل (بدون تخفیف)'
    )
    product_discount_amount = models.DecimalField(
        max_digits=12,
        decimal_places=0,
        default=0,
        verbose_name='مجموع تخفیف محصولات',
    )
    shipping_cost = models.DecimalField(
        max_digits=12, decimal_places=0, default=0, verbose_name="هزینه ارسال"
    )
    cart_discount_amount = models.DecimalField(
        max_digits=12,
        decimal_places=0,
        default=0,
        verbose_name='تخفیف روی کل فاکتور',
    )
    final_price = models.DecimalField(
        max_digits=12, decimal_places=0, verbose_name='مبلغ قابل پرداخت نهایی'
    )
    SHIPPING_METHOD_CHOICES = [
        ("post", "پست"),
        ("tipax", "تیپاکس"),
        ("chapar", "چاپار"),
        ("peyk", "پیک"),
    ]

    shipping_method = models.CharField(
        "روش ارسال",
        max_length=20,
        choices=SHIPPING_METHOD_CHOICES,
        null=True,
        blank=True,
    )
    # اطلاعات ارسال و آدرس
    full_name = models.CharField(max_length=255, verbose_name='نام گیرنده')
    phone = models.CharField(max_length=15, verbose_name='شماره تماس')
    address = models.TextField(verbose_name='آدرس پستی')
    postal_code = models.CharField(max_length=20, verbose_name='کد پستی')

    # پیگیری بانکی و تخفیف
    cart_discount = models.ForeignKey(
        Discount,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="تخفیف اعمال‌شده روی سفارش",
    )
    tracking_code = models.CharField(
        max_length=100, null=True, blank=True, verbose_name="شناسه رهگیری بانکی (RefID)"
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='تاریخ ثبت سفارش')

    class Meta:
        verbose_name = 'سفارش'
        verbose_name_plural = 'سفارش‌ها'

    def __str__(self):
        return f'سفارش #{self.id} - {self.user}'
    @property
    def latest_payment(self):
        """آخرین پرداخت ثبت‌شده برای این سفارش"""
        return self.payments.order_by("-id").first()

    @property
    def successful_payment(self):
        """پرداخت موفق (اگر فیلد وضعیتی مثل is_successful یا status دارید)"""
        return self.payments.filter(status="success").first()  # نام وضعیت را متناسب با مدل Payment بگذارید


class OrderItem(models.Model):
    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="items",
        verbose_name="سفارش",
    )
    variant = models.ForeignKey(
        ProductVariant,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="order_items",
        verbose_name="واریانت محصول",
    )
    product = models.ForeignKey(
        Product,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="order_items",
        verbose_name="محصول",
    )
    product_title = models.CharField(
        max_length=255, verbose_name="عنوان محصول در زمان خرید"
    )
    variant_title = models.CharField(
        max_length=255, blank=True, null=True, verbose_name="مشخصه متغیر"
    )
    unit_price = models.DecimalField(
        max_digits=12, decimal_places=0, verbose_name="قیمت واحد"
    )
    quantity = models.PositiveIntegerField(verbose_name="تعداد")
    total_price = models.DecimalField(
        max_digits=12, decimal_places=0, verbose_name="قیمت کل"
    )
    discount_amount = models.DecimalField(
        max_digits=12,
        decimal_places=0,
        default=0,
        verbose_name="تخفیف اعمال شده روی این آیتم",
    )

    class Meta:
        verbose_name = "آیتم سفارش"
        verbose_name_plural = "آیتم‌های سفارش"

    def __str__(self):
        return f"{self.quantity}x {self.product_title} در سفارش #{self.order.id}"


# _________________________________________________ تاریخچه استفاده _____________________________________________________

class UserDiscountUsage(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="discount_usages",
        verbose_name="کاربر",
    )
    discount = models.ForeignKey(
        Discount,
        on_delete=models.CASCADE,
        related_name="usages",
        verbose_name="کد تخفیف",
    )
    order = models.ForeignKey(
        Order,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="discount_usages",
        verbose_name="سفارش",
    )
    used_at = models.DateTimeField(auto_now_add=True, verbose_name="تاریخ استفاده")

    class Meta:
        verbose_name = "استفاده از کد تخفیف"
        verbose_name_plural = "تاریخچه استفاده از کدهای تخفیف"

    def __str__(self):
        return f"{self.user} - {self.discount.title}"