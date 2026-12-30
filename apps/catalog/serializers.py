from rest_framework import serializers
from .models import CatalogItem


class CatalogItemSerializer(serializers.ModelSerializer):
    effective_individual_price = serializers.DecimalField(
        max_digits=10, decimal_places=2, read_only=True
    )

    class Meta:
        model = CatalogItem
        fields = [
            'id', 'category', 'title', 'price',
            'sell_individually', 'individual_price', 'effective_individual_price',
            'description', 'image_url', 'is_active', 'requires_custom_length',
            'fits_all_boxes', 'compatible_boxes', 'created_at'
        ]
        read_only_fields = ['id', 'created_at', 'effective_individual_price']


class CatalogItemCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = CatalogItem
        exclude = ('created_by', 'created_at', 'updated_at')
