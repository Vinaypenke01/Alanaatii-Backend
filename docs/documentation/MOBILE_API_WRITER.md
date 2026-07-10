# Alanaatii Mobile API Guide: Writer

## Purpose
This document describes every backend API required by the writer mobile application.
All endpoints are rooted at:

```text
/api/v1/
```

Writer tokens must carry `role=writer`.

## Authentication and Response Basics

### Authentication
- Access token: `Authorization: Bearer <access_token>`
- Refresh token: `/auth/token/refresh/`
- Writer-only endpoints reject `user` and `admin` tokens

### Common list response
Writer endpoints are mixed:
- some return raw arrays
- some return paginated envelopes

The mobile app must support both patterns.

Paginated shape:

```json
{
  "count": 25,
  "total_pages": 2,
  "current_page": 1,
  "next": "https://domain/api/v1/writer/payouts/?page=2",
  "previous": null,
  "results": []
}
```

### Common error shapes

```json
{
  "error": true,
  "message": "Access denied or assignment not found."
}
```

```json
{
  "detail": "Authentication credentials were not provided."
}
```

```json
{
  "non_field_errors": ["Invalid email or password."]
}
```

## Writer Lifecycle in the Platform

### 1. Writer login
Writer authenticates and receives JWTs with `role=writer`.

### 2. Assignment inbox
Admin or system assigns an order:
- assignment row is created as `pending`
- order status becomes `assigned_to_writer`
- writer receives notification/email

### 3. Accept or decline
If writer accepts:
- assignment becomes `accepted`
- backend calculates `submission_due_at`
- order becomes `accepted_by_writer`

If writer declines:
- assignment becomes `declined`
- order becomes `assignment_rejected`
- admin is notified

### 4. Drafting
Writer uses:
- assignment list
- order detail
- draft autosave endpoint

### 5. Submit script
Writer submits content:
- new `ScriptVersion` row created
- order moves to `customer_review`
- latest content is copied into `order.script_content`
- draft is deleted

### 6. Revision cycle
If customer requests revision:
- order becomes `revision_requested`
- writer gets notification
- assignment gets a fresh 24-hour `submission_due_at`

### 7. Completion
When customer approves:
- if digital script-only product: order moves to `delivered`
- otherwise order moves to `approved`
- writer assignment is marked `completed`

## Writer Authentication APIs

### POST `/auth/writer/login/`
Writer login.

Payload:

```json
{
  "email": "writer@alanaatii.com",
  "password": "WriterPassword123"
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
    "full_name": "Writer Name",
    "email": "writer@alanaatii.com",
    "phone": "9999999999",
    "phone_alt": null,
    "address": "Writer address",
    "languages": ["English", "Hindi"],
    "status": "active",
    "active_job_count": 2,
    "assigned_count": 12,
    "pending_response_count": 1,
    "active_scripts_count": 2,
    "pending_revisions_count": 1,
    "rejected_count": 2,
    "approved_count": 8,
    "delayed_submissions_count": 0
  }
}
```

### POST `/auth/writer/request-otp/`
Request OTP for password reset.

Payload:

```json
{
  "email": "writer@alanaatii.com",
  "purpose": "reset_password"
}
```

### POST `/auth/writer/reset-password/`
Reset password using OTP.

Payload:

```json
{
  "email": "writer@alanaatii.com",
  "code": "123456",
  "new_password": "NewWriterPassword123"
}
```

### POST `/auth/writer/update-password/`
Update password using OTP while logged in.

Payload:

```json
{
  "code": "123456",
  "new_password": "NewWriterPassword123"
}
```

### POST `/auth/change-password/`
Change current password.

Payload:

```json
{
  "current_password": "OldWriterPassword123",
  "new_password": "NewWriterPassword123"
}
```

### POST `/auth/token/refresh/`
Refresh access token.

### POST `/auth/logout/`
Logout endpoint.

### GET `/auth/sidebar-stats/`
Small authenticated counters payload for writer UI.

## Writer Profile APIs

### GET `/writer/profile/`
Fetch current writer profile.

Response:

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
  "assigned_count": 12,
  "pending_response_count": 1,
  "active_scripts_count": 2,
  "pending_revisions_count": 1,
  "rejected_count": 2,
  "approved_count": 8,
  "delayed_submissions_count": 0
}
```

### PUT or PATCH `/writer/profile/`
Update writer profile fields.

Payload:

```json
{
  "full_name": "Updated Writer Name",
  "phone": "9999999999",
  "phone_alt": "8888888888",
  "address": "Updated address",
  "languages": ["English", "Tamil"],
  "status": "active"
}
```

## Assignment APIs

### GET `/writer/assignments/`
List writer assignments.

Query params:
- `status`

Response item:

```json
{
  "id": 101,
  "order_id": "ORDER-2001",
  "writer_id": "writer-uuid",
  "status": "pending",
  "decline_reason": null,
  "assigned_at": "2026-07-10T10:00:00+05:30",
  "responded_at": null,
  "submission_due_at": null,
  "order_detail": {
    "id": "ORDER-2001",
    "product_type": "letterBoxGift",
    "status": "assigned_to_writer",
    "customer_name": "Customer Name",
    "recipient_name": "Recipient Name",
    "total_amount": "1499.00",
    "writer_name": "Writer Name"
  }
}
```

Recommended tabs:
- `pending`
- `accepted`
- `declined`
- `completed`

### POST `/writer/assignments/{assignment_id}/accept/`
Accept assignment.

Payload:
- no body required

Response:

```json
{
  "message": "Assignment accepted.",
  "status": "accepted"
}
```

Backend side effects:
- assignment gets `responded_at`
- assignment gets `submission_due_at` using `script_submission_deadline_days`
- order becomes `accepted_by_writer`

### POST `/writer/assignments/{assignment_id}/decline/`
Decline assignment.

Payload:

```json
{
  "reason": "I am unavailable for the next two days."
}
```

Response:

```json
{
  "message": "Assignment declined.",
  "status": "declined"
}
```

Backend side effects:
- order becomes `assignment_rejected`
- admin is notified
- decline reason is stored

## Writer Order APIs

### GET `/writer/orders/`
List orders linked to current writer using assignment status.

Query params:
- `status`

Default behavior:
- if no query param provided, backend defaults to `accepted`

Response item:

```json
[
  {
    "assignment_id": "101",
    "order": {
      "id": "ORDER-2001",
      "product_type": "letterBoxGift",
      "status": "accepted_by_writer",
      "customer_name": "Customer Name",
      "recipient_name": "Recipient Name",
      "relation": "wife",
      "total_amount": "1499.00",
      "delivery_date": "2026-07-20",
      "writer_name": "Writer Name",
      "script_content": null
    },
    "status": "accepted",
    "assigned_at": "2026-07-10T10:00:00+05:30"
  }
]
```

### GET `/writer/orders/{order_id}/`
Full order detail for assigned writer.

Response:
- full `OrderDetailSerializer` payload
- plus `submission_due_at`
- plus `assignment_status`
- plus `assignment_id`

Important fields mobile should display:
- customer info
- recipient info
- relation
- `message_content`
- `special_notes`
- `user_answers`
- prior `script_versions`
- `revision_note`
- `submission_due_at`

### POST `/writer/orders/{order_id}/submit-script/`
Submit script version.

Payload:

```json
{
  "content": "Dear love, ...",
  "writer_note": "Focused on a soft emotional tone."
}
```

Response:

```json
{
  "message": "Script submitted successfully.",
  "version": {
    "id": 11,
    "order": "ORDER-2001",
    "writer": "writer-uuid",
    "version_num": 2,
    "content": "Dear love, ...",
    "writer_note": "Focused on a soft emotional tone.",
    "created_at": "2026-07-10T18:30:00+05:30",
    "writer_name": "Writer Name",
    "revision_request": "Please make it more personal."
  }
}
```

Backend behavior:
- version number auto-increments
- order becomes `customer_review`
- order `script_content` is synced with the submitted content
- draft is deleted
- if revision submission is late, writer delay metrics may increase

## Draft APIs

### GET `/writer/orders/{order_id}/draft/`
Fetch current autosaved draft.

Response:

```json
{
  "draft_content": "Current draft text",
  "last_saved_at": "2026-07-10T17:45:00+05:30"
}
```

If no draft exists:

```json
{
  "draft_content": "",
  "last_saved_at": null
}
```

### PUT `/writer/orders/{order_id}/draft/`
Autosave draft.

Payload:

```json
{
  "draft_content": "Updated draft text"
}
```

Response:

```json
{
  "message": "Draft saved.",
  "last_saved_at": "2026-07-10T17:46:00+05:30"
}
```

Mobile guidance:
- debounce saves
- do not call on every keystroke
- save on pause, screen blur, and app background

## Writer Stats and Payout APIs

### GET `/writer/stats/`
Writer dashboard counts.

Response:

```json
{
  "active_jobs": 2,
  "completed_jobs": 8,
  "pending_payouts": 1
}
```

Note:
- current implementation calculates `completed_jobs` from accepted assignments whose order status is `delivered`

### GET `/writer/payouts/`
List writer payouts.

Response item:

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

Payout statuses:
- `pending`
- `processed`
- `failed`

## Notification APIs

### GET `/notifications/`
Latest 50 writer notifications.

Response item:

```json
{
  "id": 55,
  "type": "revision",
  "title": "Revision Requested",
  "message": "Customer has requested changes for order ORDER-2001.",
  "is_read": false,
  "order_id": "ORDER-2001",
  "created_at": "2026-07-10T10:00:00+05:30"
}
```

Common writer notification types:
- `assignment`
- `revision`
- `deadline_alert`
- `payout`

### GET `/notifications/unread-count/`

```json
{
  "unread_count": 3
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

## Secure Link API

### GET `/secure-link/`
Validate email deep-link token.

Query params:
- `token`

Response:

```json
{
  "valid": true,
  "link_type": "script_review",
  "order_id": "ORDER-2001"
}
```

Writers generally will not use this in normal app flows, but it is part of the shared notification system.

## Operational Notes for Writer Mobile App

### Status-to-screen mapping
- assignment `pending`: show accept/decline CTA
- assignment `accepted` + order `accepted_by_writer`: active drafting state
- order `revision_requested`: show revision badge and revision note prominently
- order `customer_review`: submitted, waiting for customer
- order `approved` or `delivered`: completed work state

### Important backend deadlines
- acceptance SLA is configured in site settings as `writer_acceptance_sla_hours`
- submission deadline is configured in site settings as `script_submission_deadline_days`
- revision resubmission currently resets to 24 hours

### Traffic and sync recommendations
- poll notifications lightly rather than aggressively
- refresh assignment list on foreground and after accept/decline/submit
- cache draft locally in addition to backend autosave
- always re-fetch order detail before submitting script if the draft session was long, to avoid acting on stale status
