"""
Orders services — core business logic for the order lifecycle.
"""
import logging
from decimal import Decimal
from django.conf import settings
from django.utils import timezone
from django.db import transaction as db_transaction
from rest_framework.exceptions import ValidationError, NotFound, PermissionDenied

from .models import Order, Transaction, ScriptVersion, OrderStatusHistory, Refund, OrderStatus
from apps.notifications.services import create_notification, log_audit, generate_secure_link, mark_secure_links_used
from utils.email import (
    send_order_placed_email, send_payment_verified_email, send_payment_rejected_email,
    send_details_reminder_email, send_script_ready_email, send_revision_submitted_email,
    send_out_for_delivery_email, send_delivered_email,
    send_writer_assignment_email, send_writer_revision_email,
    send_admin_new_order_email, send_admin_assignment_rejected_email, send_admin_script_approved_email,
    send_admin_script_auto_delivered_email,
)

logger = logging.getLogger('apps')


def _record_status_change(order, old_status, new_status, changed_by_id=None, role='system', note=None):
    OrderStatusHistory.objects.create(
        order=order,
        old_status=old_status,
        new_status=new_status,
        changed_by_id=str(changed_by_id) if changed_by_id else None,
        changed_by_role=role,
        note=note,
    )


def get_order_or_404(order_id: str) -> Order:
    try:
        return Order.objects.get(id=order_id)
    except Order.DoesNotExist:
        raise NotFound(f'Order {order_id} not found.')


def calculate_order_total(data: dict) -> dict:
    """
    Pricing engine — computes full order breakdown.
    Returns a dict with all price components and total.
    """
    from apps.admin_ops.services import get_pincode_fee, get_early_fee, validate_coupon
    from apps.catalog.models import CatalogItem

    product_type = data.get('product_type')
    breakdown = {
        'base_price': Decimal('0'),
        'style_price': Decimal('0'),
        'box_price': Decimal('0'),
        'gift_price': Decimal('0'),
        'express_price': Decimal('0'),
        'pincode_fee': Decimal('0'),
        'early_fee': Decimal('0'),
        'discount_amt': Decimal('0'),
    }

    def get_price(item_id):
        if not item_id:
            return Decimal('0')
        try:
            return CatalogItem.objects.get(id=item_id, is_active=True).price
        except CatalogItem.DoesNotExist:
            return Decimal('0')

    if product_type == 'script':
        breakdown['base_price'] = get_price(data.get('script_package'))
        if data.get('express_script'):
            from apps.admin_ops.models import SiteSettings
            breakdown['express_price'] = Decimal('100')  # default express fee

    elif product_type == 'individual':
        item_id = data.get('individual_item')
        unit_price = Decimal('0')
        if item_id:
            try:
                item_obj = CatalogItem.objects.get(id=item_id, is_active=True)
                unit_price = item_obj.effective_individual_price
            except CatalogItem.DoesNotExist:
                unit_price = Decimal('0')
        qty = max(1, int(data.get('paper_quantity') or 1))
        breakdown['base_price'] = unit_price * qty
        breakdown['pincode_fee'] = get_pincode_fee(data.get('pincode', ''))

    elif product_type == 'letterPaper':
        paper_price = get_price(data.get('paper'))
        qty = max(1, int(data.get('paper_quantity') or 1))
        breakdown['base_price'] = paper_price * qty
        breakdown['pincode_fee'] = get_pincode_fee(data.get('pincode', ''))

    else:
        letter_price = get_price(data.get('letter_theme'))
        raw_len = data.get('custom_letter_length')
        qty = max(1, int(raw_len)) if raw_len not in (None, '') else 1
        breakdown['base_price'] = letter_price * qty
        
        breakdown['style_price'] = get_price(data.get('text_style'))
        breakdown['box_price'] = get_price(data.get('box'))
        gift_id = data.get('gift')
        if gift_id:
            try:
                gift = CatalogItem.objects.get(id=gift_id, is_active=True)
                # 'custom' gifts are free (handled via WhatsApp separately)
                if gift.title.lower() != 'custom':
                    breakdown['gift_price'] = gift.price
            except CatalogItem.DoesNotExist:
                pass
        breakdown['early_fee'] = get_early_fee(data.get('delivery_date'))
        breakdown['pincode_fee'] = get_pincode_fee(data.get('pincode', ''))

    # Coupon discount
    coupon_code = data.get('coupon_code')
    subtotal = sum(breakdown.values())
    if coupon_code:
        try:
            discount = validate_coupon(coupon_code, subtotal)
            breakdown['discount_amt'] = discount
        except Exception:
            pass

    total = max(Decimal('0'), subtotal - breakdown['discount_amt'])
    breakdown['total_amount'] = total
    return breakdown


@db_transaction.atomic
def create_order(data: dict, user=None) -> Order:
    """Create a new order with pricing calculation."""
    from apps.admin_ops.models import Coupon, SiteSettings
    from apps.accounts.models import User as CustomerUser

    # Only associate order with User model if request.user is actually a Customer User
    order_user = user if isinstance(user, CustomerUser) else None

    breakdown = calculate_order_total(data)

    # Resolve & lock coupon FK (re-validate under lock to prevent max_uses race)
    coupon_obj = None
    coupon_code = data.get('coupon_code')
    if coupon_code and breakdown.get('discount_amt', Decimal('0')) > 0:
        from django.db.models import F
        try:
            coupon_obj = Coupon.objects.select_for_update().get(code__iexact=coupon_code, is_active=True)
            now = timezone.now()
            if (
                (coupon_obj.max_uses is not None and coupon_obj.current_uses >= coupon_obj.max_uses)
                or (coupon_obj.valid_from and now < coupon_obj.valid_from)
                or (coupon_obj.valid_until and now > coupon_obj.valid_until)
            ):
                raise ValidationError('This coupon is no longer valid or has reached its usage limit.')
            Coupon.objects.filter(pk=coupon_obj.pk).update(current_uses=F('current_uses') + 1)
        except Coupon.DoesNotExist:
            coupon_obj = None

    order = Order(
        product_type=data['product_type'],
        customer_name=data['customer_name'],
        customer_country_code=data.get('customer_country_code', '+91'),
        customer_phone=data['customer_phone'],
        customer_email=data['customer_email'],
        recipient_name=data.get('recipient_name'),
        recipient_country_code=data.get('recipient_country_code', '+91'),
        recipient_phone=data.get('recipient_phone'),
        primary_contact=data.get('primary_contact'),
        relation=data.get('relation'),
        message_content=data.get('message_content'),
        special_notes=data.get('special_notes'),
        express_script=data.get('express_script', False),
        address=data.get('address'),
        city=data.get('city'),
        pincode=data.get('pincode'),
        delivery_date=data.get('delivery_date'),
        paper_quantity=data.get('paper_quantity', 1),
        custom_letter_length=data.get('custom_letter_length'),
        coupon=coupon_obj,
        user=order_user,
        **{k: v for k, v in breakdown.items()},
    )

    # Set FK catalog items
    for field in ['letter_theme', 'text_style', 'paper', 'box', 'gift', 'script_package', 'individual_item']:
        val = data.get(field)
        if val:
            setattr(order, f'{field}_id', val)

    order.save()

    # Update User profile with "permanent" details if empty
    if order_user:
        updated_fields = []
        if not order_user.phone_wa and order.customer_phone:
            order_user.phone_wa = order.customer_phone
            updated_fields.append('phone_wa')
        
        if not order_user.address_def and order.address:
            order_user.address_def = order.address
            order_user.city_def = order.city
            order_user.pincode_def = order.pincode
            updated_fields.extend(['address_def', 'city_def', 'pincode_def'])
        elif order_user.address_def and order.address and order_user.address_def.strip() != order.address.strip():
            # Save as secondary address if different from default
            from apps.accounts.models import UserAddress
            # Check if this address already exists to avoid duplicates
            if not UserAddress.objects.filter(user=order_user, address__iexact=order.address.strip()).exists():
                UserAddress.objects.create(
                    user=order_user,
                    receiver_name=order.recipient_name or order.customer_name,
                    phone=order.recipient_phone or order.customer_phone,
                    address=order.address,
                    city=order.city,
                    pincode=order.pincode,
                    label='Secondary'
                )

        if updated_fields:
            order_user.save(update_fields=updated_fields)

    # Create transaction record (payment pending)
    screenshot_url = data.get('payment_screenshot', '')
    Transaction.objects.create(
        order=order,
        amount=breakdown['total_amount'],
        screenshot_url=screenshot_url,
        status='pending',
    )

    # Notify customer and admin
    try:
        send_order_placed_email(order)
        from apps.admin_ops.models import SiteSettings
        site_settings = SiteSettings.get()
        admin_email = getattr(site_settings, 'admin_notification_email', getattr(settings, 'ADMIN_NOTIFICATION_EMAIL', 'support@alanaatii.com'))
        send_admin_new_order_email(admin_email, order)
    except Exception as e:
        logger.error(f'Email failed for new order {order.id}: {e}')

    create_notification(
        target_id=str(order_user.id) if order_user else order.customer_email,
        role='user',
        ntype='payment',
        title='Order Received',
        message=f'Your order {order.id} has been placed. Payment is pending verification.',
        order_id=order.id,
    )

    # Notify all active admins
    from apps.accounts.models import Admin
    admins = Admin.objects.filter(is_active=True)
    for admin_obj in admins:
        create_notification(
            target_id=str(admin_obj.id),
            role='admin',
            ntype='payment',
            title='New Order Received',
            message=f'A new order {order.id} has been placed by {order.customer_name}.',
            order_id=order.id,
        )

    logger.info(f'Order created: {order.id} for {order.customer_email}')
    return order


@db_transaction.atomic
def verify_payment(transaction_id: str, bank_txn_id: str, admin) -> Order:
    """Admin verifies payment — advances order to awaiting_details or order_placed."""
    from apps.admin_ops.models import SiteSettings

    try:
        txn = Transaction.objects.select_for_update().select_related('order').get(id=transaction_id)
    except Transaction.DoesNotExist:
        raise NotFound('Transaction not found.')

    if txn.status == 'verified':
        raise ValidationError('Payment already verified.')

    if bank_txn_id and Transaction.objects.filter(
        bank_transaction_id__iexact=bank_txn_id, status='verified'
    ).exclude(id=txn.id).exists():
        raise ValidationError('This Bank Reference Number (UTR) has already been used to verify another order.')

    order = txn.order
    old_status = order.status

    txn.status = 'verified'
    txn.bank_transaction_id = bank_txn_id
    txn.verified_by = admin
    txn.save(update_fields=['status', 'bank_transaction_id', 'verified_by', 'updated_at'])

    # Determine next status
    # letterPaper & individual standalone products never need a questionnaire -> ORDER_PLACED
    # others: if answers missing -> AWAITING_DETAILS, else -> ORDER_PLACED
    if order.product_type in ('letterPaper', 'individual'):
        new_status = OrderStatus.ORDER_PLACED
    elif not order.user_answers:
        new_status = OrderStatus.AWAITING_DETAILS
    else:
        new_status = OrderStatus.ORDER_PLACED

    order.status = new_status
    order.save(update_fields=['status'])
    _record_status_change(order, old_status, new_status, changed_by_id=admin.id, role='admin', note='Payment verified')

    log_audit(str(admin.id), 'admin', 'PAYMENT_VERIFIED', 'ORDER', order.id,
              {'old_status': old_status, 'new_status': new_status})

    try:
        send_payment_verified_email(order)
        if new_status == OrderStatus.AWAITING_DETAILS:
            link = generate_secure_link(order.id, 'form_fill', order.customer_email)
            send_details_reminder_email(order, link)
    except Exception as e:
        logger.error(f'Email failed for payment verification {order.id}: {e}')

    create_notification(
        target_id=str(order.user.id) if order.user else order.customer_email,
        role='user',
        ntype='payment',
        title='Payment Verified!',
        message=f'Your payment for order {order.id} has been verified.',
        order_id=order.id,
    )

    # Auto-assignment for writers is handled in submit_questionnaire for script-based products.
    # letterPaper orders do not require a writer.
    
    return order


@db_transaction.atomic
def reject_payment(transaction_id: str, reason: str, admin) -> Order:
    """Admin rejects payment screenshot."""
    try:
        txn = Transaction.objects.select_for_update().select_related('order').get(id=transaction_id)
    except Transaction.DoesNotExist:
        raise NotFound('Transaction not found.')

    if txn.status == 'verified':
        raise ValidationError('Cannot reject an already verified payment.')

    order = txn.order
    old_status = order.status

    txn.status = 'rejected'
    txn.notes = reason
    txn.verified_by = admin
    txn.save(update_fields=['status', 'notes', 'verified_by', 'updated_at'])

    order.status = OrderStatus.PAYMENT_REJECTED
    order.save(update_fields=['status'])
    _record_status_change(order, old_status, OrderStatus.PAYMENT_REJECTED, admin.id, 'admin', reason)

    log_audit(str(admin.id), 'admin', 'PAYMENT_REJECTED', 'ORDER', order.id, {'reason': reason})

    try:
        send_payment_rejected_email(order, reason)
    except Exception as e:
        logger.error(f'Email failed for payment rejection {order.id}: {e}')

    create_notification(
        target_id=str(order.user.id) if order.user else order.customer_email,
        role='user',
        ntype='payment',
        title='Payment Not Verified',
        message=f'Your payment for order {order.id} could not be verified. Reason: {reason}',
        order_id=order.id,
    )
    return order


@db_transaction.atomic
def submit_questionnaire(order_id: str, answers: list, user) -> Order:
    """Customer submits relationship questionnaire — unlocks writer assignment."""
    from apps.admin_ops.models import SiteSettings

    order = get_order_or_404(order_id)

    if order.status != OrderStatus.AWAITING_DETAILS:
        raise ValidationError('Order is not waiting for details.')

    if not order.user or order.user != user:
        raise PermissionDenied('This order does not belong to you.')

    old_status = order.status
    order.user_answers = answers
    order.status = OrderStatus.ORDER_PLACED
    order.save(update_fields=['user_answers', 'status'])
    mark_secure_links_used(order.id, 'form_fill')

    _record_status_change(order, old_status, OrderStatus.ORDER_PLACED, user.id, 'user', 'Questionnaire submitted')

    settings = SiteSettings.get()
    if settings.auto_assign_writers:
        try:
            auto_assign_writer(order_id, None)
        except Exception as e:
            logger.warning(f'Auto-assign failed after questionnaire for {order_id}: {e}')

    return order


@db_transaction.atomic
def auto_assign_writer(order_id: str, admin=None) -> 'WriterAssignment':
    """
    Least-Loaded algorithm: find the active writer with fewest accepted assignments.
    """
    from apps.accounts.models import Writer
    from apps.writers.models import WriterAssignment
    from django.db.models import Count, Q

    order = get_order_or_404(order_id)

    # Find active writer with least current accepted jobs
    writer = (
        Writer.objects
        .filter(status='active', is_active=True)
        .annotate(active_jobs=Count('assignments', filter=Q(assignments__status='accepted')))
        .order_by('active_jobs')
        .first()
    )

    if not writer:
        logger.error(f'No active writers available for order {order_id}')
        raise ValidationError('No active writers available for assignment.')

    assignment = WriterAssignment.objects.create(
        order=order,
        writer=writer,
        status='pending',
        created_by=admin,
    )

    old_status = order.status
    order.status = OrderStatus.ASSIGNED_TO_WRITER
    order.writer = writer
    order.assigned_at = timezone.now()
    order.save(update_fields=['status', 'writer', 'assigned_at'])
    _record_status_change(order, old_status, OrderStatus.ASSIGNED_TO_WRITER,
                          str(admin.id) if admin else None, 'system' if not admin else 'admin',
                          f'Auto-assigned to writer {writer.full_name}')

    try:
        send_writer_assignment_email(writer, order)
    except Exception as e:
        logger.error(f'Email failed for writer assignment {order_id}: {e}')

    create_notification(
        target_id=str(writer.id),
        role='writer',
        ntype='assignment',
        title='New Assignment',
        message=f'You have been assigned order {order.id}. Please accept or decline.',
        order_id=order.id,
    )

    logger.info(f'Order {order_id} assigned to writer {writer.email}')
    return assignment


@db_transaction.atomic
def assign_order_to_writer(order_id: str, writer_id: str, admin) -> 'WriterAssignment':
    """Admin manually assigns order to a specific writer."""
    from apps.accounts.models import Writer
    from apps.writers.models import WriterAssignment
    
    order = get_order_or_404(order_id)
    try:
        writer = Writer.objects.get(id=writer_id, status='active', is_active=True)
    except Writer.DoesNotExist:
        raise ValidationError('Writer not found or not active.')

    # Close any existing pending/accepted assignments for this order
    WriterAssignment.objects.filter(order=order, status__in=['pending', 'accepted']).update(status='cancelled')

    assignment = WriterAssignment.objects.create(
        order=order, writer=writer, status='pending', created_by=admin,
    )

    old_status = order.status
    order.status = OrderStatus.ASSIGNED_TO_WRITER
    order.writer = writer
    order.assigned_at = timezone.now()
    order.save(update_fields=['status', 'writer', 'assigned_at'])
    _record_status_change(order, old_status, OrderStatus.ASSIGNED_TO_WRITER, admin.id, 'admin', f'Manually assigned to {writer.full_name}')

    try:
        send_writer_assignment_email(writer, order)
    except Exception as e:
        logger.error(f'Assignment email failed for {order_id}: {e}')

    return assignment


@db_transaction.atomic
def reassign_order(order_id: str, exclude_writer_id: str, admin) -> 'WriterAssignment':
    """Admin manually re-assigns order, excluding the writer who declined."""
    from apps.accounts.models import Writer
    from apps.writers.models import WriterAssignment
    from django.db.models import Count, Q

    order = get_order_or_404(order_id)

    writer = (
        Writer.objects
        .filter(status='active', is_active=True)
        .exclude(id=exclude_writer_id)
        .annotate(active_jobs=Count('assignments', filter=Q(assignments__status='accepted')))
        .order_by('active_jobs')
        .first()
    )

    if not writer:
        raise ValidationError('No other active writers available.')

    assignment = WriterAssignment.objects.create(
        order=order, writer=writer, status='pending', created_by=admin,
    )

    old_status = order.status
    order.status = OrderStatus.ASSIGNED_TO_WRITER
    order.writer = writer
    order.assigned_at = timezone.now()
    order.save(update_fields=['status', 'writer', 'assigned_at'])
    _record_status_change(order, old_status, OrderStatus.ASSIGNED_TO_WRITER, admin.id, 'admin', 'Reassigned')

    try:
        send_writer_assignment_email(writer, order)
    except Exception as e:
        logger.error(f'Reassign email failed for {order_id}: {e}')

    return assignment


@db_transaction.atomic
def submit_script(order_id: str, content: str, writer_note: str, writer) -> ScriptVersion:
    """Writer submits a script draft — creates ScriptVersion, advances to customer_review."""
    try:
        order = Order.objects.select_for_update().get(id=order_id)
    except Order.DoesNotExist:
        raise NotFound(f'Order {order_id} not found.')

    if str(order.writer_id) != str(writer.id):
        raise PermissionDenied('You are not assigned to this order.')

    if order.status not in [OrderStatus.ACCEPTED_BY_WRITER, OrderStatus.REVISION_REQUESTED]:
        raise ValidationError('Scripts can only be submitted for accepted or revision-requested orders.')

    # Auto-increment version
    last_version = order.script_versions.order_by('-version_num').first()
    version_num = (last_version.version_num + 1) if last_version else 1

    script_version = ScriptVersion.objects.create(
        order=order, writer=writer,
        version_num=version_num, content=content, writer_note=writer_note,
    )

    # Check for delayed submission on revisions
    if order.status == OrderStatus.REVISION_REQUESTED:
        from apps.writers.models import WriterAssignment
        from django.conf import settings
        from utils.email import send_admin_delayed_submission_email
        
        try:
            assignment = WriterAssignment.objects.get(order=order, writer=writer, status='accepted')
            if assignment.submission_due_at and timezone.now() > assignment.submission_due_at:
                # It's a delayed submission!
                writer.delayed_submissions_count += 1
                writer.save(update_fields=['delayed_submissions_count'])
                
                try:
                    from apps.admin_ops.models import SiteSettings
                    site_settings = SiteSettings.get()
                    admin_email = getattr(site_settings, 'admin_notification_email', getattr(settings, 'ADMIN_NOTIFICATION_EMAIL', 'support@alanaatii.com'))
                    send_admin_delayed_submission_email(admin_email, order, writer)
                except Exception as e:
                    logger.error(f'Delayed submission email failed for {order_id}: {e}')
        except Exception as e:
            logger.error(f'Failed to process delay for {order_id}: {e}')

    old_status = order.status
    order.status = OrderStatus.CUSTOMER_REVIEW
    order.submitted_at = order.submitted_at or timezone.now()
    order.script_content = content  # Sync with order for immediate visibility
    order.save(update_fields=['status', 'submitted_at', 'script_content'])
    _record_status_change(order, old_status, OrderStatus.CUSTOMER_REVIEW, writer.id, 'writer', f'Script v{version_num} submitted')

    # Delete draft after submission
    from apps.writers.models import WriterDraft
    WriterDraft.objects.filter(order=order, writer=writer).delete()

    try:
        link = generate_secure_link(order.id, 'script_review', order.customer_email)
        send_script_ready_email(order, link)
    except Exception as e:
        logger.error(f'Script ready email failed for {order_id}: {e}')

    create_notification(
        target_id=str(order.user.id) if order.user else order.customer_email,
        role='user',
        ntype='script',
        title='Your Script is Ready!',
        message=f'The writer has completed your script for order {order.id}. Please review it.',
        order_id=order.id,
    )
    return script_version


@db_transaction.atomic
def approve_script(order_id: str, user) -> Order:
    """Customer approves the script — advances to approved."""
    from apps.admin_ops.models import SiteSettings

    order = get_order_or_404(order_id)

    if order.status not in [OrderStatus.CUSTOMER_REVIEW, OrderStatus.REVISION_REQUESTED]:
        raise ValidationError('Order is not in review state.')

    if not order.user or order.user != user:
        raise PermissionDenied('This order does not belong to you.')

    # Copy latest script content to order
    latest = order.script_versions.order_by('-version_num').first()
    if latest:
        order.script_content = latest.content

    old_status = order.status
    
    if order.product_type == 'script':
        order.status = OrderStatus.DELIVERED
        order.approved_at = timezone.now()
        order.save(update_fields=['status', 'approved_at', 'script_content'])
        _record_status_change(order, old_status, OrderStatus.DELIVERED, user.id, 'user', 'Customer approved script (Auto-delivered)')
        mark_secure_links_used(order.id, 'script_review')
        
        try:
            send_delivered_email(order, include_script=True)
            
            # Notify Admin
            from apps.admin_ops.models import SiteSettings
            site_settings = SiteSettings.get()
            admin_email = getattr(site_settings, 'admin_notification_email', getattr(settings, 'ADMIN_NOTIFICATION_EMAIL', 'support@alanaatii.com'))
            send_admin_script_auto_delivered_email(admin_email, order)
            
        except Exception as e:
            logger.error(f'Script delivery emails failed for {order_id}: {e}')
            
        create_notification(
            target_id=str(order.user.id) if order.user else order.customer_email,
            role='user',
            ntype='script',
            title='Order Delivered!',
            message=f'Your script for order {order.id} has been delivered to your email.',
            order_id=order.id,
        )

        # Notify admins that a script was auto-delivered
        from apps.accounts.models import Admin
        admins = Admin.objects.filter(is_active=True)
        for admin in admins:
            create_notification(
                target_id=str(admin.id),
                role='admin',
                ntype='script',
                title='Script Auto-Delivered',
                message=f'Script for order {order.id} was approved and auto-delivered.',
                order_id=order.id,
            )
    else:
        order.status = OrderStatus.APPROVED
        order.approved_at = timezone.now()
        order.save(update_fields=['status', 'approved_at', 'script_content'])
        _record_status_change(order, old_status, OrderStatus.APPROVED, user.id, 'user', 'Customer approved script')
        mark_secure_links_used(order.id, 'script_review')

        try:
            from apps.admin_ops.models import SiteSettings
            site_settings = SiteSettings.get()
            admin_email = getattr(site_settings, 'admin_notification_email', getattr(settings, 'ADMIN_NOTIFICATION_EMAIL', 'support@alanaatii.com'))
            send_admin_script_approved_email(admin_email, order)
        except Exception as e:
            logger.error(f'Script approved email failed for {order_id}: {e}')
        
        # Notify admins that a script was approved
        from apps.accounts.models import Admin
        admins = Admin.objects.filter(is_active=True)
        for admin in admins:
            create_notification(
                target_id=str(admin.id),
                role='admin',
                ntype='script',
                title='Script Approved',
                message=f'Customer has approved the script for order {order.id}.',
                order_id=order.id,
            )

    # Mark the writer assignment as completed since the work is approved
    if order.writer:
        from apps.writers.models import WriterAssignment, AssignmentStatus
        WriterAssignment.objects.filter(order=order, writer=order.writer, status=AssignmentStatus.ACCEPTED).update(
            status=AssignmentStatus.COMPLETED,
            responded_at=timezone.now()
        )

    return order


@db_transaction.atomic
def request_revision(order_id: str, feedback: str, user) -> Order:
    """Customer requests a revision — notifies writer."""
    order = get_order_or_404(order_id)

    if order.status != OrderStatus.CUSTOMER_REVIEW:
        raise ValidationError('Order is not in customer review state.')

    if not order.user or order.user != user:
        raise PermissionDenied('This order does not belong to you.')

    old_status = order.status
    order.status = OrderStatus.REVISION_REQUESTED
    order.revision_note = feedback
    order.save(update_fields=['status', 'revision_note'])
    _record_status_change(order, old_status, OrderStatus.REVISION_REQUESTED, user.id, 'user', feedback)
    mark_secure_links_used(order.id, 'script_review')

    if order.writer:
        try:
            send_writer_revision_email(order.writer, order)
        except Exception as e:
            logger.error(f'Revision email failed for {order_id}: {e}')

        create_notification(
            target_id=str(order.writer_id),
            role='writer',
            ntype='revision',
            title='Revision Requested',
            message=f'Customer has requested changes for order {order.id}.',
            order_id=order.id,
        )

        # Give writer exactly 24 hours to resubmit
        from apps.writers.models import WriterAssignment
        try:
            assignment = WriterAssignment.objects.get(order=order, writer=order.writer, status='accepted')
            assignment.submission_due_at = timezone.now() + timezone.timedelta(hours=24)
            assignment.deadline_notified = False
            assignment.save(update_fields=['submission_due_at', 'deadline_notified'])
        except Exception as e:
            logger.error(f'Failed to set revision deadline for {order_id}: {e}')

        # REVISION LIMIT LOGIC (3rd request / 3 versions already submitted)
        version_count = order.script_versions.count()
        if version_count >= 3:
            try:
                from utils.email import send_admin_revision_limit_reached_email
                from apps.admin_ops.models import SiteSettings
                site_settings = SiteSettings.get()
                admin_email = getattr(site_settings, 'admin_notification_email', getattr(settings, 'ADMIN_NOTIFICATION_EMAIL', 'support@alanaatii.com'))
                send_admin_revision_limit_reached_email(admin_email, order, order.writer)
                
                # Flag in internal notes
                order.internal_notes = (order.internal_notes or "") + f"\n[SYSTEM] Revision limit reached (v{version_count}). Admin reassignment required."
                order.save(update_fields=['internal_notes'])

                # Notify all active admins
                from apps.accounts.models import Admin
                admins = Admin.objects.filter(is_active=True)
                for admin in admins:
                    create_notification(
                        target_id=str(admin.id),
                        role='admin',
                        ntype='script',
                        title='REVISION LIMIT REACHED',
                        message=f'Order {order.id} has reached the 3-submission limit. Reassignment required.',
                        order_id=order.id,
                    )
            except Exception as e:
                logger.error(f'Failed to process revision limit for {order_id}: {e}')

    return order


@db_transaction.atomic
def admin_update_order_status(order_id: str, new_status: str, admin, note: str = None, extra_data: dict = None) -> Order:
    """Generic admin order status update with validation."""
    if new_status not in OrderStatus.values:
        raise ValidationError(f'Invalid order status: {new_status}')

    try:
        order = Order.objects.select_for_update().get(id=order_id)
    except Order.DoesNotExist:
        raise NotFound(f'Order {order_id} not found.')
    old_status = order.status

    update_fields = ['status']
    order.status = new_status

    if extra_data:
        for field, val in extra_data.items():
            if val is not None:
                setattr(order, field, val)
                if field not in update_fields:
                    update_fields.append(field)

    if note:
        # If internal_notes is passed in extra_data, it's already set.
        pass

    # Auto-set timestamps
    if new_status == OrderStatus.OUT_FOR_DELIVERY:
        order.shipped_at = timezone.now()
        update_fields.append('shipped_at')

    order.save(update_fields=update_fields)
    _record_status_change(order, old_status, new_status, admin.id, 'admin', note)
    log_audit(str(admin.id), 'admin', 'ORDER_STATUS_UPDATED', 'ORDER', order.id,
              {'old': old_status, 'new': new_status})

    # Trigger delivery emails
    try:
        if new_status == OrderStatus.OUT_FOR_DELIVERY:
            send_out_for_delivery_email(order)
        elif new_status == OrderStatus.DELIVERED:
            send_delivered_email(order)
    except Exception as e:
        logger.error(f'Status update email failed for {order_id}: {e}')

    # If delivered, mark assignment as completed if not already
    if new_status == OrderStatus.DELIVERED and order.writer:
        from apps.writers.models import WriterAssignment, AssignmentStatus
        WriterAssignment.objects.filter(order=order, writer=order.writer, status=AssignmentStatus.ACCEPTED).update(
            status=AssignmentStatus.COMPLETED,
            responded_at=timezone.now()
        )

    return order


@db_transaction.atomic
def cancel_order(order_id: str, requester, role: str = 'user') -> Order:
    """Cancel an order. Blocked once writer has accepted."""
    order = get_order_or_404(order_id)

    if role == 'user' and (not order.user or order.user != requester):
        raise PermissionDenied('This order does not belong to you.')

    if not order.can_cancel:
        raise ValidationError('This order cannot be cancelled once the writer has accepted it.')

    old_status = order.status
    order.status = OrderStatus.CANCELLED
    order.save(update_fields=['status'])
    _record_status_change(order, old_status, OrderStatus.CANCELLED,
                          str(requester.id), role, 'Order cancelled')
    log_audit(str(requester.id), role, 'ORDER_CANCELLED', 'ORDER', order.id, {})
    return order


@db_transaction.atomic
def process_refund(order_id: str, amount: Decimal, reason: str, admin) -> Refund:
    """Create a pending refund record (order transitions to refunded when completed)."""
    try:
        order = Order.objects.select_for_update().get(id=order_id)
    except Order.DoesNotExist:
        raise NotFound(f'Order {order_id} not found.')

    if amount <= Decimal('0') or amount > order.total_amount:
        raise ValidationError(f'Refund amount must be between 0.01 and {order.total_amount}.')

    if Refund.objects.filter(order=order, status__in=['pending', 'completed']).exists():
        raise ValidationError('A pending or completed refund already exists for this order.')

    refund = Refund.objects.create(
        order=order, amount=amount, reason=reason,
        status='pending', processed_by=admin,
    )

    log_audit(str(admin.id), 'admin', 'REFUND_CREATED', 'ORDER', order.id,
              {'amount': str(amount), 'reason': reason})
    return refund


def resend_order_notification(order_id: str, admin):
    """Manually re-trigger the email based on current order status."""
    order = get_order_or_404(order_id)
    
    if order.status == OrderStatus.AWAITING_DETAILS:
        link = generate_secure_link(order.id, 'form_fill', order.customer_email)
        send_details_reminder_email(order, link)
    elif order.status in [OrderStatus.SCRIPT_SUBMITTED, OrderStatus.CUSTOMER_REVIEW, OrderStatus.REVISION_REQUESTED]:
        link = generate_secure_link(order.id, 'script_review', order.customer_email)
        send_script_ready_email(order, link)
    elif order.status == OrderStatus.OUT_FOR_DELIVERY:
        send_out_for_delivery_email(order)
    elif order.status == OrderStatus.DELIVERED:
        send_delivered_email(order)
    elif order.status in [OrderStatus.ORDER_PLACED, OrderStatus.ASSIGNED_TO_WRITER, OrderStatus.ACCEPTED_BY_WRITER, OrderStatus.APPROVED, OrderStatus.UNDER_WRITING]:
        send_payment_verified_email(order)
    elif order.status == OrderStatus.PAYMENT_REJECTED:
        send_payment_rejected_email(order, 'Payment verification was declined. Please re-upload your screenshot.')
    
    log_audit(str(admin.id), 'admin', 'NOTIFICATION_RESENT', 'ORDER', order.id, {'status': order.status})
