# Implementation Plan - Advanced Analytics Dashboard API

This implementation plan outlines the enhancement of the `/api/admin/analytics/` API endpoint to provide administrators with powerful, deep-dive business intelligence. It covers profitability tracking, writer SLAs, product performance, catalog item breakdowns, and user funnel conversions.

---

## User Review Required

We are modifying the standard `/api/admin/analytics/` endpoint to return a much richer JSON object. Please review the proposed keys and structure. This is a non-breaking additive change for the REST API.

> [!NOTE]
> All database queries utilize pre-computed model values (e.g., `total_amount`, `gift_price`, `box_price`, etc.) and Django ORM aggregation methods (`Sum`, `Count`, `Avg`, `F`) to ensure fast page load times and minimal server overhead.

---

## Proposed Changes

### Orders Component

#### [MODIFY] [views.py](file:///E:/gitdesktop/Alanaatii-Backend/apps/orders/views.py)

We will modify the `AdminAnalyticsView` (`apps/orders/views.py`) implementation to calculate the new metrics within the `get()` view.

##### Changes breakdown:
1. **Financial Details**:
   - `total_payouts`: Sum of processed writer payouts.
   - `net_profit`: `total_revenue` minus `total_payouts`.
   - `total_discounts_applied`: Sum of all `discount_amt` values in non-cancelled/non-pending orders.
   - `express_revenue`: Sum of all `express_price` in non-cancelled/non-pending orders.

2. **Core Product Category Sales**:
   - Aggregate non-cancelled/non-pending orders grouped by `product_type` (`script`, `letterPaper`, `letter`, `letterBox`, `letterBoxGift`) with counts, total revenues, and average selling prices.

3. **Catalog Items Sales & Pricing**:
   - **Papers**: Aggregated with total units sold matching `paper_quantity` and revenue.
   - **Boxes**: Aggregated with `box_price`.
   - **Gifts**: Aggregated with `gift_price`.
   - **Themes**: Aggregated with base price for non-script/non-paper orders.
   - **Styles**: Aggregated with `style_price`.
   - **Script Packages**: Aggregated with base price for script-only orders.

4. **Operational & Performance SLA Metrics**:
   - `avg_script_completion_hours`: The average time from assignment accepted to submission.
   - `decline_count`: Frequency of writer assignments with `declined` status.
   - `recent_admin_actions`: Logged administrative activities in `AuditLog` in the last 24 hours.

5. **Logistics & Funnel Conversion**:
   - `top_destinations`: Top 5 ordering cities.
   - `questionnaire_completion_rate`: Percent of `form_fill` secure links marked as used.
   - `payment_rejection_ratio`: Proportion of manual transaction verifications rejected.

---

## Technical Details & Query Logic

Inside `AdminAnalyticsView.get()`, we will implement the following database logic:

```python
from django.db.models import F, Avg
from apps.catalog.models import CatalogItem
from apps.writers.models import Payout
from apps.notifications.models import SecureLink, AuditLog

# 1. Advanced Financials
total_payouts = Payout.objects.filter(status='processed').aggregate(total=Sum('amount'))['total'] or 0
net_profit = float(total_revenue) - float(total_payouts)

total_discounts = Order.objects.exclude(
    status__in=[OrderStatus.PAYMENT_PENDING, OrderStatus.PAYMENT_REJECTED, OrderStatus.CANCELLED]
).aggregate(total=Sum('discount_amt'))['total'] or 0

express_revenue = Order.objects.exclude(
    status__in=[OrderStatus.PAYMENT_PENDING, OrderStatus.PAYMENT_REJECTED, OrderStatus.CANCELLED]
).filter(express_script=True).aggregate(total=Sum('express_price'))['total'] or 0

# 2. Product Category Performance
product_labels = dict(ProductType.choices)
product_sales_qs = Order.objects.exclude(
    status__in=[OrderStatus.PAYMENT_PENDING, OrderStatus.PAYMENT_REJECTED, OrderStatus.CANCELLED]
).values('product_type').annotate(
    units_sold=Count('id'),
    total_revenue=Sum('total_amount'),
    avg_price=Avg('total_amount')
).order_by('-total_revenue')

product_type_performance = [{
    'type': p['product_type'],
    'label': product_labels.get(p['product_type'], p['product_type']),
    'units_sold': p['units_sold'],
    'total_revenue': float(p['total_revenue'] or 0),
    'avg_selling_price': round(float(p['avg_price'] or 0), 2)
} for p in product_sales_qs]

# 3. Catalog Item Breakdown
# Papers
paper_sales = Order.objects.exclude(
    status__in=[OrderStatus.PAYMENT_PENDING, OrderStatus.PAYMENT_REJECTED, OrderStatus.CANCELLED]
).filter(paper__isnull=False).values(
    'paper__id', 'paper__title', 'paper__price'
).annotate(
    units_sold=Sum('paper_quantity'),
    revenue=Sum(F('paper_quantity') * F('paper__price'))
).order_by('-revenue')[:10]

# Boxes
box_sales = Order.objects.exclude(
    status__in=[OrderStatus.PAYMENT_PENDING, OrderStatus.PAYMENT_REJECTED, OrderStatus.CANCELLED]
).filter(box__isnull=False).values(
    'box__id', 'box__title', 'box__price'
).annotate(
    units_sold=Count('id'),
    revenue=Sum('box_price')
).order_by('-revenue')[:10]

# Gifts
gift_sales = Order.objects.exclude(
    status__in=[OrderStatus.PAYMENT_PENDING, OrderStatus.PAYMENT_REJECTED, OrderStatus.CANCELLED]
).filter(gift__isnull=False).values(
    'gift__id', 'gift__title', 'gift__price'
).annotate(
    units_sold=Count('id'),
    revenue=Sum('gift_price')
).order_by('-revenue')[:10]

# Themes
theme_sales = Order.objects.exclude(
    status__in=[OrderStatus.PAYMENT_PENDING, OrderStatus.PAYMENT_REJECTED, OrderStatus.CANCELLED]
).filter(letter_theme__isnull=False).values(
    'letter_theme__id', 'letter_theme__title', 'letter_theme__price'
).annotate(
    units_sold=Count('id'),
    revenue=Sum('base_price')
).order_by('-revenue')[:10]

# Styles
style_sales = Order.objects.exclude(
    status__in=[OrderStatus.PAYMENT_PENDING, OrderStatus.PAYMENT_REJECTED, OrderStatus.CANCELLED]
).filter(text_style__isnull=False).values(
    'text_style__id', 'text_style__title', 'text_style__price'
).annotate(
    units_sold=Count('id'),
    revenue=Sum('style_price')
).order_by('-revenue')[:10]

# Packages
package_sales = Order.objects.exclude(
    status__in=[OrderStatus.PAYMENT_PENDING, OrderStatus.PAYMENT_REJECTED, OrderStatus.CANCELLED]
).filter(script_package__isnull=False).values(
    'script_package__id', 'script_package__title', 'script_package__price'
).annotate(
    units_sold=Count('id'),
    revenue=Sum('base_price')
).order_by('-revenue')[:10]
```

---

## Verification Plan

### Automated Tests
* Propose to run server verification and hit `/api/admin/analytics/` with an Admin user token to verify successful execution and check response keys.
* Run Django checks and verify no circular imports exist:
  ```powershell
  python manage.py check
  ```

### Manual Verification
* Inspect returned payload values from Django shell or debugger.
* Request staging database execution to verify speeds under larger catalog lists.
