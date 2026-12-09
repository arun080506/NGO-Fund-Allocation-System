from django.contrib.auth import authenticate, get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import NGORegistration


class NGOStaffRegistrationTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_user(
            username='adminuser',
            password='testpass123',
            role='admin',
        )

    def test_staff_registration_requires_admin(self):
        response = self.client.get(reverse('ngo_staff_register'))
        self.assertEqual(response.status_code, 302)

        donor = get_user_model().objects.create_user(
            username='donoruser',
            password='testpass123',
            role='donor',
        )
        self.client.force_login(donor)
        response = self.client.get(reverse('ngo_staff_register'))
        self.assertEqual(response.status_code, 403)

    def test_admin_can_create_staff_account(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse('ngo_staff_register'), {
            'username': 'newmanager',
            'email': 'manager@example.com',
            'first_name': 'New',
            'last_name': 'Manager',
            'phone': '1234567890',
            'organization': 'Hope Foundation',
            'role': 'project_manager',
            'password1': 'SafePassword123!',
            'password2': 'SafePassword123!',
        })

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], reverse('ngo_staff_register'))
        created_user = get_user_model().objects.get(username='newmanager')
        self.assertEqual(created_user.role, 'project_manager')
        self.assertEqual(created_user.organization, 'Hope Foundation')
        self.assertTrue(created_user.check_password('SafePassword123!'))


class NGORegistrationApplicationTests(TestCase):
    def setUp(self):
        self.registration_data = {
            'username': 'newngo',
            'organization': 'Community Hope',
            'first_name': 'Nora',
            'last_name': 'Applicant',
            'email': 'nora@example.com',
            'phone': '1234567890',
            'password1': 'NGO-Account!2026',
            'password2': 'NGO-Account!2026',
        }

    def submit_application(self):
        response = self.client.post(reverse('ngo_register'), self.registration_data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], reverse('ngo_registration_submitted'))
        return NGORegistration.objects.get(user__username='newngo')

    def test_application_creates_inactive_project_manager_account(self):
        application = self.submit_application()
        applicant = application.user

        self.assertEqual(application.status, 'pending')
        self.assertFalse(applicant.is_active)
        self.assertEqual(applicant.role, 'project_manager')
        self.assertEqual(applicant.organization, 'Community Hope')
        self.assertTrue(applicant.check_password('NGO-Account!2026'))

        self.assertIsNone(authenticate(
            username='newngo',
            password='NGO-Account!2026',
        ))

    def test_admin_can_approve_application_and_activate_account(self):
        application = self.submit_application()
        admin = get_user_model().objects.create_superuser(
            username='siteadmin',
            email='admin@example.com',
            password='AdminPassword123!',
            role='admin',
        )
        self.client.force_login(admin)

        response = self.client.post(
            reverse('admin:accounts_ngoregistration_changelist'),
            {
                'action': 'approve_ngo_registrations',
                '_selected_action': [str(application.pk)],
            },
        )

        self.assertEqual(response.status_code, 302)
        application.refresh_from_db()
        application.user.refresh_from_db()
        self.assertEqual(application.status, 'approved')
        self.assertEqual(application.reviewed_by, admin)
        self.assertIsNotNone(application.reviewed_at)
        self.assertTrue(application.user.is_active)
        self.assertTrue(application.user.is_verified)

        self.assertIsNotNone(authenticate(
            username='newngo',
            password='NGO-Account!2026',
        ))


class ProductionBrandingTests(TestCase):
    def test_public_homepage_uses_configured_organization_name(self):
        from django.test import override_settings

        with override_settings(NGO_NAME='Community Aid Network'):
            response = self.client.get('/')

        self.assertContains(
            response,
            '<h1 class="display-4 fw-bold mb-3">Community Aid Network</h1>',
            html=True,
        )
