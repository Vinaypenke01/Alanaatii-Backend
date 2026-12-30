"""
Catalog models — all purchasable items managed by admin.
Single CatalogItem table with category discrimination.
"""
import uuid
from django.db import models
from django.utils import timezone


class CatalogCategory(models.TextChoices):
    PAPER = 'paper', 'Letter Paper'
    BOX = 'box', 'Gift Box'
    GIFT = 'gift', 'Gift Add-on'
    STYLE = 'style', 'Text Style'
    PACKAGE = 'package', 'Script Package'
    LETTER_THEME = 'letter_theme', 'Letter Theme'


class CatalogItem(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    category = models.CharField(max_length=20, choices=CatalogCategory.choices)
    title = models.CharField(max_length=100)
    price = models.DecimalField(max_digits=10, decimal_places=2, help_text="Base price of the item")
    description = models.TextField(blank=True, null=True)
    image_url = models.ImageField(upload_to='catalog/', blank=True, null=True)
    is_active = models.BooleanField(default=True)
    sell_individually = models.BooleanField(
        default=False,
        help_text="If true, this item is displayed on the public /products store for individual purchase"
    )
    individual_price = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True,
        help_text="Optional standalone price when sold individually; defaults to base price if blank"
    )
    
    # Constraints & Compatibility (primarily for letters)
    requires_custom_length = models.BooleanField(default=False, help_text="If true, UI prompts for custom length/height")
    fits_all_boxes = models.BooleanField(default=True, help_text="If true, fits in any box. If false, checks compatible_boxes")
    compatible_boxes = models.ManyToManyField(
        'self', blank=True, symmetrical=False, 
        limit_choices_to={'category': CatalogCategory.BOX},
        help_text="Boxes this item fits into, if fits_all_boxes is False"
    )
    created_by = models.ForeignKey(
        'accounts.Admin', on_delete=models.SET_NULL, null=True, blank=True, related_name='catalog_items'
    )
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'catalog_items'
        verbose_name = 'Catalog Item'
        verbose_name_plural = 'Catalog Items'
        ordering = ['category', 'title']
        indexes = [
            models.Index(fields=['category', 'is_active']),
            models.Index(fields=['is_active', 'sell_individually']),
        ]

    @property
    def effective_individual_price(self):
        return self.individual_price if self.individual_price is not None else self.price

    def __str__(self):
        return f'[{self.category}] {self.title} – ₹{self.price}'
