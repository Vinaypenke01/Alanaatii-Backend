# Alanaatii Mobile API Guide: Admin

## Purpose
This document describes every backend API used by the admin mobile application.
All endpoints are rooted at:

```text
/api/v1/
```

Admin users authenticate with JWTs that carry `role=admin`. Any admin-only endpoint will reject tokens for `user` or `writer`.

## Authentication and Transport

### Auth model
- Access token: sent as `Authorization: Bearer <access_token>`
- Refresh token: obtained during login and rotated with `/auth/token/refresh/`
- Role enforcement: backend checks the JWT `role` claim

### Common success patterns
- List endpoints usually return paginated responses:

```json
{
  "count": 120,
  "total_pages": 6,
  "current_page": 1,
  "next": "https://domain/api/v1/admin/orders/?page=2",
  "previous": null,
  "results": []
}
```

- Action endpoints usually return:

```json
{
  "message": "Human readable result",
  "...": "additional payload"
}
```

### Common error patterns
The codebase uses DRF plus a custom exception handler. In practice the mobile app should be ready for these shapes:

```json
{
  "detail": "Authentication credentials were not provided."
}
```

```json
{
  "error": true,
  "message": "Order not found."
}
```

```json
{
  "field_name": ["Validation message"]
}
```

## Backend Traffic and Reliability Notes

### How the backend handles traffic
- DRF throttling is enabled globally for anonymous and authenticated traffic
- Public catalog, reviews, FAQ, and site-steps endpoints are cached
- Admin order and writer listings use `select_related` and `prefetch_related` to reduce N+1 query load
- Paginated endpoints use explicit page sizes to keep payloads bounded
- Production is intended to run with multiple Gunicorn workers/threads
- Database-backed cache is used in production, which must have the `django_cache` table created

### Throttling
Configured global throttle rates are currently very high:
- `anon`: `100000/min`
- `user`: `100000/min`

This means throttling is enabled structurally, but the current limits are effectively permissive.

### Pagination
- Standard pagination: `page_size=20`, max `100`
- Small pagination: `page_size=10`, max `50`
- Large pagination: `page_size=50`, max `500`

### File handling
- Payment screenshot upload limit: 5 MB
- Review video upload limit: 25 MB
- Catalog/admin media uploads are multipart form-data

## Shared Domain Model

### Product types
- `script`
- `letterPaper`
- `letter`
- `letterBox`
- `letterBoxGift`

### Order statuses
- `payment_pending`
- `payment_rejected`
- `awaiting_details`
- `order_placed`
- `assigned_to_writer`
- `assignment_rejected`
- `accepted_by_writer`
- `script_submitted`
- `customer_review`
- `revision_requested`
- `approved`
- `under_writing`
- `out_for_delivery`
- `delivered`
- `cancelled`
- `refunded`

### Writer assignment statuses
- `pending`
- `accepted`
- `declined`
- `completed`
- `cancelled`

### Payment transaction statuses
- `pending`
- `verified`
- `rejected`

### Refund statuses
- `pending`
- `completed`
- `rejected`

## Admin Order Lifecycle View

### 1. Checkout created
- User creates an order
- Order starts in `payment_pending`
- A pending transaction row is created

### 2. Payment decision
- Admin verifies payment
  - `letterPaper` goes to `order_placed`
  - all other products go to `awaiting_details` if questionnaire answers are missing
  - otherwise they go directly to `order_placed`
- Admin can reject payment
  - order moves to `payment_rejected`

### 3. Questionnaire stage
- User submits questionnaire for `awaiting_details`
- Order moves to `order_placed`
- If `auto_assign_writers=true`, backend tries least-loaded writer assignment automatically

### 4. Assignment stage
- Admin can assign or reassign writer manually
- Order moves to `assigned_to_writer`
- Writer accepts: `accepted_by_writer`
- Writer declines: `assignment_rejected`

### 5. Script stage
- Writer submits script
- Order moves to `customer_review`
- User approves:
  - `script` product auto-delivers and moves directly to `delivered`
  - all other script-based products move to `approved`
- User requests revision:
  - order moves to `revision_requested`
  - writer gets a fresh 24-hour revision deadline

### 6. Physical production stage
- Admin moves approved physical orders to `under_writing`
- Admin later moves them to `out_for_delivery`
- Admin finally marks them `delivered`

### 7. Cancellation and refund stage
- User or admin can cancel only before writer acceptance
- Admin can create refund record
- Refund processing updates order to `refunded`

## Admin Authentication APIs

### POST `/auth/admin/login/`
Login for admin users.

Payload:

```json
{
  "email": "admin@alanaatii.com",
  "password": "StrongPassword123"
}
```

Response:

```json
{
  "message": "Login successful.",
  "tokens": {
    "refresh": "jwt-refresh",
    "access": "jwt-access"
  },
  "user": {
    "id": "uuid",
    "full_name": "Admin Name",
    "email": "admin@alanaatii.com",
    "role": "super_admin",
    "is_active": true,
    "created_at": "2026-07-10T10:00:00+05:30"
  }
}
```

### POST `/auth/admin/request-otp/`
Request OTP for admin password reset or admin-secured flows.

Payload:

```json
{
  "email": "admin@alanaatii.com",
  "purpose": "reset_password"
}
```

Response:

```json
{
  "message": "OTP sent to your email."
}
```

### POST `/auth/admin/reset-password/`
Reset password using emailed OTP.

Payload:

```json
{
  "email": "admin@alanaatii.com",
  "code": "123456",
  "new_password": "NewStrongPassword123"
}
```

Response:

```json
{
  "message": "Password reset successful."
}
```

### POST `/auth/admin/update-password/`
Update password using OTP while logged in.

Payload:

```json
{
  "code": "123456",
  "new_password": "NewStrongPassword123"
}
```

Response:

```json
{
  "message": "Password updated successfully."
}
```

### POST `/auth/change-password/`
Logged-in password change using current password.

Payload:

```json
{
  "current_password": "OldPassword123",
  "new_password": "NewPassword123"
}
```

Response:

```json
{
  "message": "Password changed successfully."
}
```

### POST `/auth/token/refresh/`
Refresh access token.

Payload:

```json
{
  "refresh": "jwt-refresh-token"
}
```

Response:

```json
{
  "access": "new-access-token"
}
```

### POST `/auth/logout/`
Logout and invalidate refresh token.

Typical payload:

```json
{
  "refresh": "jwt-refresh-token"
}
```

Typical response:

```json
{
  "message": "Logout successful."
}
```

### GET `/auth/sidebar-stats/`
Returns sidebar counters for current authenticated role.

Typical response:

```json
{
  "notifications_unread": 3,
  "pending_actions": 7
}
```

## Admin Profile and Admin Management APIs

### GET `/admin/admins/`
The current code imports `AdminManagementView` from accounts. Use this endpoint for admin-management screens if enabled in your deployment.

### POST `/admin/admins/`
Creates another admin.

Expected payload:

```json
{
  "full_name": "Operations Admin",
  "email": "ops@alanaatii.com",
  "role": "ops_admin",
  "password": "StrongPassword123"
}
```

Typical admin object response:

```json
{
  "id": "uuid",
  "full_name": "Operations Admin",
  "email": "ops@alanaatii.com",
  "role": "ops_admin",
  "is_active": true,
  "created_at": "2026-07-10T10:00:00+05:30"
}
```

## Writer Management APIs

### GET `/admin/writers/`
Paginated writer list with workload summary.

Query params:
- `status`
- `search`
- `page`
- `page_size`

Response item:

```json
{
  "id": "uuid",
  "full_name": "Writer Name",
  "email": "writer@alanaatii.com",
  "phone": "9999999999",
  "phone_alt": null,
  "address": "Writer address",
  "languages": ["English", "Hindi"],
  "status": "active",
  "active_job_count": 2,
  "assigned_count": 20,
  "pending_response_count": 1,
  "active_scripts_count": 2,
  "pending_revisions_count": 1,
  "rejected_count": 3,
  "approved_count": 14,
  "delayed_submissions_count": 0,
  "created_at": "2026-07-10T10:00:00+05:30"
}
```

### POST `/admin/writers/`
Create writer after OTP verification.

Payload:

```json
{
  "full_name": "Writer Name",
  "email": "writer@alanaatii.com",
  "phone": "9999999999",
  "phone_alt": "",
  "address": "Writer address",
  "languages": ["English", "Hindi"],
  "password": "WriterPassword123",
  "otp_code": "123456"
}
```

Response:

```json
{
  "message": "Writer account created and verified.",
  "writer": {
    "id": "uuid",
    "full_name": "Writer Name",
    "email": "writer@alanaatii.com",
    "phone": "9999999999",
    "phone_alt": "",
    "address": "Writer address",
    "languages": ["English", "Hindi"],
    "status": "active",
    "active_job_count": 0,
    "assigned_count": 0,
    "pending_response_count": 0,
    "active_scripts_count": 0,
    "pending_revisions_count": 0,
    "rejected_count": 0,
    "approved_count": 0,
    "delayed_submissions_count": 0,
    "created_at": "2026-07-10T10:00:00+05:30"
  }
}
```

### GET `/admin/writers/{writer_id}/`
Fetch single writer summary.

### PUT `/admin/writers/{writer_id}/`
Update writer.

Payload:

```json
{
  "full_name": "Updated Writer Name",
  "phone": "9999999999",
  "phone_alt": "8888888888",
  "address": "Updated address",
  "languages": ["English", "Tamil"],
  "status": "active",
  "password": "OptionalNewPassword123"
}
```

Response:

```json
{
  "message": "Writer updated.",
  "writer": {
    "id": "uuid",
    "full_name": "Updated Writer Name"
  }
}
```

### DELETE `/admin/writers/{writer_id}/`
Delete writer.

Response:

```json
{
  "message": "Writer deleted."
}
```

### GET `/admin/writers/{writer_id}/assignments/`
List all assignments for one writer.

Response item:

```json
{
  "id": 55,
  "order_id": "ORDER-2008",
  "writer_id": "writer-uuid",
  "status": "accepted",
  "decline_reason": null,
  "assigned_at": "2026-07-10T10:00:00+05:30",
  "responded_at": "2026-07-10T11:00:00+05:30",
  "submission_due_at": "2026-07-13T11:00:00+05:30",
  "order_detail": {
    "id": "ORDER-2008",
    "product_type": "letterBoxGift",
    "status": "accepted_by_writer"
  }
}
```

## Order Management APIs

### GET `/admin/orders/summary-stats/`
Order counts by status with list-style filters applied.

Query params:
- `product_type`
- `status`
- `start_date`
- `end_date`
- `search`

Response:

```json
{
  "payment_pending": 12,
  "awaiting_details": 7,
  "order_placed": 4,
  "assigned_to_writer": 3,
  "accepted_by_writer": 10,
  "customer_review": 5,
  "approved": 2,
  "delivered": 30,
  "all": 73
}
```

### GET `/admin/orders/`
Main admin order list.

Query params:
- `status`
- `product_type`
- `writer`
- `start_date`
- `end_date`
- `search`
- `page`
- `page_size`

Response item shape:

```json
{
  "id": "ORDER-2001",
  "product_type": "letterBox",
  "status": "customer_review",
  "customer_name": "Customer Name",
  "customer_country_code": "+91",
  "customer_phone": "9999999999",
  "customer_email": "customer@example.com",
  "recipient_name": "Recipient Name",
  "recipient_country_code": "+91",
  "recipient_phone": "8888888888",
  "primary_contact": "sender",
  "relation": "wife",
  "total_amount": "1499.00",
  "base_price": "999.00",
  "style_price": "100.00",
  "box_price": "200.00",
  "gift_price": "100.00",
  "delivery_price": "0.00",
  "express_price": "0.00",
  "pincode_fee": "100.00",
  "early_fee": "0.00",
  "discount_amt": "0.00",
  "pincode": "500001",
  "paper": "paper-uuid",
  "paper_quantity": 1,
  "delivery_date": "2026-07-20",
  "created_at": "2026-07-10T10:00:00+05:30",
  "assigned_at": "2026-07-11T08:00:00+05:30",
  "accepted_at": "2026-07-11T10:00:00+05:30",
  "submitted_at": "2026-07-12T18:30:00+05:30",
  "user_answers": [],
  "writer": "writer-uuid",
  "letter_theme_name": "Classic Gold",
  "text_style_name": "Modern Serif",
  "paper_name": "Ivory Paper",
  "box_name": "Signature Box",
  "gift_name": "Rose Gift",
  "script_package_name": null,
  "writer_name": "Writer Name",
  "script_content": "Latest visible script text"
}
```

### GET `/admin/orders/{order_id}/`
Full order detail for operations screens.

Response includes all order model fields plus:
- `status_history`
- `script_versions`
- `latest_transaction`
- catalog item names and images
- enriched `user_answers`

### PUT or PATCH `/admin/orders/{order_id}/status/`
Update status and operational metadata.

Payload:

```json
{
  "new_status": "out_for_delivery",
  "note": "Shipped via BlueDart",
  "tracking_id": "BLUEDART12345",
  "courier_name": "BlueDart",
  "est_arrival": "2026-07-15",
  "internal_notes": "Handle carefully",
  "gift_price": "150.00",
  "total_amount": "1549.00",
  "custom_gift_name": "Custom pendant"
}
```

Response usually returns:

```json
{
  "message": "Order status updated.",
  "order": {
    "id": "ORDER-2001",
    "status": "out_for_delivery"
  }
}
```

Behavior:
- `out_for_delivery` auto-fills `shipped_at`
- `delivered` marks accepted writer assignment as completed
- emails are sent for `out_for_delivery` and `delivered`

### POST `/admin/orders/{order_id}/cancel/`
Cancel order if writer has not yet accepted.

Response:

```json
{
  "message": "Order cancelled.",
  "status": "cancelled"
}
```

### POST `/admin/orders/{order_id}/assign-writer/`
Manual writer assignment.

Payload:

```json
{
  "writer_id": "writer-uuid"
}
```

Response:

```json
{
  "message": "Writer assigned successfully.",
  "assignment": {
    "id": 101,
    "order_id": "ORDER-2001",
    "writer_id": "writer-uuid",
    "status": "pending"
  }
}
```

### POST `/admin/orders/{order_id}/reassign/`
Reassign order to another writer.

Payload:

```json
{
  "exclude_writer_id": "previous-writer-uuid"
}
```

Response:

```json
{
  "message": "Order reassigned successfully.",
  "assignment": {
    "id": 102,
    "writer_id": "new-writer-uuid",
    "status": "pending"
  }
}
```

### POST `/admin/orders/{order_id}/resend-notification/`
Resends context-sensitive email based on current order status.

Response:

```json
{
  "message": "Notification resent successfully."
}
```

### GET `/admin/script-tracking-data/`
Bucketed admin script-tracking feed.

Response shape:

```json
{
  "awaiting_acceptance": [],
  "rejected": [],
  "in_progress": [],
  "submitted": [],
  "approved": []
}
```

Each item contains the `OrderListSerializer` fields plus:
- `writer_phone`
- `writer_email`
- `submission_due_at`
- `message_content`
- `special_notes`
- `address`
- `city`
- `pincode`
- `rejection_reason`
- `rejected_by_writer_name`
- enriched `user_answers`

## Payment APIs

### GET `/admin/payments/`
Paginated payment transaction list.

Typical response item:

```json
{
  "id": "transaction-uuid",
  "order_id": "ORDER-2001",
  "amount": "1499.00",
  "screenshot_url": "https://cdn.example.com/payment.png",
  "status": "pending",
  "notes": null,
  "created_at": "2026-07-10T10:00:00+05:30",
  "updated_at": "2026-07-10T10:00:00+05:30",
  "bank_transaction_id": null,
  "verified_by": null,
  "order": {
    "id": "ORDER-2001",
    "status": "payment_pending"
  }
}
```

### POST `/admin/payments/{transaction_id}/verify/`
Verify a transaction and move order forward.

Payload:

```json
{
  "bank_transaction_id": "UPI123456789"
}
```

Response:

```json
{
  "message": "Payment verified successfully.",
  "status": "awaiting_details",
  "order_id": "ORDER-2001"
}
```

### POST `/admin/payments/{transaction_id}/reject/`
Reject a payment screenshot.

Payload:

```json
{
  "reason": "Screenshot is blurred"
}
```

Response:

```json
{
  "message": "Payment rejected.",
  "status": "payment_rejected",
  "order_id": "ORDER-2001"
}
```

## Refund APIs

### GET `/admin/refunds/`
Paginated refund list.

Response item:

```json
{
  "id": "refund-uuid",
  "order": "ORDER-2001",
  "amount": "500.00",
  "reason": "Order cancelled before writing",
  "status": "pending",
  "processed_by": "admin-uuid",
  "processed_at": null,
  "created_at": "2026-07-10T10:00:00+05:30"
}
```

### POST `/admin/refunds/`
Create refund record.

Payload:

```json
{
  "order": "ORDER-2001",
  "amount": "500.00",
  "reason": "Customer cancellation"
}
```

Response:

```json
{
  "id": "refund-uuid",
  "order": "ORDER-2001",
  "amount": "500.00",
  "reason": "Customer cancellation",
  "status": "pending"
}
```

Notes:
- backend service currently updates the order status to `refunded` when refund is processed
- the frontend refund-update wiring was previously flagged separately during audit

### PUT or PATCH `/admin/refunds/{refund_id}/`
Update refund state.

Expected operational payload:

```json
{
  "status": "completed"
}
```

Typical response:

```json
{
  "message": "Refund updated successfully."
}
```

## Analytics APIs

### GET `/admin/analytics/`
Returns dashboard, commercial, catalog, SLA, logistics, and audit metrics.

Response contains:
- `total_orders`
- `total_revenue`
- `avg_order_value`
- `delivery_rate`
- `months`
- `month_data`
- `pending_payments`
- `pending_support`
- `pending_refunds`
- `pending_scripts`
- `orders_by_status`
- `orders_by_type`
- `recent_orders`
- `total_payouts`
- `net_profit`
- `total_discounts_applied`
- `express_revenue`
- `product_type_performance`
- `catalog_breakdown`
- `avg_script_completion_hours`
- `decline_count`
- `recent_admin_actions`
- `top_destinations`
- `questionnaire_completion_rate`
- `payment_rejection_ratio`

Use this endpoint to drive the admin dashboard rather than recomputing metrics in the app.

## Catalog APIs

### GET `/admin/catalog/summary/`
Returns counts by category.

Response:

```json
{
  "paper": { "label": "Paper", "count": 4 },
  "box": { "label": "Box", "count": 3 },
  "gift": { "label": "Gift", "count": 5 },
  "style": { "label": "Style", "count": 6 },
  "package": { "label": "Package", "count": 2 },
  "letter_theme": { "label": "Letter Theme", "count": 7 }
}
```

### GET `/admin/catalog/`
Paginated full catalog.

Query params:
- `category`
- `page`
- `page_size`

Response item:

```json
{
  "id": "item-uuid",
  "category": "paper",
  "title": "Ivory Paper",
  "price": "299.00",
  "description": "Premium ivory paper",
  "image_url": "https://cdn.example.com/paper.png",
  "is_active": true,
  "requires_custom_length": false,
  "fits_all_boxes": true,
  "compatible_boxes": [],
  "created_at": "2026-07-10T10:00:00+05:30"
}
```

### POST `/admin/catalog/`
Create catalog item using multipart form-data.

Fields:
- `category`
- `title`
- `price`
- `description`
- `image` or `image_url`
- `is_active`
- `requires_custom_length`
- `fits_all_boxes`
- `compatible_boxes`

Response returns created item in the serializer shape above.

### PUT or PATCH `/admin/catalog/{item_id}/`
Update catalog item using multipart form-data when uploading image.

### DELETE `/admin/catalog/{item_id}/`
Delete catalog item.

Response:

```json
{
  "message": "Item deleted."
}
```

## Pricing and Settings APIs

### GET `/admin/settings/`
Returns singleton site settings plus embedded pricing and pincode rules.

### PUT `/admin/settings/`
Partial update site settings.

Payload:

```json
{
  "master_upi_id": "alanaatii@upi",
  "support_email": "support@alanaatii.com",
  "admin_notification_email": "ops@alanaatii.com",
  "support_whatsapp": "+919999999999",
  "maintenance_mode": false,
  "auto_assign_writers": true,
  "default_delivery_fee": "100.00",
  "min_delivery_lead_days": 7,
  "frontend_url": "https://alanaatii.com",
  "writer_acceptance_sla_hours": 24,
  "script_submission_deadline_days": 3
}
```

### GET `/admin/pricing/`
Fetch combined day rules, pincode rules, and default delivery fee.

### PUT `/admin/pricing/`
Bulk replace all pricing rules.

Payload:

```json
{
  "default_delivery_fee": "100.00",
  "day_rules": [
    { "days_limit": 7, "extra_charge": "300.00" },
    { "days_limit": 14, "extra_charge": "150.00" }
  ],
  "pincode_rules": [
    { "zip_prefix": "500", "delivery_fee": "100.00", "region_name": "Hyderabad" }
  ]
}
```

Response echoes `GET /admin/pricing/`.

### GET `/admin/pricing-rules/`
List day rules.

### POST `/admin/pricing-rules/`
Create one day rule.

Payload:

```json
{
  "days_limit": 7,
  "extra_charge": "300.00",
  "label": "Rush 7 days"
}
```

### PUT `/admin/pricing-rules/{id}/`
Update one day rule.

### DELETE `/admin/pricing-rules/{id}/`
Delete one day rule.

### GET `/admin/pincode-rules/`
List pincode rules.

### POST `/admin/pincode-rules/`
Create pincode rule.

Payload:

```json
{
  "zip_prefix": "500",
  "delivery_fee": "100.00",
  "region_name": "Hyderabad"
}
```

### PUT `/admin/pincode-rules/{id}/`
Update pincode rule.

### DELETE `/admin/pincode-rules/{id}/`
Delete pincode rule.

## Questionnaire and Coupon APIs

### GET `/admin/questions/`
Paginated mandatory question list.

### POST `/admin/questions/`
Create question.

Payload:

```json
{
  "question_text": "What memory should the letter include?",
  "display_order": 1,
  "is_required": true,
  "is_active": true
}
```

### PUT or PATCH `/admin/questions/{id}/`
Update question.

### DELETE `/admin/questions/{id}/`
Delete question.

### GET `/admin/coupons/`
Paginated coupon list.

### POST `/admin/coupons/`
Create coupon.

Payload:

```json
{
  "code": "LOVE10",
  "discount_val": "10.00",
  "discount_type": "percentage",
  "max_uses": 100,
  "valid_from": "2026-07-10",
  "valid_until": "2026-08-10",
  "min_order": "500.00",
  "is_active": true
}
```

### PUT or PATCH `/admin/coupons/{id}/`
Update coupon.

### DELETE `/admin/coupons/{id}/`
Delete coupon.

### POST `/coupons/validate/`
Public validator, but admin tools can also use it.

Payload:

```json
{
  "code": "LOVE10",
  "order_total": "1499.00"
}
```

Response:

```json
{
  "discount_amount": 149.9,
  "code": "LOVE10"
}
```

## Review, FAQ, and Site Content APIs

### GET `/admin/reviews/`
Paginated review moderation list.

### PATCH `/admin/reviews/{id}/`
Publish or unpublish review.

Payload:

```json
{
  "is_published": true
}
```

### DELETE `/admin/reviews/{id}/`
Delete one review.

### GET `/admin/faq/`
Paginated FAQ list.

### POST `/admin/faq/`
Create FAQ.

Payload:

```json
{
  "question": "How long does delivery take?",
  "answer": "Usually 5 to 7 working days.",
  "category": "delivery",
  "is_active": true,
  "display_order": 1
}
```

### PUT `/admin/faq/{id}/`
Update FAQ.

### DELETE `/admin/faq/{id}/`
Delete FAQ.

### PUT `/admin/site-steps/{step_num}/`
Create or update a site content step.

Payload:

```json
{
  "step_num": 1,
  "title": "Choose Theme",
  "description": "Pick the mood and aesthetic",
  "icon_slug": "palette"
}
```

## Support and Notifications APIs

### GET `/admin/support/`
Paginated support inquiries.

Query params:
- `status`

### PATCH `/admin/support/{id}/`
Update support message status and reply.

Payload:

```json
{
  "status": "responded",
  "admin_reply": "We have updated your order."
}
```

### DELETE `/admin/support/{id}/`
Delete one support message.

### GET `/notifications/`
Latest 50 admin notifications.

Response item:

```json
{
  "id": 55,
  "type": "assignment",
  "title": "Assignment Declined",
  "message": "Writer X declined order ORDER-2005.",
  "is_read": false,
  "order_id": "ORDER-2005",
  "created_at": "2026-07-10T10:00:00+05:30"
}
```

### GET `/notifications/unread-count/`
Response:

```json
{
  "unread_count": 5
}
```

### POST `/notifications/{id}/read/`
Response:

```json
{
  "message": "Marked as read."
}
```

### PATCH `/notifications/read-all/`
Response:

```json
{
  "message": "All notifications marked as read."
}
```

### GET `/admin/audit-logs/`
Latest 100 audit-log rows.

Response item:

```json
{
  "id": 1,
  "user_id": "admin-uuid",
  "user_role": "admin",
  "action_key": "ORDER_STATUS_UPDATED",
  "entity_type": "ORDER",
  "entity_id": "ORDER-2001",
  "changes": {
    "old": "approved",
    "new": "out_for_delivery"
  },
  "created_at": "2026-07-10T10:00:00+05:30"
}
```

## Payout APIs

### GET `/admin/payouts/`
Paginated payout list.

Query params:
- `writer_id`
- `page`
- `page_size`

### POST `/admin/payouts/`
Create payout.

Payload:

```json
{
  "writer_id": "writer-uuid",
  "amount": "1500.00",
  "period_start": "2026-07-01",
  "period_end": "2026-07-10"
}
```

### PATCH `/admin/payouts/{payout_id}/process/`
Mark payout processed.

Payload:

```json
{
  "reference_id": "BANKREF123"
}
```

Response:

```json
{
  "id": "payout-uuid",
  "writer_id": "writer-uuid",
  "amount": "1500.00",
  "status": "processed",
  "reference_id": "BANKREF123",
  "period_start": "2026-07-01",
  "period_end": "2026-07-10",
  "processed_at": "2026-07-10T10:00:00+05:30",
  "created_at": "2026-07-10T09:00:00+05:30"
}
```

## Dangerous Operations

### POST `/admin/settings/wipe-orders/`
Factory reset for order-related data.

Response:

```json
{
  "message": "Factory reset complete. All order data has been wiped.",
  "deleted_count": 120
}
```

This endpoint is destructive. The mobile app should protect it with an explicit confirmation flow and ideally hide it from general operators.
