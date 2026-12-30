"""
Regression tests for Accounts, Writer profile protection, OTP, and SuperAdmin guards.
"""
from django.test import TestCase
from rest_framework.test import APIClient

from apps.accounts.models import Admin, Writer, OTPVerification
from apps.accounts.serializers import WriterProfileSerializer, get_tokens_for_user


class AccountsSecurityTests(TestCase):
    def setUp(self):
        self.super_admin = Admin.objects.create_user(
            email='super@example.com', password='StrongPassword!123', full_name='Super', role='super_admin'
        )
        self.moderator = Admin.objects.create_user(
            email='mod@example.com', password='StrongPassword!123', full_name='Mod', role='moderator'
        )
        self.writer = Writer.objects.create_user(
            email='writer@example.com',
            password='StrongPassword!123',
            full_name='Writer One',
            phone='9876543210',
            status='active',
            delayed_submissions_count=3,
        )

    def test_writer_profile_serializer_blocks_status_and_delay_tampering(self):
        ser = WriterProfileSerializer(
            instance=self.writer,
            data={'full_name': 'Writer Updated', 'status': 'inactive', 'delayed_submissions_count': 0},
            partial=True,
        )
        self.assertTrue(ser.is_valid(), ser.errors)
        ser.save()
        self.writer.refresh_from_db()
        self.assertEqual(self.writer.full_name, 'Writer Updated')
        self.assertEqual(self.writer.status, 'active')
        self.assertEqual(self.writer.delayed_submissions_count, 3)

    def test_otp_generate_invalidates_previous_unused_codes(self):
        first = OTPVerification.generate_code('writer@example.com', 'reset_password')
        second = OTPVerification.generate_code('writer@example.com', 'reset_password')
        first.refresh_from_db()
        self.assertTrue(first.is_verified)
        self.assertFalse(second.is_verified)
        self.assertEqual(len(second.code), 6)

    def test_wipe_orders_requires_super_admin_and_confirmation(self):
        client = APIClient()
        mod_tokens = get_tokens_for_user(self.moderator, 'admin')
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {mod_tokens['access']}")
        res = client.post('/api/v1/admin/settings/wipe-orders/', {'confirmation': 'DELETE ALL ORDERS'}, format='json')
        self.assertEqual(res.status_code, 403)

        super_tokens = get_tokens_for_user(self.super_admin, 'admin')
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {super_tokens['access']}")
        res_bad = client.post('/api/v1/admin/settings/wipe-orders/', {}, format='json')
        self.assertEqual(res_bad.status_code, 400)
