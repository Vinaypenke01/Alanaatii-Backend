"""
Writers services.
"""
import logging
from django.utils import timezone
from rest_framework.exceptions import ValidationError, NotFound

logger = logging.getLogger('apps')


def _notify_active_admins(ntype: str, title: str, message: str, order_id=None):
    from apps.accounts.models import Admin
    from apps.notifications.services import create_notification

    for admin in Admin.objects.filter(is_active=True):
        create_notification(
            target_id=str(admin.id),
            role='admin',
            ntype=ntype,
            title=title,
            message=message,
            order_id=order_id,
        )


def get_writer_stats(writer_id: str) -> dict:
    from .models import WriterAssignment, Payout
    active = WriterAssignment.objects.filter(writer_id=writer_id, status='accepted').count()
    completed = WriterAssignment.objects.filter(writer_id=writer_id, status='completed').count()
    pending_payout = Payout.objects.filter(writer_id=writer_id, status='pending').count()
    return {'active_jobs': active, 'completed_jobs': completed, 'pending_payouts': pending_payout}


def accept_assignment(assignment_id: int, writer) -> 'WriterAssignment':
    from django.db import transaction as db_transaction
    from .models import WriterAssignment
    from apps.orders.models import OrderStatus, OrderStatusHistory
    from apps.admin_ops.models import SiteSettings
    from datetime import timedelta

    with db_transaction.atomic():
        try:
            assignment = WriterAssignment.objects.select_for_update().select_related('order').get(
                id=assignment_id, writer=writer
            )
        except WriterAssignment.DoesNotExist:
            raise NotFound('Assignment not found.')
        if assignment.status != 'pending':
            raise ValidationError('This assignment is no longer pending.')
        if assignment.order.status != OrderStatus.ASSIGNED_TO_WRITER:
            raise ValidationError('Order is no longer awaiting writer acceptance.')

        # Calculate submission deadline
        settings = SiteSettings.get()
        deadline_days = settings.script_submission_deadline_days

        assignment.status = 'accepted'
        assignment.responded_at = timezone.now()
        assignment.submission_due_at = assignment.responded_at + timedelta(days=deadline_days)
        assignment.save(update_fields=['status', 'responded_at', 'submission_due_at'])

        order = assignment.order
        old_status = order.status
        order.status = OrderStatus.ACCEPTED_BY_WRITER
        order.save(update_fields=['status'])
        OrderStatusHistory.objects.create(
            order=order, old_status=old_status, new_status=OrderStatus.ACCEPTED_BY_WRITER,
            changed_by_id=str(writer.id), changed_by_role='writer', note='Writer accepted assignment'
        )
    return assignment


def decline_assignment(assignment_id: int, writer, reason: str) -> 'WriterAssignment':
    from django.db import transaction as db_transaction
    from .models import WriterAssignment
    from apps.orders.models import OrderStatus, OrderStatusHistory
    from apps.admin_ops.models import SiteSettings
    from utils.email import send_admin_assignment_rejected_email

    with db_transaction.atomic():
        try:
            assignment = WriterAssignment.objects.select_for_update().select_related('order').get(
                id=assignment_id, writer=writer
            )
        except WriterAssignment.DoesNotExist:
            raise NotFound('Assignment not found.')
        if assignment.status != 'pending':
            raise ValidationError('This assignment is no longer pending.')

        assignment.status = 'declined'
        assignment.decline_reason = reason
        assignment.responded_at = timezone.now()
        assignment.save(update_fields=['status', 'decline_reason', 'responded_at'])

        order = assignment.order
        old_status = order.status
        order.status = OrderStatus.ASSIGNMENT_REJECTED
        order.save(update_fields=['status'])
        OrderStatusHistory.objects.create(
            order=order, old_status=old_status, new_status=OrderStatus.ASSIGNMENT_REJECTED,
            changed_by_id=str(writer.id), changed_by_role='writer', note=f'Declined: {reason}'
        )

    try:
        settings = SiteSettings.get()
        admin_email = getattr(settings, 'admin_notification_email', settings.support_email)
        send_admin_assignment_rejected_email(admin_email, writer, order, reason)
    except Exception as e:
        logger.error(f'Decline email failed: {e}')

    _notify_active_admins(
        ntype='assignment',
        title='Assignment Declined',
        message=f'Writer {writer.full_name} declined order {order.id}. Reason: {reason}',
        order_id=order.id,
    )
    return assignment


def create_payout(writer_id, amount, period_start, period_end, admin) -> 'Payout':
    from .models import Payout
    from apps.accounts.models import Writer
    from utils.email import send_writer_payout_email
    from apps.notifications.services import create_notification

    try:
        writer = Writer.objects.get(id=writer_id)
    except Writer.DoesNotExist:
        raise NotFound('Writer not found.')

    payout = Payout.objects.create(
        writer=writer, amount=amount, period_start=period_start,
        period_end=period_end, created_by=admin,
    )
    try:
        send_writer_payout_email(writer, payout)
    except Exception as e:
        logger.error(f'Payout email failed: {e}')

    create_notification(
        target_id=str(writer.id), role='writer', ntype='payout',
        title='Payout Issued',
        message=f'Your payout of ₹{amount} has been processed.',
    )
    return payout


def process_assignment_deadlines():
    """
    Check for SLA misses and approaching deadlines.
    Run this periodically (e.g. once every hour).
    """
    from .models import WriterAssignment
    from apps.admin_ops.models import SiteSettings
    from apps.notifications.services import create_notification
    from apps.orders.models import OrderStatus
    from utils.email import send_admin_sla_alert_email, send_writer_deadline_alert_email
    from datetime import timedelta

    settings = SiteSettings.get()
    now = timezone.now()

    # 1. Check Acceptance SLA (24h by default)
    sla_cutoff = now - timedelta(hours=settings.writer_acceptance_sla_hours)
    overdue_acceptances = WriterAssignment.objects.filter(
        status='pending',
        assigned_at__lte=sla_cutoff,
        sla_notified=False
    ).select_related('writer', 'order')

    for assignment in overdue_acceptances:
        try:
            admin_email = getattr(settings, 'admin_notification_email', settings.support_email)
            send_admin_sla_alert_email(admin_email, assignment.writer, assignment.order)
            _notify_active_admins(
                ntype='sla_alert',
                title='SLA Missed: Assignment Not Accepted',
                message=f'Writer {assignment.writer.full_name} has not responded to Order {assignment.order_id} within {settings.writer_acceptance_sla_hours}h.',
                order_id=assignment.order_id
            )
            assignment.sla_notified = True
            assignment.save(update_fields=['sla_notified'])
        except Exception as e:
            logger.error(f'SLA notification failed for {assignment.id}: {e}')

    # 2. Check Submission Deadline Alerts (Approaching within 24h)
    deadline_alert_cutoff = now + timedelta(hours=24)
    approaching_deadlines = WriterAssignment.objects.filter(
        status='accepted',
        submission_due_at__lte=deadline_alert_cutoff,
        submission_due_at__gt=now,  # Not yet missed
        deadline_notified=False
    ).select_related('writer', 'order')

    skip_statuses = {
        OrderStatus.SCRIPT_SUBMITTED,
        OrderStatus.CUSTOMER_REVIEW,
        OrderStatus.APPROVED,
        OrderStatus.UNDER_WRITING,
        OrderStatus.OUT_FOR_DELIVERY,
        OrderStatus.DELIVERED,
        OrderStatus.CANCELLED,
        OrderStatus.REFUNDED,
    }

    for assignment in approaching_deadlines:
        if assignment.order.status in skip_statuses:
            continue
            
        try:
            send_writer_deadline_alert_email(assignment.writer, assignment)
            create_notification(
                target_id=str(assignment.writer.id), role='writer', ntype='deadline_alert',
                title='Deadline Approaching',
                message=f'Your script for Order {assignment.order_id} is due in less than 24 hours.',
                order_id=assignment.order_id
            )
            assignment.deadline_notified = True
            assignment.save(update_fields=['deadline_notified'])
        except Exception as e:
            logger.error(f'Deadline alert failed for {assignment.id}: {e}')
