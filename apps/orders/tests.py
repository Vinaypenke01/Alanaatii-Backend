"""
Regression tests for Orders security, pricing validation, and FSM guards.
"""
from decimal import Decimal
from django.test import TestCase
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.models import User, Writer, Admin
from apps.orders.models import Order, OrderStatus, Transaction
from apps.orders.serializers import OrderCreateSerializer, OrderStatusUpdateSerializer
from apps.orders import services


class OrderSecurityAndFSMTests(TestCase):
    def setUp(self):
        self.user_a = User.objects.create_user(
            email='alice@example.com', password='StrongPassword!123', full_name='Alice'
        )
        self.user_b = User.objects.create_user(
            email='bob@example.com', password='StrongPassword!123', full_name='Bob'
        )
        self.admin = Admin.objects.create_user(
            email='admin@example.com', password='StrongPassword!123', full_name='Admin', role='super_admin'
        )
        self.order = Order.objects.create(
            product_type='letter',
            customer_name='Alice',
            customer_phone='9876543210',
            customer_email='alice@example.com',
            user=self.user_a,
            status=OrderStatus.PAYMENT_PENDING,
            total_amount=Decimal('500.00'),
        )

    def test_customer_cannot_cancel_another_users_order(self):
        with self.assertRaises(PermissionDenied):
            services.cancel_order(self.order.id, self.user_b, role='user')

    def test_owner_can_cancel_pending_order_once(self):
        cancelled = services.cancel_order(self.order.id, self.user_a, role='user')
        self.assertEqual(cancelled.status, OrderStatus.CANCELLED)
        self.assertFalse(cancelled.can_cancel)
        with self.assertRaises(ValidationError):
            services.cancel_order(self.order.id, self.user_a, role='user')

    def test_cannot_reject_already_verified_payment(self):
        txn = Transaction.objects.create(
            order=self.order,
            amount=Decimal('500.00'),
            screenshot_url='https://example.com/ss.png',
            status='verified',
            bank_transaction_id='UTR123456789',
        )
        with self.assertRaises(ValidationError):
            services.reject_payment(str(txn.id), 'Duplicate', self.admin)

    def test_order_create_serializer_rejects_invalid_quantities(self):
        base_payload = {
            'product_type': 'letter',
            'customer_name': 'Alice',
            'customer_phone': '9876543210',
            'customer_email': 'alice@example.com',
        }
        ser_zero_len = OrderCreateSerializer(data={**base_payload, 'custom_letter_length': '0'})
        self.assertFalse(ser_zero_len.is_valid())
        self.assertIn('custom_letter_length', ser_zero_len.errors)

        ser_decimal_len = OrderCreateSerializer(data={**base_payload, 'custom_letter_length': '2.5'})
        self.assertFalse(ser_decimal_len.is_valid())

        ser_neg_qty = OrderCreateSerializer(data={**base_payload, 'paper_quantity': -2})
        self.assertFalse(ser_neg_qty.is_valid())
        self.assertIn('paper_quantity', ser_neg_qty.errors)

    def test_status_update_serializer_rejects_unknown_status(self):
        ser = OrderStatusUpdateSerializer(data={'new_status': 'not_a_real_status'})
        self.assertFalse(ser.is_valid())
        self.assertIn('new_status', ser.errors)
