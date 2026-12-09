from decimal import Decimal
import hashlib
import hmac
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from donations.models import Donation, PaymentTransaction, Project, Receipt


class NgoDashboardTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='adminuser',
            password='testpass123',
            role='admin',
        )
        Project.objects.create(
            name='Test Project',
            description='A project with decimal utilization metrics.',
            start_date='2024-01-01',
            end_date='2024-12-31',
            estimated_budget=Decimal('10000.00'),
            allocated_budget=Decimal('1000.00'),
            spent_amount=Decimal('750.00'),
            status='active',
            created_by=self.user,
        )

    def test_ngo_dashboard_renders_with_decimal_chart_values(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse('ngo_dashboard'))

        self.assertEqual(response.status_code, 200)


@override_settings(
    RAZORPAY_KEY_ID='rzp_test_key',
    RAZORPAY_KEY_SECRET='test-payment-secret',
    RAZORPAY_WEBHOOK_SECRET='test-webhook-secret',
)
class RazorpayPaymentFlowTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='donor',
            email='donor@example.com',
            password='SafePassword123!',
            role='donor',
        )
        self.client.force_login(self.user)

    def create_pending_donation(self):
        with patch(
            'donations.views._razorpay_api_request',
            return_value={'id': 'order_test_123', 'status': 'created'},
        ):
            response = self.client.post(reverse('create_razorpay_order'), {
                'amount': '25.00',
                'category': 'general',
            })

        self.assertEqual(response.status_code, 200)
        donation = Donation.objects.get(pk=response.json()['donation_id'])
        self.assertEqual(donation.payment_status, 'pending')
        return donation

    def payment_signature(self, payment_id='pay_test_123'):
        message = f'order_test_123|{payment_id}'.encode()
        return hmac.new(
            b'test-payment-secret', message, hashlib.sha256
        ).hexdigest()

    def test_order_is_persisted_pending_until_gateway_confirms_capture(self):
        donation = self.create_pending_donation()
        payment = {
            'id': 'pay_test_123',
            'order_id': 'order_test_123',
            'amount': 2500,
            'currency': 'INR',
            'status': 'captured',
            'captured': True,
            'method': 'upi',
        }
        with patch('donations.views._razorpay_api_request', return_value=payment):
            response = self.client.post(
                reverse('verify_razorpay_payment'),
                data=json.dumps({
                    'donation_id': donation.pk,
                    'razorpay_order_id': 'order_test_123',
                    'razorpay_payment_id': 'pay_test_123',
                    'razorpay_signature': self.payment_signature(),
                }),
                content_type='application/json',
            )

        self.assertEqual(response.status_code, 200)
        donation.refresh_from_db()
        self.assertEqual(donation.payment_status, 'completed')
        self.assertTrue(Receipt.objects.filter(donation=donation).exists())
        self.assertEqual(
            PaymentTransaction.objects.get(donation=donation).gateway_transaction_id,
            'pay_test_123',
        )

    def test_invalid_signature_never_completes_donation_or_calls_gateway(self):
        donation = self.create_pending_donation()
        with patch('donations.views._razorpay_api_request') as api_request:
            response = self.client.post(
                reverse('verify_razorpay_payment'),
                data=json.dumps({
                    'donation_id': donation.pk,
                    'razorpay_order_id': 'order_test_123',
                    'razorpay_payment_id': 'pay_test_123',
                    'razorpay_signature': 'invalid',
                }),
                content_type='application/json',
            )

        self.assertEqual(response.status_code, 400)
        api_request.assert_not_called()
        donation.refresh_from_db()
        self.assertEqual(donation.payment_status, 'pending')

    def test_authorized_payment_remains_pending_until_capture(self):
        donation = self.create_pending_donation()
        payment = {
            'id': 'pay_test_123',
            'order_id': 'order_test_123',
            'amount': 2500,
            'currency': 'INR',
            'status': 'authorized',
            'captured': False,
        }
        with patch('donations.views._razorpay_api_request', return_value=payment):
            response = self.client.post(
                reverse('verify_razorpay_payment'),
                data=json.dumps({
                    'donation_id': donation.pk,
                    'razorpay_order_id': 'order_test_123',
                    'razorpay_payment_id': 'pay_test_123',
                    'razorpay_signature': self.payment_signature(),
                }),
                content_type='application/json',
            )

        self.assertEqual(response.status_code, 202)
        donation.refresh_from_db()
        self.assertEqual(donation.payment_status, 'pending')
        self.assertFalse(Receipt.objects.filter(donation=donation).exists())

    def test_signed_capture_webhook_completes_donation_idempotently(self):
        donation = self.create_pending_donation()
        payload = json.dumps({
            'event': 'payment.captured',
            'payload': {
                'payment': {
                    'entity': {
                        'id': 'pay_test_123',
                        'order_id': 'order_test_123',
                        'amount': 2500,
                        'currency': 'INR',
                        'status': 'captured',
                        'captured': True,
                    }
                }
            },
        }).encode()
        signature = hmac.new(
            b'test-webhook-secret', payload, hashlib.sha256
        ).hexdigest()

        for _ in range(2):
            response = self.client.post(
                reverse('razorpay_webhook'),
                data=payload,
                content_type='application/json',
                HTTP_X_RAZORPAY_SIGNATURE=signature,
            )
            self.assertEqual(response.status_code, 200)

        donation.refresh_from_db()
        self.assertEqual(donation.payment_status, 'completed')
        self.assertEqual(Receipt.objects.filter(donation=donation).count(), 1)
