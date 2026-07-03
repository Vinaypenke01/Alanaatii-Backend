# Alanaatii Backend — Setup & Run Guide

## Prerequisites
- Python 3.11+
- pip

---

## 1. Create & Activate Virtual Environment

```bash
cd e:\Client-Projects\alanaatii\repo\Alanaatii-Backend

python -m venv venv

# Windows
venv\Scripts\activate

# Mac/Linux
source venv/bin/activate
```

If the checked-in `venv` does not start correctly on your machine, recreate it locally before continuing.
This repo's bundled environment may point to a Python installation path that only exists on another workstation.

## 2. Install Dependencies

```bash
pip install -r requirements.txt
```

## 3. Environment Variables
The `.env` file is pre-configured with:
- Railway PostgreSQL URL
- Gmail SMTP credentials
- CORS for localhost:5173

No changes needed for development.

## 4. Run Django System Check

```bash
python manage.py check
```
Expected: `System check identified no issues (0 silenced).`

If `venv\Scripts\python.exe` fails with an error about a missing or inaccessible base interpreter, rebuild the virtual environment:

```bash
rmdir /s /q venv
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python manage.py check
```

## 5. Run Migrations

```bash
python manage.py migrate
```

## ⚙️ Order Lifecycle Flowchart

The following Unicode flowchart and step guide illustrate the complete, system-wide order flow including payments, questionnaire fill options, assignments, and revisions.

```text
┌────────────────────────────────────────────────────────────────────────┐
│                      ALANAATII ORDER LIFECYCLE                         │
└────────────────────────────────────────────────────────────────────────┘

     CUSTOMER                    PLATFORM / ADMIN                WRITER
        │                               │                           │
  [1] Configure Gift                    │                           │
      & Checkout ──────────────────────►│                           │
        │                               │                           │
    (Select Questionnaire Path)         │                           │
    ├── A: Upfront Details ────────────►│                           │
    └── B: Skip Questionnaire ─────────►│                           │
        │                               │                           │
  [2] Upload Payment Proof ────────────►│                           │
        │                               │                           │
        │                         [3] Verify Payment                │
        │                         (Admin Approves)                  │
        │                               │                           │
        │                         (If Path B chosen)                │
        │◄───────────────────────── Send Form Link                  │
        │                               │                           │
  [3a] Fill Details Later ─────────────►│                           │
        │                               │                           │
        │                         [4] Assign Script ───────────────►│
        │                               │                           │
        │                               │                     Accept / Decline
        │                               │                     (If declined,
        │                               │                      reassign)
        │                               │                           │
        │                               │                  [5] Submit Draft
        │                               │◄──────────────────────────┤
        │                               │                           │
  [6] Review Script ◄───────────────────┤                           │
        │                               │                           │
        ├── A: Revision Requested ──────┼──────────────────────────►│
        │                               │                  Refine & Resubmit
        │                               │◄──────────────────────────┤
        └── B: Script Approved ────────►│                           │
                                        │                           │
                                  [7] Ship & Deliver                │
                                  (Order Dispatched)                │
                                        │                           │
                                  [8] Release Payout ──────────────►│
                                  (Close Assignment)
```

### 📋 Detailed Order Lifecycle Steps

| Step | Participant | Action Description | System Status Transition |
|---|---|---|---|
| **1** | **Customer** | Selects letter style, paper, boxes, and add-on gifts. Chooses to either fill the questionnaire upfront or skip to fill it later. | `Pending Payment` |
| **2** | **Customer** | Uploads transaction ID / screenshot for bank/UPI verification. | `Payment Verification` |
| **3** | **Admin** | Reviews payment proof. Once validated, system registers order. (If questionnaire was skipped, the customer receives a secure link to submit details). | `Verified` |
| **4** | **Admin / System** | System matches script parameters and assigns it to a professional writer. | `Pending Writer` |
| **5** | **Writer** | Accepts/declines assignment. Drafts script copy and uploads to platform. | `In Writing` ➜ `Script Submitted` |
| **6** | **Customer** | Receives email/dashboard alert to review drafted script. Approves draft or requests revisions. | `Revision Requested` / `Script Approved` |
| **7** | **Admin** | Prints letter on selected paper, packages in chosen boxes/gifts, and dispatches the parcel. | `Dispatched` ➜ `Delivered` |
| **8** | **Admin** | Approves and settles writer's payout balance for successfully completed assignment. | `Payout Completed` |

## 💎 Premium Architecture Features

- **Hybrid Authentication Engine**: 
  - Toggle between **Traditional Email/Password** and **Google OAuth 2.0** via `.env`.
  - Automatic user provisioning upon Google login.
- **Universal Questionnaire Engine**: 
  - Simplified order flow with a unified questionnaire for all relationships.
  - Dynamic question management via Admin Panel.
  - **Post-Checkout Questionnaire Form Fill**: Allows users to check out instantly by skipping details, creating a secure link (`FORM_FILL`) to be completed later under their dashboard.
- **Forced Authentication Flow**: 
  - All orders are strictly tied to authenticated users, ensuring 100% order traceability.
- **Advanced Payment Auditing**: 
  - Admin-mandated `bank_transaction_id` mapping for manual UPI/Bank verification.
  - Private **Internal Notes** for staff-only communication on orders.
- **Optimized Analytics views**:
  - Leverages database-side aggregates (`Sum`, `Avg`, `Count`, `ExpressionWrapper`) to compile comprehensive financials, writer performance stats, and catalog breakdowns in less than ~1 sec.
- **Dynamic Site Settings**:
  - Configuration items such as `ADMIN_NOTIFICATION_EMAIL` are managed dynamically in the database via singleton `SiteSettings` models rather than being hardcoded in env files.
- **Notification Recovery**: 
  - Manual "Resend Notification" tool for Admins to help customers who missed emails.

## 6. Create First Admin Account

```bash
python manage.py shell
```

Then in the shell:
```python
from apps.accounts.models import Admin
admin = Admin(full_name='Super Admin', email='admin@alanaatii.com', role='super_admin', is_active=True, is_staff=True)
admin.set_password('Admin@1234')
admin.save()
print('Admin created')

```

## 7. Start Development Server

```bash
python manage.py runserver 8000
```

## 8. API Documentation

Visit: http://localhost:8000/api/docs/

---

## API Overview

### Auth Endpoints
| Method | URL | Description |
|--------|-----|-------------|
| POST | `/api/v1/auth/user/register/` | Customer registration |
| POST | `/api/v1/auth/user/login/` | Customer login |
| POST | `/api/v1/auth/writer/login/` | Writer login |
| POST | `/api/v1/auth/admin/login/` | Admin login |
| POST | `/api/v1/auth/token/refresh/` | Refresh JWT |

### Public Endpoints
| Method | URL | Description |
|--------|-----|-------------|
| GET | `/api/v1/catalog/?category=paper` | Browse catalog |
| GET | `/api/v1/relations/` | Relation categories |
| GET | `/api/v1/settings/` | UPI & support info |
| GET | `/api/v1/questions/?relation_type=Mother` | Questionnaire |
| POST | `/api/v1/coupons/validate/` | Validate coupon |
| POST | `/api/v1/orders/` | Place order (guest OK) |
| GET | `/api/v1/reviews/` | Published reviews |
| POST | `/api/v1/reviews/submit/` | Submit review |
| GET | `/api/v1/faq/` | FAQ |
| POST | `/api/v1/support/` | Contact form |

### Customer Dashboard (JWT required)
| Method | URL | Description |
|--------|-----|-------------|
| GET | `/api/v1/orders/my/` | My orders |
| GET | `/api/v1/orders/<id>/` | Order detail |
| POST | `/api/v1/orders/<id>/questionnaire/` | Submit answers |
| POST | `/api/v1/orders/<id>/script-action/` | Approve/revise |
| POST | `/api/v1/orders/<id>/cancel/` | Cancel order |
| GET/PUT | `/api/v1/user/profile/` | Profile |
| GET/POST | `/api/v1/user/addresses/` | Saved addresses |
| GET | `/api/v1/notifications/` | Notifications |

### Writer Portal (JWT required)
| Method | URL | Description |
|--------|-----|-------------|
| GET | `/api/v1/writer/assignments/` | My assignments |
| POST | `/api/v1/writer/assignments/<id>/accept/` | Accept |
| POST | `/api/v1/writer/assignments/<id>/decline/` | Decline |
| GET | `/api/v1/writer/orders/` | Assigned orders |
| POST | `/api/v1/writer/orders/<id>/submit-script/` | Submit script |
| GET/PUT | `/api/v1/writer/orders/<id>/draft/` | Auto-save draft |
| GET | `/api/v1/writer/payouts/` | My payouts |
| GET | `/api/v1/writer/stats/` | Statistics |

### Admin Panel (JWT required)
| Method | URL | Description |
|--------|-----|-------------|
| GET | `/api/v1/admin/orders/` | All orders (filterable) |
| PATCH | `/api/v1/admin/orders/<id>/status/` | Update status |
| POST | `/api/v1/admin/orders/<id>/reassign/` | Reassign writer |
| GET | `/api/v1/admin/payments/` | Pending payments |
| POST | `/api/v1/admin/payments/<id>/verify/` | Verify payment |
| POST | `/api/v1/admin/payments/<id>/reject/` | Reject payment |
| GET | `/api/v1/admin/analytics/` | Dashboard analytics |
| GET/POST | `/api/v1/admin/writers/` | Writer management |
| GET/POST | `/api/v1/admin/catalog/` | Catalog management |
| GET/PUT | `/api/v1/admin/settings/` | Site settings |
| GET/POST | `/api/v1/admin/coupons/` | Coupon management |
| GET/POST | `/api/v1/admin/payouts/` | Payout management |
| GET | `/api/v1/admin/refunds/` | Refunds |
| GET | `/api/v1/admin/support/` | Support messages |
| GET | `/api/v1/admin/audit-logs/` | Audit trail |

---

## JWT Usage

All protected endpoints require:
```
Authorization: Bearer <access_token>
```

Token payload contains `role` field: `user`, `writer`, or `admin`.

