from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from drf_spectacular.utils import extend_schema, OpenApiResponse

from .models import Cart, CartItem, Order
from .serializers import (
    AddToCartSerializer,
    ApplyCouponSerializer,
    CartDetailSerializer,
    CreateOrderSerializer,
    OrderDetailSerializer,
    OrderListSerializer,
    UpdateCartItemQuantitySerializer,
)
from .services import (
    create_pending_order,
    get_cart_for_request,
    get_stock,
    validate_discount_for_user,
)


class CartViewSet(viewsets.ViewSet):
    """
    مدیریت متمرکز سبد خرید:
    - GET /api/orders/cart/                    -> مشاهده سبد خرید
    - POST /api/orders/cart/add-item/          -> افزودن کالا
    - PATCH /api/orders/cart/items/{id}/       -> تغییر تعداد کالا
    - DELETE /api/orders/cart/items/{id}/      -> حذف کالا
    - POST /api/orders/cart/apply-coupon/      -> اعمال کد تخفیف
    - DELETE /api/orders/cart/remove-coupon/   -> حذف کد تخفیف
    """
    permission_classes = [permissions.AllowAny]

    def get_serializer_class(self):
        if self.action == 'list':
            return CartDetailSerializer
        if self.action == 'add_item':
            return AddToCartSerializer
        if self.action == 'apply_coupon':
            return ApplyCouponSerializer
        if self.action == 'manage_item':
            return UpdateCartItemQuantitySerializer
        return CartDetailSerializer

    @extend_schema(
        summary="مشاهده سبد خرید",
        description="مشاهده محتوای سبد خرید کاربر جاری (لاگین‌شده یا مهمان)",
        responses={200: CartDetailSerializer}
    )
    def list(self, request):
        cart = get_cart_for_request(request, create=False)
        if not cart:
            return Response({
                "id": None,
                "total_items_count": 0,
                "items": [],
                "applied_coupon": None,
                "summary": {
                    "subtotal": 0,
                    "product_discount_total": 0,
                    "total_after_product_discount": 0,
                    "cart_discount_amount": 0,
                    "shipping_cost": 0,
                    "final_price": 0,
                }
            }, status=status.HTTP_200_OK)

        serializer = CartDetailSerializer(cart, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)

    @extend_schema(
        summary="افزودن کالا به سبد خرید",
        request=AddToCartSerializer,
        responses={200: CartDetailSerializer}
    )
    @action(detail=False, methods=['post'], url_path='add-item')
    def add_item(self, request):
        serializer = AddToCartSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        product = serializer.validated_data['product']
        variant = serializer.validated_data.get('variant')
        requested_quantity = serializer.validated_data['quantity']

        cart = get_cart_for_request(request, create=True)

        with transaction.atomic():
            cart_item, created = CartItem.objects.select_for_update().get_or_create(
                cart=cart,
                product=product,
                variant=variant,
                defaults={'quantity': requested_quantity}
            )

            if not created:
                total_qty = cart_item.quantity + requested_quantity
                available_stock = get_stock(product, variant)

                if total_qty > available_stock:
                    return Response({
                        "detail": f"مجموع تعداد انتخابی ({total_qty}) بیشتر از موجودی انبار ({available_stock} عدد) است."
                    }, status=status.HTTP_400_BAD_REQUEST)

                cart_item.quantity = total_qty
                cart_item.save(update_fields=['quantity'])

        cart_serializer = CartDetailSerializer(cart, context={'request': request})
        return Response({
            "message": "کالا با موفقیت به سبد خرید افزوده شد.",
            "cart": cart_serializer.data
        }, status=status.HTTP_200_OK)

    @extend_schema(
        summary="ویرایش یا حذف قلم کالا از سبد",
        request=UpdateCartItemQuantitySerializer,
        responses={200: CartDetailSerializer}
    )
    @action(detail=False, methods=['patch', 'delete'], url_path=r'items/(?P<item_id>\d+)')
    def manage_item(self, request, item_id=None):
        cart = get_cart_for_request(request, create=False)
        if not cart:
            return Response({"detail": "سبد خرید یافت نشد."}, status=status.HTTP_404_NOT_FOUND)

        cart_item = get_object_or_404(CartItem, pk=item_id, cart=cart)

        if request.method == 'DELETE':
            cart_item.delete()
            cart_serializer = CartDetailSerializer(cart, context={'request': request})
            return Response({
                "message": "کالا از سبد خرید حذف شد.",
                "cart": cart_serializer.data
            }, status=status.HTTP_200_OK)

        serializer = UpdateCartItemQuantitySerializer(
            data=request.data,
            context={'cart_item': cart_item}
        )
        serializer.is_valid(raise_exception=True)
        cart_item.quantity = serializer.validated_data['quantity']
        cart_item.save(update_fields=['quantity'])

        cart_serializer = CartDetailSerializer(cart, context={'request': request})
        return Response({
            "message": "تعداد کالا بروزرسانی شد.",
            "cart": cart_serializer.data
        }, status=status.HTTP_200_OK)

    @extend_schema(
        summary="اعمال کوپن تخفیف",
        request=ApplyCouponSerializer,
        responses={200: CartDetailSerializer}
    )
    @action(detail=False, methods=['post'], url_path='apply-coupon', permission_classes=[permissions.IsAuthenticated])
    def apply_coupon(self, request):
        cart = get_cart_for_request(request, create=False)
        if not cart or not cart.items.exists():
            return Response({"detail": "سبد خرید شما خالی است."}, status=status.HTTP_400_BAD_REQUEST)

        serializer = ApplyCouponSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        discount = serializer.context['discount']

        try:
            validate_discount_for_user(discount, request.user, cart=cart)
        except DjangoValidationError as e:
            msg = e.message if hasattr(e, 'message') else str(e)
            return Response({"detail": msg}, status=status.HTTP_400_BAD_REQUEST)

        cart.cart_discount = discount
        cart.save(update_fields=['cart_discount'])

        cart_serializer = CartDetailSerializer(cart, context={'request': request})
        return Response({
            "message": f"کد تخفیف «{discount.title}» با موفقیت اعمال شد.",
            "cart": cart_serializer.data
        }, status=status.HTTP_200_OK)

    @extend_schema(
        summary="حذف کوپن تخفیف",
        responses={200: CartDetailSerializer}
    )
    @action(detail=False, methods=['delete'], url_path='remove-coupon', permission_classes=[permissions.IsAuthenticated])
    def remove_coupon(self, request):
        cart = get_cart_for_request(request, create=False)
        if cart and cart.cart_discount:
            cart.cart_discount = None
            cart.save(update_fields=['cart_discount'])

        cart_serializer = CartDetailSerializer(cart, context={'request': request})
        return Response({
            "message": "کد تخفیف حذف شد.",
            "cart": cart_serializer.data
        }, status=status.HTTP_200_OK)


# در فایل apps/carts/views.py، بخش OrderViewSet را اینگونه جایگزین کن:

class OrderViewSet(viewsets.ModelViewSet):
    permission_classes = [permissions.IsAuthenticated]
    http_method_names = ['get', 'post', 'head', 'options']

    def get_serializer_class(self):
        if self.action == 'create':
            return CreateOrderSerializer
        elif self.action == 'list':
            return OrderListSerializer
        return OrderDetailSerializer

    def get_queryset(self):
        return (
            Order.objects
            .filter(user=self.request.user)
            .prefetch_related('items__product', 'items__variant')
            .order_by('-created_at')
        )

    @extend_schema(
        summary="ثبت نهایی سفارش (Checkout)",
        request=CreateOrderSerializer,
        responses={201: OrderDetailSerializer}
    )
    def create(self, request, *args, **kwargs):
        cart = get_cart_for_request(request, create=False)

        # چک کردن خالی بودن سبد
        if not cart or not cart.items.exists():
            return Response(
                {"detail": "سبد خرید شما خالی است."},
                status=status.HTTP_400_BAD_REQUEST
            )

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            # ارسال داده به سرویس
            order = create_pending_order(
                user=request.user,
                cart=cart,
                checkout_data=serializer.validated_data,
            )
        except DjangoValidationError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        order_serializer = OrderDetailSerializer(order, context={'request': request})
        return Response({
            "message": "سفارش شما با موفقیت ثبت شد.",
            "order": order_serializer.data
        }, status=status.HTTP_201_CREATED)

