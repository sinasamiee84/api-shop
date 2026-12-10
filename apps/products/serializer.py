from rest_framework import serializers
from .models import Category, Brand, Product, ProductVariant, ProductImage


# ==========================================
# 1. Category & Brand Serializers
# ==========================================

class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ('id', 'title', 'slug')


class BrandSerializer(serializers.ModelSerializer):
    class Meta:
        model = Brand
        fields = ('id', 'title')


# ==========================================
# 2. Variant & Image Serializers
# ==========================================

class ProductImageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductImage
        fields = ('id', 'image', 'alt_text')


class ProductVariantSerializer(serializers.ModelSerializer):
    is_in_stock = serializers.BooleanField(read_only=True)

    class Meta:
        model = ProductVariant
        fields = ('id', 'name', 'sku', 'price', 'stock', 'image', 'is_in_stock')


# ==========================================
# 3. Product Serializers (List vs Detail)
# ==========================================

class ProductListSerializer(serializers.ModelSerializer):
    """مخصوص صفحه اصلی یا دسته‌بندی‌ها (کارت‌های سبک محصول)"""
    category = serializers.CharField(source='category.title', read_only=True)
    brand = serializers.CharField(source='brand.title', default=None, read_only=True)
    min_price = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = ('id', 'title', 'slug', 'category', 'brand', 'cover_image', 'min_price')

    def get_min_price(self, obj):
        # پیدا کردن کمترین قیمت بین واریانت‌های موجود
        variants = obj.variants.filter(is_active=True, stock__gt=0)
        if variants.exists():
            return min(v.price for v in variants)
        return None


class ProductDetailSerializer(serializers.ModelSerializer):
    """مخصوص صفحه تکیِ خرید محصول (کامل با گالری و واریانت‌ها)"""
    category = CategorySerializer(read_only=True)
    brand = BrandSerializer(read_only=True)

    # اینجا جادو اتفاق می‌افتد: استفاده از related_name مدل‌ها!
    images = ProductImageSerializer(many=True, read_only=True)
    variants = ProductVariantSerializer(many=True, read_only=True)

    class Meta:
        model = Product
        fields = (
            'id',
            'title',
            'slug',
            'description',
            'cover_image',
            'category',
            'brand',
            'images',  # گالری تصاویر
            'variants',  # واریانت‌ها (رنگ، سایز، موجودی و قیمت)
            'created_at',
        )
class ProductWriteSerializer(serializers.ModelSerializer):
    """مخصوص ادمین برای ایجاد یا ویرایش محصول (POST / PUT / PATCH)"""
    class Meta:
        model = Product
        fields = (
            'id',
            'title',
            'slug',
            'description',
            'cover_image',
            'category',  # اینجا آی‌دی دسته‌بندی دریافت می‌شود (مثلاً 1)
            'brand',     # آی‌دی برند (مثلاً 2)
            'is_active',
        )