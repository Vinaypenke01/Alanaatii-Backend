# Backend Dev Checklist

Use this checklist when setting up or re-validating the Django backend locally.

## 1. Python

- Use Python `3.11+`
- Verify it is available:

```powershell
python --version
```

## 2. Recreate The Virtual Environment If Needed

The checked-in `venv` may reference a machine-specific Python path.
If `venv\Scripts\python.exe` fails, rebuild it locally.

```powershell
cd E:\Client-Projects\alanaatii\repo\Alanaatii-Backend
rmdir /s /q venv
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

## 3. Environment File

- Copy `.env.example` to `.env` if `.env` is missing
- Confirm these values are set for local work:
  - `DEBUG=True`
  - `DATABASE_URL`
  - `SECRET_KEY`
  - `CORS_ALLOWED_ORIGINS`
  - `FRONTEND_URL`

## 4. Core Validation

Run these in order:

```powershell
python manage.py check
python manage.py migrate
python manage.py runserver 8000
```

Or run the repo-local smoke check:

```powershell
.\smoke_check.ps1

# Git Bash
./smoke_check.sh
```

Expected for `check`:

```text
System check identified no issues (0 silenced).
```

## 5. Common Failure Modes

- `python.exe` access or missing-base-interpreter errors:
  - recreate `venv`
- import or package errors:
  - rerun `pip install -r requirements.txt`
- database connection errors:
  - verify `DATABASE_URL`
- frontend auth/CORS issues:
  - verify `CORS_ALLOWED_ORIGINS` and `FRONTEND_URL`
- `smoke_check.ps1` fails before Django starts:
  - confirm `venv\Scripts\python.exe` exists and comes from a locally recreated venv

## 6. Current Project Notes

- Frontend verification is healthy enough to use:
  - `npm.cmd test` passes
  - `npm.cmd run build` passes
- Frontend lint still has broad type debt and should not be treated as a backend setup blocker
