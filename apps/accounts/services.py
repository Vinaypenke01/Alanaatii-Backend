"""
Accounts services — business logic for auth and user management.
Views should call services, not contain logic directly.
"""
import logging
from .models import User, Writer, Admin, UserAddress
from .serializers import get_tokens_for_user

logger = logging.getLogger('apps')


def register_user(data: dict) -> dict:
    """Create a new customer account and return JWT tokens."""
    from .serializers import UserRegisterSerializer
    serializer = UserRegisterSerializer(data=data)
    serializer.is_valid(raise_exception=True)
    user = serializer.save()
    tokens = get_tokens_for_user(user, role='user')
    logger.info(f'New user registered: {user.email}')
    return {'user': user, 'tokens': tokens}


def login_user(email: str, password: str) -> dict:
    """Authenticate customer, return JWT tokens."""
    from .serializers import UserLoginSerializer
    serializer = UserLoginSerializer(data={'email': email, 'password': password})
    serializer.is_valid(raise_exception=True)
    user = serializer.validated_data['user']
    tokens = get_tokens_for_user(user, role='user')
    return {'user': user, 'tokens': tokens}


def login_writer(email: str, password: str) -> dict:
    """Authenticate writer, return JWT tokens."""
    from .serializers import WriterLoginSerializer
    serializer = WriterLoginSerializer(data={'email': email, 'password': password})
    serializer.is_valid(raise_exception=True)
    writer = serializer.validated_data['writer']
    tokens = get_tokens_for_user(writer, role='writer')
    return {'writer': writer, 'tokens': tokens}


def login_admin(email: str, password: str) -> dict:
    """Authenticate admin, return JWT tokens."""
    from .serializers import AdminLoginSerializer
    serializer = AdminLoginSerializer(data={'email': email, 'password': password})
    serializer.is_valid(raise_exception=True)
    admin = serializer.validated_data['admin']
    tokens = get_tokens_for_user(admin, role='admin')
    return {'admin': admin, 'tokens': tokens}


def get_writer_by_id(writer_id: str) -> Writer:
    """Fetch writer or raise 404-style error."""
    from rest_framework.exceptions import NotFound
    try:
        return Writer.objects.get(id=writer_id)
    except Writer.DoesNotExist:
        raise NotFound('Writer not found.')


def check_writer_has_active_jobs(writer_id: str) -> bool:
    """Return True if writer has active (accepted) assignments."""
    from apps.writers.models import WriterAssignment
    return WriterAssignment.objects.filter(
        writer_id=writer_id, status='accepted'
    ).exists()


def delete_writer(writer_id: str, admin) -> None:
    """
    Delete writer. Blocks deletion if writer has active jobs.
    Sets to inactive instead.
    """
    from rest_framework.exceptions import ValidationError
    writer = get_writer_by_id(writer_id)
    if check_writer_has_active_jobs(writer_id):
        raise ValidationError(
            'Cannot delete writer with active jobs. Set them to inactive first.'
        )
    logger.warning(f'Admin {admin.email} deleted writer {writer.email}')
    writer.delete()


def request_otp(email: str, role: str, purpose: str) -> None:
    """Generate and send OTP to user based on role."""
    from .models import Admin, Writer, OTPVerification
    from utils.email import send_otp_email
    from rest_framework.exceptions import ValidationError

    if purpose not in ('reset_password', 'update_password', 'create_writer'):
        raise ValidationError('Invalid OTP purpose.')

    if role == 'admin':
        model = Admin
    elif role == 'writer':
        model = Writer
    elif role == 'user':
        model = User
    else:
        raise ValueError('Invalid role for OTP request.')

    if purpose != 'create_writer' and not model.objects.filter(email=email).exists():
        # Return silently to prevent account enumeration
        logger.info(f'OTP requested for non-existent {role} email {email}')
        return

    otp_obj = OTPVerification.generate_code(email, purpose)
    send_otp_email(email, otp_obj.code, purpose, role)
    logger.info(f'OTP sent to {role} {email} for {purpose}')


def verify_otp(email: str, code: str, purpose: str) -> bool:
    """Verify OTP and return True if valid."""
    from .models import OTPVerification
    from rest_framework.exceptions import ValidationError

    otp_obj = (
        OTPVerification.objects.filter(email=email, code=code, purpose=purpose)
        .order_by('-created_at')
        .first()
    )
    if not otp_obj:
        raise ValidationError('Invalid verification code.')

    if otp_obj.is_expired():
        raise ValidationError('Verification code has expired.')

    if otp_obj.is_verified:
        raise ValidationError('This code has already been used.')

    return True


def _validate_strong_password(new_password: str, user_obj) -> None:
    from django.contrib.auth.password_validation import validate_password
    from django.core.exceptions import ValidationError as DjangoValidationError
    from rest_framework.exceptions import ValidationError as DRFValidationError

    try:
        validate_password(new_password, user=user_obj)
    except DjangoValidationError as exc:
        raise DRFValidationError(' '.join(exc.messages))


def reset_password_with_otp(email: str, role: str, code: str, new_password: str) -> None:
    """Reset user password after OTP verification."""
    from django.db import transaction as db_transaction
    from rest_framework.exceptions import ValidationError
    from .models import Admin, Writer, OTPVerification

    with db_transaction.atomic():
        otp_obj = (
            OTPVerification.objects.select_for_update()
            .filter(email=email, code=code, purpose='reset_password')
            .order_by('-created_at')
            .first()
        )
        if not otp_obj:
            raise ValidationError('Invalid verification code.')
        if otp_obj.is_expired():
            raise ValidationError('Verification code has expired.')
        if otp_obj.is_verified:
            raise ValidationError('This code has already been used.')

        model = Admin if role == 'admin' else Writer if role == 'writer' else User
        try:
            user_obj = model.objects.get(email=email)
        except model.DoesNotExist:
            raise ValidationError('Invalid verification code.')

        if user_obj.check_password(new_password):
            raise ValidationError('New password cannot be the same as the current password.')

        _validate_strong_password(new_password, user_obj)

        user_obj.set_password(new_password)
        user_obj.save()

        otp_obj.is_verified = True
        otp_obj.save(update_fields=['is_verified'])
    logger.info(f'{role.capitalize()} {email} reset password successfully')


def update_password_with_otp(user_id: str, role: str, code: str, new_password: str) -> None:
    """Update user password from profile after OTP verification."""
    from django.db import transaction as db_transaction
    from rest_framework.exceptions import ValidationError
    from .models import Admin, Writer, OTPVerification

    model = Admin if role == 'admin' else Writer if role == 'writer' else User
    user_obj = model.objects.get(id=user_id)

    with db_transaction.atomic():
        otp_obj = (
            OTPVerification.objects.select_for_update()
            .filter(email=user_obj.email, code=code, purpose='update_password')
            .order_by('-created_at')
            .first()
        )
        if not otp_obj:
            raise ValidationError('Invalid verification code.')
        if otp_obj.is_expired():
            raise ValidationError('Verification code has expired.')
        if otp_obj.is_verified:
            raise ValidationError('This code has already been used.')

        if user_obj.check_password(new_password):
            raise ValidationError('New password cannot be the same as the current password.')

        _validate_strong_password(new_password, user_obj)

        user_obj.set_password(new_password)
        user_obj.save()

        otp_obj.is_verified = True
        otp_obj.save(update_fields=['is_verified'])
    logger.info(f'{role.capitalize()} {user_obj.email} updated password successfully via profile')
