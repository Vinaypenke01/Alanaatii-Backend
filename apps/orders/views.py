"""
Orders views — thin controllers delegating to services.
"""
import logging
import os
from django.utils import timezone
from rest_framework import status
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from django.conf import settings
from django.db.models import Count, Q, Sum, Avg, F, ExpressionWrapper, DurationField

from utils.permissions import IsAdminUser, IsCustomerUser, IsWriterUser, IsAnyAuthenticated
from utils.pagination import StandardPagination, LargeResultsPagination
from .models import Order, Transaction, Refund, OrderStatus
from .serializers import (
    OrderCreateSerializer, OrderListSerializer, OrderDetailSerializer,
    TransactionSerializer, ScriptVersionSerializer, RefundSerializer,
    QuestionnaireSubmitSerializer, ScriptSubmitSerializer, RevisionRequestSerializer,
    OrderStatusUpdateSerializer, RefundCreateSerializer, ScriptTrackingSerializer,
)
from . import services

logger = logging.getLogger('apps')


# ─── Customer: Order Lifecycle ────────────────────────────────────────────────

class OrderCreateView(APIView):
    permission_classes = [IsAuthenticated, IsCustomerUser]

    def post(self, request):
        serializer = OrderCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        # Order is now strictly tied to the logged-in user
        order = services.create_order(serializer.validated_data, user=request.user)
        return Response({
            'message': 'Order placed successfully! Payment is pending verification.',
            'order': OrderListSerializer(order).data,
        }, status=status.HTTP_201_CREATED)


class UserOrderListView(APIView):
    permission_classes = [IsAuthenticated, IsCustomerUser]

    def get(self, request):
        orders = (
            Order.objects.filter(user=request.user)
            .select_related('paper', 'letter_theme', 'text_style', 'box', 'gift', 'script_package', 'writer')
            .prefetch_related('assignments')
            .order_by('-created_at')
        )
        paginator = StandardPagination()
        page = paginator.paginate_queryset(orders, request)
        return paginator.get_paginated_response(OrderListSerializer(page, many=True).data)


class UserScriptReviewListView(APIView):
    """Fetch only orders that have a script ready for customer review."""
    permission_classes = [IsAuthenticated, IsCustomerUser]

    def get(self, request):
        from .models import OrderStatus
        orders = (
            Order.objects.filter(
                user=request.user,
                status__in=[OrderStatus.CUSTOMER_REVIEW, OrderStatus.REVISION_REQUESTED, OrderStatus.SCRIPT_SUBMITTED]
            )
            .select_related('paper', 'letter_theme', 'text_style', 'box', 'gift', 'script_package', 'writer')
            .prefetch_related('assignments')
            .order_by('-created_at')
        )
        return Response(OrderListSerializer(orders, many=True).data)


class UserOrderDetailView(APIView):
    permission_classes = [IsAuthenticated, IsCustomerUser]

    def get(self, request, order_id):
        try:
            order = Order.objects.get(id=order_id, user=request.user)
        except Order.DoesNotExist:
            return Response({'error': True, 'message': 'Order not found.'}, status=404)
        return Response(OrderDetailSerializer(order).data)


class QuestionnaireSubmitView(APIView):
    permission_classes = [IsAuthenticated, IsCustomerUser]

    def post(self, request, order_id):
        serializer = QuestionnaireSubmitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order = services.submit_questionnaire(order_id, serializer.validated_data['answers'], request.user)
        return Response({'message': 'Details submitted. Your order is now being processed.', 'status': order.status})


class ScriptApprovalView(APIView):
    permission_classes = [IsAuthenticated, IsCustomerUser]

    def post(self, request, order_id):
        action = request.data.get('action')  # 'approve' or 'revision'
        if action == 'approve':
            order = services.approve_script(order_id, request.user)
            return Response({'message': 'Script approved! We will begin writing your letter.', 'status': order.status})
        elif action == 'revision':
            ser = RevisionRequestSerializer(data=request.data)
            ser.is_valid(raise_exception=True)
            order = services.request_revision(order_id, ser.validated_data['feedback'], request.user)
            return Response({'message': 'Revision request submitted.', 'status': order.status})
        return Response({'error': True, 'message': 'Invalid action. Use "approve" or "revision".'}, status=400)


class UserCancelOrderView(APIView):
    permission_classes = [IsAuthenticated, IsCustomerUser]

    def post(self, request, order_id):
        order = services.cancel_order(order_id, request.user, role='user')
        return Response({'message': 'Order cancelled.', 'status': order.status})


class PaymentScreenshotUploadView(APIView):
    """Allow customer to re-upload payment screenshot (for rejected payments)."""
    permission_classes = [IsAuthenticated, IsCustomerUser]

    def post(self, request, order_id):
        try:
            order = Order.objects.get(id=order_id, user=request.user)
        except Order.DoesNotExist:
            return Response({'error': True, 'message': 'Order not found.'}, status=404)

        if order.status not in [OrderStatus.PAYMENT_PENDING, OrderStatus.PAYMENT_REJECTED]:
            return Response({'error': True, 'message': 'Cannot upload screenshot at this stage.'}, status=400)

        file = request.FILES.get('screenshot')
        if not file:
            return Response({'error': True, 'message': 'No file uploaded.'}, status=400)

        # Validate file size (max 5MB)
        if file.size > 5 * 1024 * 1024:
            return Response({'error': True, 'message': 'File size too large. Maximum is 5MB.'}, status=400)

        # Validate actual image contents with Pillow and sanitize filename
        import uuid as uuid_lib
        from PIL import Image, UnidentifiedImageError
        try:
            img = Image.open(file)
            img.verify()
            img_format = (img.format or 'PNG').lower()
            ext = 'jpg' if img_format == 'jpeg' else img_format
            if ext not in ('jpg', 'png', 'webp', 'gif'):
                return Response({'error': True, 'message': 'Unsupported image format. Upload PNG, JPG, or WEBP.'}, status=400)
            file.seek(0)
        except (UnidentifiedImageError, Exception):
            return Response({'error': True, 'message': 'Invalid image file. Please upload a valid screenshot.'}, status=400)

        # Save file to Cloudinary (via default_storage)
        from django.core.files.storage import default_storage
        filename = f'payment_screenshots/{order_id}_{timezone.now().strftime("%Y%m%d%H%M%S")}_{uuid_lib.uuid4().hex[:8]}.{ext}'
        saved_path = default_storage.save(filename, file)
        file_url = default_storage.url(saved_path)

        order.payment_ss = file_url
        order.status = OrderStatus.PAYMENT_PENDING
        order.save(update_fields=['payment_ss', 'status'])

        # Update pending transaction or create new one
        txn = order.transactions.filter(status='pending').order_by('-created_at').first()
        if txn:
            txn.screenshot_url = file_url
            txn.save(update_fields=['screenshot_url'])
        else:
            Transaction.objects.create(order=order, amount=order.total_amount, screenshot_url=file_url)

        return Response({'message': 'Payment screenshot uploaded.', 'url': file_url})


# ─── Writer: Script Management ────────────────────────────────────────────────

class WriterScriptSubmitView(APIView):
    permission_classes = [IsAuthenticated, IsWriterUser]

    def post(self, request, order_id):
        ser = ScriptSubmitSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        script = services.submit_script(
            order_id, ser.validated_data['content'],
            ser.validated_data.get('writer_note', ''),
            request.user,
        )
        return Response({
            'message': 'Script submitted successfully.',
            'version': ScriptVersionSerializer(script).data,
        })


class WriterDraftView(APIView):
    """Auto-save draft endpoint."""
    permission_classes = [IsAuthenticated, IsWriterUser]

    @staticmethod
    def _ensure_assigned(order_id, writer):
        from apps.writers.models import WriterAssignment
        return WriterAssignment.objects.filter(
            order_id=order_id,
            writer=writer,
        ).exclude(status__in=['declined', 'cancelled']).exists()

    def get(self, request, order_id):
        from apps.writers.models import WriterDraft
        if not self._ensure_assigned(order_id, request.user):
            return Response({'error': True, 'message': 'You are not assigned to this order.'}, status=403)
        try:
            draft = WriterDraft.objects.get(order_id=order_id, writer=request.user)
            return Response({'draft_content': draft.draft_content, 'last_saved_at': draft.last_saved_at})
        except WriterDraft.DoesNotExist:
            return Response({'draft_content': '', 'last_saved_at': None})

    def put(self, request, order_id):
        from apps.writers.models import WriterDraft
        if not self._ensure_assigned(order_id, request.user):
            return Response({'error': True, 'message': 'You are not assigned to this order.'}, status=403)
        content = request.data.get('draft_content', '')
        draft, _ = WriterDraft.objects.update_or_create(
            order_id=order_id, writer=request.user,
            defaults={'draft_content': content, 'last_saved_at': timezone.now()},
        )
        return Response({'message': 'Draft saved.', 'last_saved_at': draft.last_saved_at})


class WriterOrderListView(APIView):
    """Writer sees their assigned orders."""
    permission_classes = [IsAuthenticated, IsWriterUser]

    def get(self, request):
        from apps.writers.models import WriterAssignment
        status_filter = request.query_params.get('status', 'accepted')
        assignments = (
            WriterAssignment.objects.filter(writer=request.user, status=status_filter)
            .select_related(
                'order',
                'order__paper',
                'order__letter_theme',
                'order__text_style',
                'order__box',
                'order__gift',
                'order__script_package',
                'order__writer',
            )
            .prefetch_related('order__assignments')
            .order_by('-assigned_at')
        )
        data = [
            {
                'assignment_id': str(a.id),
                'order': OrderListSerializer(a.order).data,
                'status': a.status,
                'assigned_at': a.assigned_at,
            }
            for a in assignments
        ]
        return Response(data)


class WriterOrderDetailView(APIView):
    """Writer sees full details of an order assigned to them."""
    permission_classes = [IsAuthenticated, IsWriterUser]

    def get(self, request, order_id):
        from apps.writers.models import WriterAssignment
        # Verify this writer is assigned to this order
        try:
            assignment = WriterAssignment.objects.filter(
                order_id=order_id, writer=request.user, 
                status__in=['pending', 'accepted', 'completed']
            ).first()
            if not assignment:
                raise WriterAssignment.DoesNotExist()
        except WriterAssignment.DoesNotExist:
            return Response({'error': True, 'message': 'Access denied or assignment not found.'}, status=403)
        
        data = OrderDetailSerializer(assignment.order).data
        data['submission_due_at'] = assignment.submission_due_at
        data['assignment_status'] = assignment.status
        data['assignment_id'] = str(assignment.id)
        return Response(data)


# ─── Admin: Order Management ──────────────────────────────────────────────────

class AdminOrderStatusStatsView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request):
        qs = Order.objects.all()
        
        # Apply the same filters as the list view (except status)
        product_type = request.query_params.get('product_type')
        if product_type and product_type != 'all':
            if product_type == 'letter':
                qs = qs.filter(product_type__in=['letter', 'letterBox'])
            else:
                qs = qs.filter(product_type=product_type)
        
        status_filter = request.query_params.get('status')
        if status_filter and status_filter != 'all':
            qs = qs.filter(status=status_filter)
            
        start_date = request.query_params.get('start_date')
        if start_date:
            qs = qs.filter(created_at__date__gte=start_date)
            
        end_date = request.query_params.get('end_date')
        if end_date:
            qs = qs.filter(created_at__date__lte=end_date)

        search = request.query_params.get('search')
        if search:
            from django.db.models import Q
            qs = qs.filter(
                Q(customer_name__icontains=search) | 
                Q(customer_email__icontains=search) | 
                Q(id__icontains=search) |
                Q(transactions__bank_transaction_id__icontains=search)
            ).distinct()
            
        # Get counts per status
        stats = qs.values('status').annotate(count=Count('status'))
        
        # Also get total count
        total_count = qs.count()
        
        # Convert to a more usable dict format: {status_key: count}
        stats_dict = {item['status']: item['count'] for item in stats}
        stats_dict['all'] = total_count
        
        return Response(stats_dict)

class AdminOrderListView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request):
        qs = (
            Order.objects.all()
            .select_related('paper', 'letter_theme', 'text_style', 'box', 'gift', 'script_package', 'writer')
            .prefetch_related('assignments')
        )
        
        # Filtering
        status_filter = request.query_params.get('status')
        if status_filter and status_filter != 'all':
            if ',' in status_filter:
                statuses = [s.strip() for s in status_filter.split(',')]
                qs = qs.filter(status__in=statuses)
            else:
                qs = qs.filter(status=status_filter)
            
        product_type = request.query_params.get('product_type')
        if product_type and product_type != 'all':
            if product_type == 'letter':
                qs = qs.filter(product_type__in=['letter', 'letterBox'])
            else:
                qs = qs.filter(product_type=product_type)

        writer_id = request.query_params.get('writer')
        if writer_id:
            qs = qs.filter(writer_id=writer_id)
            
        start_date = request.query_params.get('start_date')
        if start_date:
            qs = qs.filter(created_at__date__gte=start_date)
            
        end_date = request.query_params.get('end_date')
        if end_date:
            qs = qs.filter(created_at__date__lte=end_date)

        qs = qs.order_by('-created_at')

        search = request.query_params.get('search')
        if search:
            from django.db.models import Q
            qs = qs.filter(
                Q(customer_name__icontains=search) | 
                Q(customer_email__icontains=search) | 
                Q(id__icontains=search) |
                Q(transactions__bank_transaction_id__icontains=search)
            ).distinct()
            
        paginator = LargeResultsPagination()
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(OrderListSerializer(page, many=True).data)


class AdminOrderDetailView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request, order_id):
        try:
            order = Order.objects.get(id=order_id)
        except Order.DoesNotExist:
            return Response({'error': True, 'message': 'Order not found.'}, status=404)
        return Response(OrderDetailSerializer(order).data)

    def patch(self, request, order_id):
        from apps.accounts.models import Admin
        try:
            order = Order.objects.get(id=order_id)
        except Order.DoesNotExist:
            return Response({'error': True, 'message': 'Order not found.'}, status=404)

        admin = Admin.objects.get(id=request.user.id)
        data = request.data

        # If updating status, delegate to service
        new_status = data.get('status') or data.get('new_status')
        if new_status:
            extra_data = {}
            for field in ['tracking_id', 'courier_name', 'est_arrival', 'internal_notes', 'gift_price', 'total_amount', 'custom_gift_name']:
                if field in data and data[field] is not None:
                    extra_data[field] = data[field]
            
            order = services.admin_update_order_status(
                order_id, new_status, admin, 
                note=data.get('note') or 'Status updated via detail patch',
                extra_data=extra_data or None
            )
        else:
            # Update other allowed fields directly
            for field in ['internal_notes', 'tracking_id', 'courier_name', 'est_arrival', 'gift_price', 'total_amount', 'custom_gift_name']:
                if field in data:
                    setattr(order, field, data[field])
            order.save()

        return Response({
            'message': 'Order updated successfully.',
            'order': OrderDetailSerializer(order).data
        })


class AdminOrderStatusUpdateView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def patch(self, request, order_id):
        from apps.accounts.models import Admin
        ser = OrderStatusUpdateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        admin = Admin.objects.get(id=request.user.id)

        extra_data = {}
        for field in ['tracking_id', 'courier_name', 'est_arrival', 'internal_notes', 'gift_price', 'total_amount']:
            if field in data and data[field] is not None:
                extra_data[field] = data[field]

        order = services.admin_update_order_status(
            order_id, data['new_status'], admin, note=data.get('note'), extra_data=extra_data or None
        )
        return Response({'message': f'Order status updated to {order.status}.', 'status': order.status})


class AdminOrderCancelView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def post(self, request, order_id):
        from apps.accounts.models import Admin
        admin = Admin.objects.get(id=request.user.id)
        order = services.cancel_order(order_id, admin, role='admin')
        return Response({'message': 'Order cancelled.', 'status': order.status})


class AdminAssignWriterView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def post(self, request, order_id):
        from apps.accounts.models import Admin
        writer_id = request.data.get('writer_id')
        if not writer_id:
            return Response({'error': True, 'message': 'writer_id is required.'}, status=400)
            
        admin = Admin.objects.get(id=request.user.id)
        assignment = services.assign_order_to_writer(order_id, writer_id, admin)
        return Response({
            'message': 'Order assigned successfully.',
            'assignment_id': str(assignment.id)
        })


class AdminScriptTrackingView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request):
        from apps.admin_ops.models import MandatoryQuestion
        # Pre-cache mandatory questions to avoid N+1 query loop inside the serializer
        questions = MandatoryQuestion.objects.all()
        q_map = {q.id: q.question_text for q in questions}

        qs = Order.objects.filter(
            status__in=[
                'awaiting_details',
                'order_placed',
                'assigned_to_writer', 
                'assignment_rejected',
                'accepted_by_writer', 
                'revision_requested', 
                'script_submitted', 
                'customer_review',
                'approved',
                'under_writing',
                'delivered'
            ]
        ).exclude(
            product_type__in=['letterPaper', 'individual']
        ).select_related(
            'paper', 'letter_theme', 'text_style', 'box', 'gift', 'script_package', 'writer'
        ).prefetch_related('assignments__writer').order_by('delivery_date', 'created_at')

        # Add any date filters if present
        start_date = request.query_params.get('start_date')
        if start_date:
            qs = qs.filter(created_at__date__gte=start_date)
        end_date = request.query_params.get('end_date')
        if end_date:
            qs = qs.filter(created_at__date__lte=end_date)

        data = ScriptTrackingSerializer(qs, many=True, context={'q_map': q_map}).data

        response_data = {
            'awaiting_acceptance': [o for o in data if o['status'] in ['awaiting_details', 'order_placed', 'assigned_to_writer']],
            'rejected': [o for o in data if o['status'] == 'assignment_rejected'],
            'in_progress': [o for o in data if o['status'] in ['accepted_by_writer', 'revision_requested']],
            'submitted': [o for o in data if o['status'] in ['script_submitted', 'customer_review']],
            'approved': [o for o in data if o['status'] in ['approved', 'under_writing', 'delivered']]
        }

        return Response(response_data)


class AdminReassignOrderView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def post(self, request, order_id):
        from apps.accounts.models import Admin
        admin = Admin.objects.get(id=request.user.id)
        exclude_writer = request.data.get('exclude_writer_id', '')
        assignment = services.reassign_order(order_id, exclude_writer, admin)
        return Response({'message': 'Order reassigned.', 'assignment_id': str(assignment.id)})


class AdminOrderResendNotificationView(APIView):
    """Manually re-trigger email for the current status."""
    permission_classes = [IsAuthenticated, IsAdminUser]

    def post(self, request, order_id):
        from apps.accounts.models import Admin
        admin = Admin.objects.get(id=request.user.id)
        services.resend_order_notification(order_id, admin)
        return Response({'message': 'Notification resent successfully.'})


# ─── Admin: Payment Verification ─────────────────────────────────────────────

class AdminPaymentListView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request):
        status_filter = request.query_params.get('status', 'pending')
        qs = (
            Transaction.objects.filter(status=status_filter)
            # Exclude WhatsApp gift orders — they have no payment screenshot to verify.
            # They are managed separately in the Manage Orders > WhatsApp Orders tab.
            .exclude(order__product_type='letterBoxGift')
            .select_related(
                'order',
                'order__paper',
                'order__letter_theme',
                'order__text_style',
                'order__box',
                'order__gift',
                'order__script_package',
                'order__writer'
            )
            .prefetch_related('order__assignments')
            .order_by('-created_at')
        )
        paginator = StandardPagination()
        page = paginator.paginate_queryset(qs, request)
        data = []
        for txn in page:
            row = TransactionSerializer(txn).data
            row['order'] = OrderListSerializer(txn.order).data
            data.append(row)
        return paginator.get_paginated_response(data)


class AdminPaymentVerifyView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def post(self, request, transaction_id):
        from apps.accounts.models import Admin
        bank_txn_id = request.data.get('bank_transaction_id', '').strip()
        if not bank_txn_id:
            return Response({'error': True, 'message': 'Bank Reference Number (UTR) is required.'}, status=400)
        
        # Validation: Length check
        if len(bank_txn_id) < 6:
            return Response({'error': True, 'message': 'Invalid Bank Reference Number. It must be at least 6 characters.'}, status=400)
        
        if len(bank_txn_id) > 30:
            return Response({'error': True, 'message': 'Invalid Bank Reference Number. Maximum length is 30 characters.'}, status=400)

        # Validation: Uniqueness check (Duplicate UTR prevention)
        if Transaction.objects.filter(bank_transaction_id__iexact=bank_txn_id, status='verified').exists():
            return Response({'error': True, 'message': 'This Bank Reference Number (UTR) has already been used to verify another order.'}, status=400)
            
        admin = Admin.objects.get(id=request.user.id)
        order = services.verify_payment(str(transaction_id), bank_txn_id, admin)
        return Response({'message': 'Payment verified.', 'order_status': order.status})


class AdminPaymentRejectView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def post(self, request, transaction_id):
        from apps.accounts.models import Admin
        reason = request.data.get('reason', 'Payment could not be verified.')
        admin = Admin.objects.get(id=request.user.id)
        order = services.reject_payment(str(transaction_id), reason, admin)
        return Response({'message': 'Payment rejected.', 'order_status': order.status})


# ─── Admin: Refunds ───────────────────────────────────────────────────────────

class AdminRefundListCreateView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request):
        qs = Refund.objects.all().order_by('-created_at')
        paginator = StandardPagination()
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(RefundSerializer(page, many=True).data)

    def post(self, request):
        from apps.accounts.models import Admin
        from decimal import Decimal
        ser = RefundCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        admin = Admin.objects.get(id=request.user.id)
        refund = services.process_refund(
            ser.validated_data['order'].id,
            Decimal(str(ser.validated_data['amount'])),
            ser.validated_data['reason'],
            admin,
        )
        return Response(RefundSerializer(refund).data, status=status.HTTP_201_CREATED)


class AdminRefundUpdateView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def patch(self, request, pk):
        from django.db import transaction as db_transaction
        from apps.notifications.services import log_audit
        from .models import OrderStatusHistory

        refund_status = request.data.get('status')
        if refund_status not in ['completed', 'rejected']:
            return Response({'error': True, 'message': 'Invalid refund status.'}, status=400)

        with db_transaction.atomic():
            try:
                refund = Refund.objects.select_for_update().select_related('order').get(pk=pk)
            except Refund.DoesNotExist:
                return Response({'error': True, 'message': 'Refund not found.'}, status=404)

            if refund.status != 'pending':
                return Response({'error': True, 'message': f'Refund is already {refund.status}.'}, status=400)

            refund.status = refund_status
            if refund_status == 'completed':
                refund.processed_at = timezone.now()
                order = refund.order
                old_status = order.status
                order.status = OrderStatus.REFUNDED
                order.save(update_fields=['status'])
                OrderStatusHistory.objects.create(
                    order=order,
                    old_status=old_status,
                    new_status=OrderStatus.REFUNDED,
                    changed_by_id=str(request.user.id),
                    changed_by_role='admin',
                    note=f'Refund completed (₹{refund.amount})',
                )
            refund.save(update_fields=['status', 'processed_at'])
            log_audit(
                str(request.user.id), 'admin', f'REFUND_{refund_status.upper()}',
                'REFUND', str(refund.id), {'order_id': refund.order_id, 'amount': str(refund.amount)},
            )
        return Response(RefundSerializer(refund).data)


# ─── Analytics ───────────────────────────────────────────────────────────────

class AdminAnalyticsView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def get(self, request):
        from datetime import timedelta
        import collections
        from apps.admin_ops.models import SupportMessage
        from apps.orders.models import Refund, ProductType
        from apps.writers.models import Payout, WriterAssignment, AssignmentStatus
        from apps.notifications.models import SecureLink, AuditLog, SecureLinkType

        # ── Shared exclusion set (non-revenue orders) ──────────────────────────
        EXCLUDED_STATUSES = [
            OrderStatus.PAYMENT_PENDING,
            OrderStatus.PAYMENT_REJECTED,
            OrderStatus.CANCELLED,
            OrderStatus.REFUNDED,
        ]
        revenue_qs = Order.objects.exclude(status__in=EXCLUDED_STATUSES)

        # ── QUERY 1: All core Order counts in one aggregate ────────────────────
        stats = Order.objects.aggregate(
            total=Count('id'),
            pending=Count('id', filter=Q(status=OrderStatus.PAYMENT_PENDING)),
            completed=Count('id', filter=Q(status=OrderStatus.DELIVERED)),
            cancelled=Count('id', filter=Q(status=OrderStatus.CANCELLED)),
            pending_scripts=Count('id', filter=Q(status__in=[
                OrderStatus.ACCEPTED_BY_WRITER, OrderStatus.REVISION_REQUESTED
            ]))
        )

        # ── QUERY 2: All Transaction stats in one aggregate ────────────────────
        tx_stats = Transaction.objects.aggregate(
            total_count=Count('id'),
            verified_sum=Sum('amount', filter=Q(status='verified')),
            pending_count=Count('id', filter=Q(status='pending')),
            rejected_count=Count('id', filter=Q(status='rejected')),
        )
        total_revenue   = tx_stats['verified_sum'] or 0
        pending_payments = tx_stats['pending_count'] or 0
        total_tx_count  = tx_stats['total_count'] or 0
        rejected_tx_count = tx_stats['rejected_count'] or 0

        # ── QUERY 3: SupportMessage + Refund counts batched ───────────────────
        support_new     = SupportMessage.objects.filter(status='new').count()
        refunds_pending = Refund.objects.filter(status='pending').count()

        avg_order_value = round(float(total_revenue) / stats['total']) if stats['total'] > 0 else 0
        delivery_rate   = round((stats['completed'] / stats['total']) * 100) if stats['total'] > 0 else 0

        # ── QUERY 4: Orders by status ──────────────────────────────────────────
        orders_by_status_qs = list(
            Order.objects.values('status').annotate(count=Count('id')).order_by('-count')
        )

        # ── QUERY 5: Orders by type ────────────────────────────────────────────
        orders_by_type_qs = list(
            Order.objects.values('product_type').annotate(count=Count('id')).order_by('-count')
        )

        # ── Monthly trend — last 6 months (QUERY 6) ───────────────────────────
        now = timezone.now()
        month_counts = collections.OrderedDict()
        for i in range(5, -1, -1):
            m_date = now - timedelta(days=i * 30)
            month_counts[m_date.strftime('%b')] = 0
        six_months_ago = now - timedelta(days=180)
        for date in Order.objects.filter(created_at__gte=six_months_ago).values_list('created_at', flat=True):
            m_name = date.strftime('%b')
            if m_name in month_counts:
                month_counts[m_name] += 1

        # ── QUERY 7: Recent orders — NO assignments prefetch (avoids N+1) ─────
        # assignments prefetch was causing 1 extra query per order (20 queries).
        # accepted_at is derived from Order.assigned_at instead (already on Order).
        recent_orders_qs = (
            Order.objects
            .select_related('paper', 'letter_theme', 'text_style', 'box', 'gift', 'script_package', 'writer')
            .prefetch_related('assignments')
            .order_by('-created_at')[:10]
        )
        recent_orders = OrderListSerializer(recent_orders_qs, many=True).data

        # ── QUERY 8: All financial aggregates in one shot ─────────────────────
        fin = revenue_qs.filter(express_script=True).aggregate(
            express_sum=Sum('express_price')
        )
        fin2 = revenue_qs.aggregate(discount_sum=Sum('discount_amt'))
        total_payouts = Payout.objects.filter(status='processed').aggregate(
            total=Sum('amount')
        )['total'] or 0
        total_discounts = fin2['discount_sum'] or 0
        express_revenue = fin['express_sum'] or 0
        net_profit = float(total_revenue) - float(total_payouts)

        # ── QUERY 9: Product category performance ─────────────────────────────
        product_labels = dict(ProductType.choices)
        product_type_performance = [
            {
                'type': p['product_type'],
                'label': product_labels.get(p['product_type'], p['product_type']),
                'units_sold': p['units_sold'],
                'total_revenue': float(p['total_revenue'] or 0),
                'avg_selling_price': round(float(p['avg_price'] or 0), 2),
            }
            for p in revenue_qs.values('product_type').annotate(
                units_sold=Count('id'),
                total_revenue=Sum('total_amount'),
                avg_price=Avg('total_amount'),
            ).order_by('-total_revenue')
        ]

        # ── QUERIES 10–15: Catalog item breakdowns (6 queries) ────────────────
        def _fmt(qs, id_key, title_key, price_key):
            return [
                {
                    'id': str(r[id_key]),
                    'title': r[title_key],
                    'price': float(r[price_key] or 0),
                    'units_sold': r['units_sold'],
                    'revenue': float(r['revenue'] or 0),
                }
                for r in qs
            ]

        paper_sales = _fmt(
            revenue_qs.filter(paper__isnull=False).values(
                'paper__id', 'paper__title', 'paper__price'
            ).annotate(
                units_sold=Sum('paper_quantity'),
                revenue=Sum(F('paper_quantity') * F('paper__price')),
            ).order_by('-revenue')[:10],
            'paper__id', 'paper__title', 'paper__price',
        )
        box_sales = _fmt(
            revenue_qs.filter(box__isnull=False).values(
                'box__id', 'box__title', 'box__price'
            ).annotate(units_sold=Count('id'), revenue=Sum('box_price'))
            .order_by('-revenue')[:10],
            'box__id', 'box__title', 'box__price',
        )
        gift_sales = _fmt(
            revenue_qs.filter(gift__isnull=False).values(
                'gift__id', 'gift__title', 'gift__price'
            ).annotate(units_sold=Count('id'), revenue=Sum('gift_price'))
            .order_by('-revenue')[:10],
            'gift__id', 'gift__title', 'gift__price',
        )
        theme_sales = _fmt(
            revenue_qs.filter(letter_theme__isnull=False).values(
                'letter_theme__id', 'letter_theme__title', 'letter_theme__price'
            ).annotate(units_sold=Count('id'), revenue=Sum('base_price'))
            .order_by('-revenue')[:10],
            'letter_theme__id', 'letter_theme__title', 'letter_theme__price',
        )
        style_sales = _fmt(
            revenue_qs.filter(text_style__isnull=False).values(
                'text_style__id', 'text_style__title', 'text_style__price'
            ).annotate(units_sold=Count('id'), revenue=Sum('style_price'))
            .order_by('-revenue')[:10],
            'text_style__id', 'text_style__title', 'text_style__price',
        )
        package_sales = _fmt(
            revenue_qs.filter(script_package__isnull=False).values(
                'script_package__id', 'script_package__title', 'script_package__price'
            ).annotate(units_sold=Count('id'), revenue=Sum('base_price'))
            .order_by('-revenue')[:10],
            'script_package__id', 'script_package__title', 'script_package__price',
        )

        # ── QUERY 16: SLA — avg script completion time ────────────────────────
        completion_delta = revenue_qs.filter(
            assigned_at__isnull=False,
            submitted_at__isnull=False,
        ).annotate(
            completion_duration=ExpressionWrapper(
                F('submitted_at') - F('assigned_at'),
                output_field=DurationField(),
            )
        ).aggregate(avg_duration=Avg('completion_duration'))['avg_duration']

        avg_script_completion_hours = (
            round(completion_delta.total_seconds() / 3600, 1)
            if completion_delta else None
        )

        # ── QUERY 17: Writer decline count ────────────────────────────────────
        decline_count = WriterAssignment.objects.filter(
            status=AssignmentStatus.DECLINED
        ).count()

        # ── QUERY 18: Recent admin actions (last 24 h) ────────────────────────
        last_24h = now - timedelta(hours=24)
        recent_admin_actions = list(
            AuditLog.objects.filter(created_at__gte=last_24h)
            .order_by('-created_at')[:20]
            .values('action_key', 'entity_type', 'entity_id', 'user_id', 'user_role', 'created_at')
        )
        for action in recent_admin_actions:
            action['created_at'] = action['created_at'].isoformat()

        # ── QUERY 19: Top destinations ────────────────────────────────────────
        top_destinations = list(
            revenue_qs
            .filter(city__isnull=False)
            .exclude(city='')
            .values('city')
            .annotate(order_count=Count('id'))
            .order_by('-order_count')[:5]
        )

        # ── QUERY 20: SecureLink funnel — 2 counts merged into 1 aggregate ────
        sl_stats = SecureLink.objects.filter(
            link_type=SecureLinkType.FORM_FILL
        ).aggregate(
            total=Count('id'),
            used=Count('id', filter=Q(is_used=True)),
        )
        total_form_links = sl_stats['total'] or 0
        used_form_links  = sl_stats['used'] or 0
        questionnaire_completion_rate = (
            round((used_form_links / total_form_links) * 100, 1)
            if total_form_links > 0 else 0
        )

        # Payment rejection ratio (from already-fetched tx_stats)
        payment_rejection_ratio = (
            round((rejected_tx_count / total_tx_count) * 100, 1)
            if total_tx_count > 0 else 0
        )

        # ── Response ──────────────────────────────────────────────────────────
        return Response({
            # Core dashboard metrics (backward-compatible)
            'total_orders': stats['total'],
            'total_revenue': float(total_revenue),
            'avg_order_value': avg_order_value,
            'delivery_rate': delivery_rate,
            'months': list(month_counts.keys()),
            'month_data': list(month_counts.values()),
            'pending_payments': pending_payments,
            'pending_support': support_new,
            'pending_refunds': refunds_pending,
            'pending_scripts': stats['pending_scripts'],
            'orders_by_status': {s['status']: s['count'] for s in orders_by_status_qs},
            'orders_by_type': {t['product_type']: t['count'] for t in orders_by_type_qs},
            'recent_orders': recent_orders,

            # ── Advanced Financials ──
            'total_payouts': float(total_payouts),
            'net_profit': round(net_profit, 2),
            'total_discounts_applied': float(total_discounts),
            'express_revenue': float(express_revenue),

            # ── Product Performance ──
            'product_type_performance': product_type_performance,

            # ── Catalog Breakdowns ──
            'catalog_breakdown': {
                'papers': paper_sales,
                'boxes': box_sales,
                'gifts': gift_sales,
                'themes': theme_sales,
                'styles': style_sales,
                'packages': package_sales,
            },

            # ── Writer SLA Metrics ──
            'avg_script_completion_hours': avg_script_completion_hours,
            'decline_count': decline_count,
            'recent_admin_actions': recent_admin_actions,

            # ── Funnel & Logistics ──
            'top_destinations': top_destinations,
            'questionnaire_completion_rate': questionnaire_completion_rate,
            'payment_rejection_ratio': payment_rejection_ratio,
        })

# ─── Coupon Validation (public-ish) ──────────────────────────────────────────


class CouponValidateView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        from apps.admin_ops.services import validate_coupon
        from decimal import Decimal
        code = request.data.get('code', '')
        order_total = Decimal(str(request.data.get('order_total', '0')))
        discount = validate_coupon(code, order_total)
        return Response({'discount_amount': float(discount), 'code': code.upper()})
