from django.core.validators import MinValueValidator
from django.db import models


class Category(models.Model):
    title = models.CharField(
        max_length=100,
        unique=True,
        verbose_name="نام دسته‌بندی",
    )
    slug = models.SlugField(
        max_length=120,
        unique=True,
        allow_unicode=True,
        verbose_name="شناسهٔ URL",
    )

    class Meta:
        verbose_name = "دسته‌بندی"
        verbose_name_plural = "دسته‌بندی‌ها"
        ordering = ["title"]

    def __str__(self):
        return self.title


class Brand(models.Model):
    title = models.CharField(
        max_length=100,
        unique=True,
        verbose_name="نام برند",
    )

    class Meta:
        verbose_name = "برند"
        verbose_name_plural = "برندها"
        ordering = ["title"]

    def __str__(self):
        return self.title


class Product(models.Model):
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="products",
        verbose_name="دسته‌بندی",
    )
    brand = models.ForeignKey(
        Brand,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="products",
        verbose_name="برند",
    )

    title = models.CharField(
        max_length=200,
        verbose_name="نام محصول",
    )
    slug = models.SlugField(
        max_length=220,
        unique=True,
        allow_unicode=True,
        verbose_name="شناسهٔ URL",
    )
    description = models.TextField(
        blank=True,
        verbose_name="توضیحات",
    )

    # تصویر شاخص محصول؛ عکس‌های بیشتر در ProductImage نگه‌داری می‌شوند.
    cover_image = models.ImageField(
        upload_to="products/covers/",
        blank=True,
        null=True,
        verbose_name="تصویر اصلی",
    )

    is_active = models.BooleanField(
        default=True,
        verbose_name="فعال",
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="زمان ایجاد",
    )
    updated_at = models.DateTimeField(
        auto_now=True,
        verbose_name="آخرین به‌روزرسانی",
    )

    class Meta:
        verbose_name = "محصول"
        verbose_name_plural = "محصولات"
        ordering = ["-created_at"]

    def __str__(self):
        return self.title


class ProductVariant(models.Model):
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="variants",
        verbose_name="محصول",
    )

    # مثل «آبی»، «مشکی»، «۸۰ برگ» یا «بستهٔ ۱۰ عددی»
    name = models.CharField(
        max_length=150,
        verbose_name="مشخصات واریانت",
    )

    # کد یکتای همین نوع/واریانت از محصول
    sku = models.CharField(
        max_length=64,
        unique=True,
        verbose_name="کد کالا",
    )

    price = models.DecimalField(
        max_digits=12,
        decimal_places=0,
        validators=[MinValueValidator(0)],
        verbose_name="قیمت (تومان)",
    )

    # موجودی هر واریانت جداگانه است.
    stock = models.PositiveIntegerField(
        default=0,
        verbose_name="موجودی",
    )

    # اختیاری است؛ مثلاً برای نمایش تصویر خودکار آبی.
    image = models.ImageField(
        upload_to="products/variants/",
        blank=True,
        null=True,
        verbose_name="تصویر واریانت",
    )

    is_active = models.BooleanField(
        default=True,
        verbose_name="فعال",
    )

    class Meta:
        verbose_name = "واریانت محصول"
        verbose_name_plural = "واریانت‌های محصول"
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["product", "name"],
                name="unique_variant_name_per_product",
            ),
        ]

    def __str__(self):
        return f"{self.product.title} - {self.name}"

    @property
    def is_in_stock(self):
        return self.is_active and self.stock > 0


class ProductImage(models.Model):
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="images",
        verbose_name="محصول",
    )
    image = models.ImageField(
        upload_to="products/gallery/",
        verbose_name="تصویر",
    )
    alt_text = models.CharField(
        max_length=150,
        blank=True,
        verbose_name="توضیح تصویر",
    )
    sort_order = models.PositiveSmallIntegerField(
        default=0,
        verbose_name="ترتیب نمایش",
    )

    class Meta:
        verbose_name = "تصویر محصول"
        verbose_name_plural = "تصاویر محصول"
        ordering = ["sort_order", "id"]

    def __str__(self):
        return f"تصویر {self.product.title} - {self.pk}"
