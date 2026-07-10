# Alanaatii Mobile API Guide: User

## Purpose
This document describes every backend API the customer mobile app should use.
All endpoints are rooted at:

```text
/api/v1/
```

The mobile user app is expected to mirror the existing web flow closely, especially for:
- registration and login
- catalog browsing
- order creation
- payment verification waiting state
- questionnaire completion
- script review and revision
- delivery tracking
- reviews and support

## Authentication and Transport

### Auth model
- JWT access token in `Authorization: Bearer <token>`
- refresh token via `/auth/token/refresh/`
- user-only endpoints require `role=user`

### Pagination shape

```json
{
  "count": 40,
  "total_pages": 2,
  "current_page": 1,
  "next": "https://domain/api/v1/orders/my/?page=2",
  "previous": null,
  "results": []
}
```

### Common error patterns

```json
{
  "error": true,
  "message": "Order not found."
}
```

```json
{
  "detail": "Authentication credentials were not provided."
}
```

```json
{
  "field_name": ["This field is required."]
}
```

## Customer App Flow

### 1. App bootstrap
At app launch the mobile app typically needs:
- `/settings/`
- `/catalog/`
- `/questions/` when preparing questionnaire
- `/reviews/`
- `/faq/`
- `/site-steps/`

### 2. Authentication
User can:
- register with email/password
- login with email/password
- login with Google
- refresh token
- logout

### 3. Catalog and checkout
The user picks a product and catalog options, enters recipient and delivery data, uploads payment screenshot if the UI is sending it as part of checkout, and creates an order through `/orders/`.

New order behavior:
- order starts in `payment_pending`
- backend creates a transaction row with status `pending`
- backend emails customer and notifies admins

### 4. Payment verification
Admin verifies or rejects payment.

If verified:
- `letterPaper` goes directly to `order_placed`
- other orders with no questionnaire answers go to `awaiting_details`
- other orders with answers already present go to `order_placed`

If rejected:
- order goes to `payment_rejected`
- user can re-upload screenshot via `/orders/{order_id}/upload-screenshot/`

### 5. Questionnaire
For applicable products the user answers mandatory questions via `/orders/{order_id}/questionnaire/`.

After submission:
- order becomes `order_placed`
- backend may auto-assign a writer

### 6. Writer and script stage
- writer accepts assignment
- order becomes `accepted_by_writer`
- writer submits script
- order becomes `customer_review`

User then chooses:
- approve
- request revision

### 7. Approval branches
If product type is `script`:
- user approval moves order straight to `delivered`
- script is auto-delivered digitally

If product is physical:
- user approval moves order to `approved`
- admin later moves it to `under_writing`, `out_for_delivery`, then `delivered`

### 8. Review and support
After delivery, the app can:
- submit testimonial
- read notifications
- send support messages

## User Authentication APIs

### POST `/auth/user/register/`
Register a new user.

Payload:

```json
{
  "full_name": "Customer Name",
  "email": "customer@example.com",
  "phone_wa": "9999999999",
  "password": "StrongPassword123",
  "password_confirm": "StrongPassword123",
  "has_consented": true
}
```

Response:

```json
{
  "message": "Account created successfully.",
  "tokens": {
    "refresh": "jwt-refresh",
    "access": "jwt-access"
  },
  "user": {
    "id": "uuid",
    "full_name": "Customer Name",
    "email": "customer@example.com",
    "phone_wa": "9999999999",
    "address_def": null,
    "city_def": null,
    "pincode_def": null,
    "birthday": null,
    "anniversary": null,
    "auth_provider": "password",
    "created_at": "2026-07-10T10:00:00+05:30"
  }
}
```

### POST `/auth/user/login/`
Email/password login.

Payload:

```json
{
  "email": "customer@example.com",
  "password": "StrongPassword123",
  "has_consented": true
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
    "full_name": "Customer Name",
    "email": "customer@example.com",
    "phone_wa": "9999999999"
  }
}
```

### POST `/auth/user/google/`
Google login/register.

Payload:

```json
{
  "id_token": "google-id-token",
  "has_consented": true
}
```

Response:

```json
{
  "message": "Google login successful.",
  "is_new_account": false,
  "tokens": {
    "refresh": "jwt-refresh",
    "access": "jwt-access"
  },
  "user": {
    "id": "uuid",
    "full_name": "Customer Name",
    "email": "customer@example.com",
    "auth_provider": "google"
  }
}
```

### POST `/auth/user/request-otp/`
Request OTP for password reset.

Payload:

```json
{
  "email": "customer@example.com",
  "purpose": "reset_password"
}
```

### POST `/auth/user/reset-password/`
Reset password using OTP.

Payload:

```json
{
  "email": "customer@example.com",
  "code": "123456",
  "new_password": "NewPassword123"
}
```

### POST `/auth/user/update-password/`
Update password using OTP while logged in.

Payload:

```json
{
  "code": "123456",
  "new_password": "NewPassword123"
}
```

### POST `/auth/change-password/`
Change password using current password.

Payload:

```json
{
  "current_password": "OldPassword123",
  "new_password": "NewPassword123"
}
```

### POST `/auth/token/refresh/`
Refresh token endpoint.

### POST `/auth/logout/`
Logout endpoint.

### GET `/auth/sidebar-stats/`
Small authenticated stats payload for current user.

## User Profile APIs

### GET `/user/profile/`
Fetch logged-in user profile.

Response:

```json
{
  "id": "uuid",
  "full_name": "Customer Name",
  "email": "customer@example.com",
  "phone_wa": "9999999999",
  "address_def": "Home address",
  "city_def": "Hyderabad",
  "pincode_def": "500001",
  "birthday": "1995-01-01",
  "anniversary": null,
  "auth_provider": "password",
  "created_at": "2026-07-10T10:00:00+05:30"
}
```

### PUT or PATCH `/user/profile/`
Update profile.

Payload:

```json
{
  "full_name": "Updated Name",
  "phone_wa": "9999999999",
  "address_def": "Updated address",
  "city_def": "Hyderabad",
  "pincode_def": "500001",
  "birthday": "1995-01-01",
  "anniversary": null
}
```

## User Address APIs

### GET `/user/addresses/`
List saved addresses.

Response item:

```json
{
  "id": "uuid",
  "label": "Home",
  "receiver_name": "Recipient Name",
  "phone": "9999999999",
  "address": "Street address",
  "city": "Hyderabad",
  "pincode": "500001",
  "is_primary": true
}
```

### POST `/user/addresses/`
Create address.

Payload:

```json
{
  "label": "Home",
  "receiver_name": "Recipient Name",
  "phone": "9999999999",
  "address": "Street address",
  "city": "Hyderabad",
  "pincode": "500001",
  "is_primary": true
}
```

Notes:
- if `phone` is missing, backend falls back to the user's stored phone
- if still empty, backend inserts a failsafe number

### GET `/user/addresses/{address_id}/`
Fetch one saved address.

### PUT `/user/addresses/{address_id}/`
Update one saved address.

### DELETE `/user/addresses/{address_id}/`
Delete one saved address.

Response:

```json
{
  "message": "Address deleted."
}
```

## Public Configuration and Catalog APIs

### GET `/settings/`
Public site settings used during checkout.

Response:

```json
{
  "master_upi_id": "alanaatii@upi",
  "support_email": "support@alanaatii.com",
  "support_whatsapp": "+919999999999",
  "min_delivery_lead_days": 7,
  "maintenance_mode": false,
  "default_delivery_fee": "100.00",
  "master_qr_code": "https://cdn.example.com/qr.png",
  "pincode_rules": [],
  "day_rules": []
}
```

### GET `/catalog/`
Fetch active catalog items.

Query params:
- `category`
- `compatible_with`

Response item:

```json
{
  "id": "catalog-uuid",
  "category": "paper",
  "title": "Ivory Paper",
  "price": "299.00",
  "description": "Premium paper",
  "image_url": "https://cdn.example.com/paper.png",
  "is_active": true,
  "requires_custom_length": false,
  "fits_all_boxes": true,
  "compatible_boxes": [],
  "created_at": "2026-07-10T10:00:00+05:30"
}
```

Behavior:
- catalog requests without `compatible_with` are cached
- `compatible_with` is resolved fresh because compatibility is item-specific

### GET `/questions/`
Fetch public questionnaire prompts for a relation type.

Query params:
- `relation_type`

Response:

```json
[
  {
    "id": 1,
    "question_text": "How did you meet?",
    "display_order": 1,
    "is_required": true,
    "is_active": true,
    "created_at": "2026-07-10T10:00:00+05:30"
  }
]
```

### POST `/coupons/validate/`
Validate coupon before checkout.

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

## Order APIs

### POST `/orders/`
Create order. This is the main checkout endpoint.

Payload:

```json
{
  "product_type": "letterBoxGift",
  "customer_name": "Customer Name",
  "customer_country_code": "+91",
  "customer_phone": "9999999999",
  "customer_email": "customer@example.com",
  "recipient_name": "Recipient Name",
  "recipient_country_code": "+91",
  "recipient_phone": "8888888888",
  "primary_contact": "sender",
  "relation": "wife",
  "address": "Street address",
  "city": "Hyderabad",
  "pincode": "500001",
  "message_content": "Core message",
  "special_notes": "Use a romantic tone",
  "paper_quantity": 1,
  "delivery_date": "2026-07-20",
  "coupon_code": "LOVE10",
  "express_script": false,
  "custom_letter_length": "1",
  "letter_theme": "theme-uuid",
  "text_style": "style-uuid",
  "paper": "paper-uuid",
  "box": "box-uuid",
  "gift": "gift-uuid",
  "script_package": null
}
```

Response:

```json
{
  "message": "Order placed successfully! Payment is pending verification.",
  "order": {
    "id": "ORDER-2001",
    "product_type": "letterBoxGift",
    "status": "payment_pending",
    "customer_name": "Customer Name",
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
    "created_at": "2026-07-10T10:00:00+05:30"
  }
}
```

Important mobile behavior:
- use the returned order ID immediately
- show payment verification waiting state
- do not assume payment is approved just because order creation succeeded

### GET `/orders/my/`
Paginated current user's orders.

Response item contains summary fields the web app uses:
- order identity
- customer and recipient info
- pricing breakdown
- current status
- assigned/submitted timestamps
- selected catalog names
- writer reference and writer name
- current `script_content`

### GET `/orders/scripts-to-review/`
Returns only user orders in:
- `customer_review`
- `revision_requested`
- `script_submitted`

Useful for an inbox-style “script waiting for your action” screen.

### GET `/orders/{order_id}/`
Fetch full order detail.

Response includes:
- all order fields
- selected catalog names and images
- `status_history`
- `script_versions`
- `latest_transaction`
- enriched `user_answers`

Important note:
- `status_history` is returned newest first and limited to the latest 10 entries
- `script_versions` are returned newest version first

### POST `/orders/{order_id}/questionnaire/`
Submit relationship answers.

Payload:

```json
{
  "answers": [
    {
      "question_id": 1,
      "answer": "We met in college"
    },
    {
      "question_id": 2,
      "answer": "She loves handwritten things"
    }
  ]
}
```

Response:

```json
{
  "message": "Details submitted. Your order is now being processed.",
  "status": "order_placed"
}
```

### POST `/orders/{order_id}/script-action/`
Customer approves script or requests revision.

Approve payload:

```json
{
  "action": "approve"
}
```

Revision payload:

```json
{
  "action": "revision",
  "feedback": "Please make it more personal and mention our first trip."
}
```

Approve response:

```json
{
  "message": "Script approved! We will begin writing your letter.",
  "status": "approved"
}
```

Revision response:

```json
{
  "message": "Revision request submitted.",
  "status": "revision_requested"
}
```

Behavior:
- if product type is `script`, approval moves order straight to `delivered`
- otherwise approval moves order to `approved`
- revision is only allowed from `customer_review`

### POST `/orders/{order_id}/cancel/`
Cancel order.

Response:

```json
{
  "message": "Order cancelled.",
  "status": "cancelled"
}
```

Rule:
- cancellation is blocked once writer has accepted

### POST `/orders/{order_id}/upload-screenshot/`
Re-upload payment screenshot.

Content type:
- `multipart/form-data`

Field:
- `screenshot`

Response:

```json
{
  "message": "Payment screenshot uploaded.",
  "url": "https://cdn.example.com/payment_screenshot.png"
}
```

Rules:
- allowed only in `payment_pending` or `payment_rejected`
- max file size is 5 MB

## Notifications APIs

### GET `/notifications/`
Latest 50 notifications for the current user.

Response item:

```json
{
  "id": 1,
  "type": "script",
  "title": "Your Script is Ready!",
  "message": "The writer has completed your script for order ORDER-2001. Please review it.",
  "is_read": false,
  "order_id": "ORDER-2001",
  "created_at": "2026-07-10T10:00:00+05:30"
}
```

### GET `/notifications/unread-count/`

```json
{
  "unread_count": 2
}
```

### POST `/notifications/{id}/read/`

```json
{
  "message": "Marked as read."
}
```

### PATCH `/notifications/read-all/`

```json
{
  "message": "All notifications marked as read."
}
```

### GET `/secure-link/`
Validate token from email-driven links.

Query params:
- `token`

Response:

```json
{
  "valid": true,
  "link_type": "form_fill",
  "order_id": "ORDER-2001"
}
```

The app can use this to deep-link into questionnaire or script review screens.

## Reviews, FAQ, Site Content, and Support APIs

### GET `/reviews/`
Fetch public published reviews.

Response item:

```json
{
  "id": 1,
  "customer_name": "Happy Customer",
  "rating": 5,
  "content": "Amazing experience",
  "video_url": "https://cdn.example.com/review.mp4",
  "is_published": true,
  "created_at": "2026-07-10T10:00:00+05:30"
}
```

### POST `/reviews/submit/`
Submit testimonial after delivery.

Content type:
- `multipart/form-data` when sending video

Fields:
- `customer_name`
- `rating`
- `content`
- `order_id`
- optional `video`

Response:

```json
{
  "message": "Thank you! Your review has been submitted for moderation."
}
```

Rules:
- video must be a real video mime type
- max size 25 MB
- review is not publicly visible until admin publishes it

### GET `/faq/`
Fetch public FAQs.

### GET `/site-steps/`
Fetch home/landing step content for onboarding or education screens.

### POST `/support/`
Create support request.

Payload:

```json
{
  "name": "Customer Name",
  "email": "customer@example.com",
  "phone": "9999999999",
  "message": "I need help with my order"
}
```

Response:

```json
{
  "message": "Message received. We will get back to you soon."
}
```

## Mobile Implementation Notes

### Recommended local state machine
The mobile app should explicitly map these user-facing screens to backend statuses:

- `payment_pending`: waiting for verification
- `payment_rejected`: prompt screenshot re-upload
- `awaiting_details`: show questionnaire CTA
- `order_placed`: order confirmed, waiting assignment/production
- `assigned_to_writer`: writer assignment pending
- `accepted_by_writer`: writer actively drafting
- `customer_review`: show script review actions
- `revision_requested`: show revision pending state
- `approved`: physical production approved
- `under_writing`: artist/calligraphy production underway
- `out_for_delivery`: show shipment card
- `delivered`: show completion, review CTA
- `cancelled`: closed
- `refunded`: closed with refund

### Payload formatting notes
- dates should be sent as `YYYY-MM-DD`
- decimals may come back as strings
- nullable fields are common across recipient, shipping, and tracking data
- `user_answers` should be treated as an array, not an object

### Traffic and performance notes
- use paginated order listing instead of fetching all orders in one request
- cache static/public responses client-side where safe: settings, FAQ, reviews, site steps
- poll notifications and unread count sparingly
- avoid aggressive refetch on every app resume; rely on detail screen refreshes for active orders
