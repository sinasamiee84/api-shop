from rest_framework import serializers

from apps.carts.models import Order
from .models import Payment

class InitiatePaymentSerializer(serializers.Serializer):
    order_id = serializers.IntegerField(
        min_value=1,
        help_text="شناسه سفارش جهت پرداخت (مثلاً 1)"
    )

    def validate_order_id(self, value):
        try:
            return Order.objects.get(pk=value, user=self.context["request"].user)
        except Order.DoesNotExist:
            raise serializers.ValidationError("سفارش مورد نظر یافت نشد.") from None


class VerifyPaymentSerializer(serializers.Serializer):
    Authority = serializers.CharField(max_length=100)
    Status = serializers.ChoiceField(choices=("OK", "NOK"))


class PaymentDetailSerializer(serializers.ModelSerializer):
    gateway_display = serializers.CharField(
        source="get_gateway_display", read_only=True
    )
    status_display = serializers.CharField(
        source="get_status_display", read_only=True
    )
    amount_in_toman = serializers.SerializerMethodField()

    class Meta:
        model = Payment
        fields = (
            "id", "order", "gateway", "gateway_display", "status",
            "status_display", "amount", "amount_in_toman", "authority",
            "ref_id", "gateway_message", "paid_at", "created_at",
        )
        read_only_fields = fields

    def get_amount_in_toman(self, obj):
        return obj.amount // 10

class VerifyPaymentSerializer(serializers.Serializer):
    Authority = serializers.CharField(max_length=100)
    Status = serializers.ChoiceField(choices=("OK", "NOK"))


class PaymentDetailSerializer(serializers.ModelSerializer):
    gateway_display = serializers.CharField(
        source="get_gateway_display", read_only=True
    )
    status_display = serializers.CharField(
        source="get_status_display", read_only=True
    )
    amount_in_toman = serializers.SerializerMethodField()

    class Meta:
        model = Payment
        fields = (
            "id", "order", "gateway", "gateway_display", "status",
            "status_display", "amount", "amount_in_toman", "authority",
            "ref_id", "gateway_message", "paid_at", "created_at",
        )
        read_only_fields = fields

    def get_amount_in_toman(self, obj):
        return obj.amount // 10
