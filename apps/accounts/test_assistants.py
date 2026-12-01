from copy import deepcopy
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.access import has_practice_permission
from apps.accounts.assistant_access import DEFAULT_ASSISTANT_PERMISSIONS, assistant_permission
from apps.accounts.models import UserProfile
from apps.appointments.models import Appointment
from apps.billing.models import Invoice, Payment, PracticeSubscription
from apps.clients.models import Client
from apps.portal.models import ClientIntakeAssignment, IntakePacketTemplate
from apps.practices.models import Practice, TherapistProfile


@override_settings(MFA_REQUIRED=False, EMAIL_TWO_STEP_REQUIRED=False)
class AdministrativeAssistantTests(TestCase):
    def setUp(self):
        self.practice = Practice.objects.create(name='Demo practice', subscription_required=True)
        self.other = Practice.objects.create(name='Other practice')
        self.owner = self.member('owner', 'owner')
        self.assistant = self.member('assistant', 'assistant')
        self.subscription = PracticeSubscription.objects.create(practice=self.practice, status='active')
        self.therapist = TherapistProfile.objects.create(user=self.owner, practice=self.practice,
            license_number='ASSISTANT-TEST', license_state='CA')
        self.patient = Client.objects.create(practice=self.practice, first_name='Demo', last_name='Patient',
            email='patient@example.test', phone='555-0123')
        self.foreign_patient = Client.objects.create(practice=self.other, first_name='Foreign', last_name='Hidden')
        self.session = Appointment.objects.create(practice=self.practice, client=self.patient,
            therapist=self.therapist, starts_at=timezone.now() + timedelta(days=2),
            ends_at=timezone.now() + timedelta(days=2, minutes=50), notes='SENSITIVE-APPOINTMENT-NOTE')
        self.client.force_login(self.assistant)

    def member(self, name, role):
        user = get_user_model().objects.create_user(username=name, email=f'{name}@example.test')
        UserProfile.objects.create(user=user, practice=self.practice, role=role,
            permissions=deepcopy(DEFAULT_ASSISTANT_PERMISSIONS) if role == 'assistant' else {})
        return user

    def grant_billing(self):
        profile = self.assistant.nuvia_profile
        profile.permissions['billing'] = {'view': True, 'create': True}
        profile.save()

    def test_seat_allowance_and_exclusions(self):
        self.assertEqual(self.subscription.billable_user_count(), 1)
        second = self.member('assistant2', 'assistant')
        self.assertEqual(self.subscription.billable_user_count(), 2)
        self.assertEqual(self.subscription.billable_user_count(exclude_profile_id=second.nuvia_profile.pk), 1)
        second.is_active = False
        second.save()
        self.assertEqual(self.subscription.billable_user_count(), 1)
        self.member('patient_user', 'client')
        self.member('full_admin', 'admin')
        self.assertEqual(self.subscription.billable_user_count(), 2)

    def test_workspace_projects_only_administrative_fields(self):
        template = IntakePacketTemplate.objects.create(practice=self.practice, name='SENSITIVE-TEMPLATE-TITLE')
        ClientIntakeAssignment.objects.create(practice=self.practice, client=self.patient,
            template=template, answers={'private': 'SENSITIVE-INTAKE-ANSWER'})
        Invoice.objects.create(practice=self.practice, client=self.patient, invoice_number='BILL-1',
            amount=50, notes='SENSITIVE-INVOICE-NOTE')
        response = self.client.get(reverse('assistant_workspace'))
        self.assertContains(response, 'Demo Patient')
        self.assertContains(response, 'Form completion')
        for marker in ('SENSITIVE-', 'Foreign Hidden', 'BILL-1'):
            self.assertNotContains(response, marker)
        self.assertRedirects(self.client.get(reverse('dashboard')), reverse('assistant_workspace'))

    def test_hard_boundary_even_with_forged_permissions_and_therapist_profile(self):
        profile = self.assistant.nuvia_profile
        profile.permissions = {resource: {action: True for action in ('view', 'create', 'edit', 'delete')}
            for resource in ('clinical', 'billing', 'intake', 'documents', 'clients', 'appointments')}
        profile.save()
        TherapistProfile.objects.create(user=self.assistant, practice=self.practice,
            license_number='OLD-PROFILE', license_state='CA')
        self.assertFalse(has_practice_permission(self.assistant, 'clinical', 'view'))
        self.assertFalse(assistant_permission(self.assistant, 'clinical', 'view'))
        paths = ['/admin/', '/accounts/team/', '/accounts/export/', '/accounts/contracts/',
            '/accounts/profile/', '/clients/', f'/clients/{self.patient.pk}/', '/clinical/',
            '/appointments/', '/billing/', '/settings/integrations/', f'/telehealth/{self.session.pk}/', '/portal/']
        for path in paths:
            # Only resolved routes exercise process_view; nonexistent paths remain 404.
            from django.urls import resolve, Resolver404
            try:
                resolve(path)
            except Resolver404:
                continue
            for method in ('get', 'post'):
                with self.subTest(path=path, method=method):
                    self.assertEqual(getattr(self.client, method)(path).status_code, 403)

    def test_permission_revocation_is_effective_on_direct_post(self):
        profile = self.assistant.nuvia_profile
        profile.permissions['clients'] = {'view': True, 'create': False, 'edit': False}
        profile.save()
        self.assertEqual(self.client.post(reverse('assistant_contact', args=[self.patient.pk]),
            {'first_name': 'Tampered', 'last_name': 'Patient'}).status_code, 403)
        self.assertEqual(self.client.get(reverse('assistant_payment')).status_code, 403)

    def test_contact_update_ignores_sensitive_and_role_fields(self):
        response = self.client.post(reverse('assistant_contact', args=[self.patient.pk]), {
            'first_name': 'Updated', 'last_name': 'Patient', 'email': 'new@example.test',
            'phone': '555', 'insurance_member_id': 'INJECTED', 'role': 'owner'})
        self.assertRedirects(response, reverse('assistant_workspace'))
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.first_name, 'Updated')
        self.assertEqual(self.patient.insurance_member_id, '')
        self.assistant.nuvia_profile.refresh_from_db()
        self.assertEqual(self.assistant.nuvia_profile.role, 'assistant')

    def test_cross_tenant_records_are_unavailable(self):
        self.assertEqual(self.client.get(reverse('assistant_contact', args=[self.foreign_patient.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('assistant_portal_invite', args=[self.foreign_patient.pk])).status_code, 404)
        response = self.client.post(reverse('assistant_appointment_create'), self.appointment_payload(client=self.foreign_patient.pk))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Select a valid choice')
        self.assertEqual(Appointment.objects.count(), 1)

    def appointment_payload(self, **changes):
        start = timezone.localtime(self.session.starts_at + timedelta(days=1))
        data = {'client': self.patient.pk, 'therapist': self.therapist.pk,
            'starts_at': start.strftime('%Y-%m-%dT%H:%M'),
            'ends_at': (start + timedelta(minutes=50)).strftime('%Y-%m-%dT%H:%M'),
            'session_kind': 'standard', 'appointment_type': 'in_person', 'location': 'Office'}
        data.update(changes)
        return data

    @patch('apps.accounts.assistant_views.sync_appointment_to_google')
    def test_reschedule_preserves_notes_ignores_status_and_room_injection(self, sync):
        response = self.client.get(reverse('assistant_appointment', args=[self.session.pk]))
        self.assertNotContains(response, 'SENSITIVE-APPOINTMENT-NOTE')
        response = self.client.post(reverse('assistant_appointment', args=[self.session.pk]),
            self.appointment_payload(notes='overwrite', status='completed', meeting_url='https://evil.test'))
        self.assertRedirects(response, reverse('assistant_workspace'))
        self.session.refresh_from_db()
        self.assertEqual(self.session.notes, 'SENSITIVE-APPOINTMENT-NOTE')
        self.assertEqual(self.session.status, 'scheduled')
        self.assertEqual(self.session.meeting_url, '')
        sync.assert_called_once()

    @patch('apps.accounts.assistant_views.delete_google_event_for_appointment')
    def test_cancel_retains_records(self, delete_event):
        response = self.client.post(reverse('assistant_cancel', args=[self.session.pk]))
        self.assertRedirects(response, reverse('assistant_workspace'))
        self.session.refresh_from_db()
        self.assertEqual(self.session.status, 'cancelled')
        self.assertEqual(self.session.notes, 'SENSITIVE-APPOINTMENT-NOTE')
        delete_event.assert_called_once()

    @patch('apps.accounts.assistant_views.send_account_access_email', return_value=True)
    def test_portal_invitation_creates_patient_not_staff(self, send):
        response = self.client.post(reverse('assistant_portal_invite', args=[self.patient.pk]))
        self.assertRedirects(response, reverse('assistant_workspace'))
        access = self.patient.portal_access
        self.assertEqual(access.user.nuvia_profile.role, 'client')
        self.assertFalse(access.user.is_staff)
        self.assertFalse(access.user.has_usable_password())
        send.assert_called_once()

    def test_billing_opt_in_and_locked_payment_validation(self):
        invoice = Invoice.objects.create(practice=self.practice, client=self.patient,
            invoice_number='BILL-1', amount=Decimal('50'), notes='SENSITIVE-BILLING')
        self.grant_billing()
        response = self.client.get(reverse('assistant_workspace'))
        self.assertContains(response, 'BILL-1')
        self.assertNotContains(response, 'SENSITIVE-BILLING')
        data = {'invoice': invoice.pk, 'amount': '51', 'method': 'cash',
            'paid_at': timezone.localtime().strftime('%Y-%m-%dT%H:%M')}
        response = self.client.post(reverse('assistant_payment'), data)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Payment.objects.count(), 0)
        data['amount'] = '50'
        self.assertRedirects(self.client.post(reverse('assistant_payment'), data), reverse('assistant_workspace'))
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, 'paid')

    @patch('apps.accounts.views.send_account_access_email', return_value=True)
    @patch('apps.accounts.views.sync_subscription_user_quantity', return_value=True)
    def test_owner_can_invite_without_license_and_ceiling_cannot_be_granted(self, sync, send):
        self.client.force_login(self.owner)
        response = self.client.post(reverse('team_management'), {'role': 'assistant', 'first_name': 'New',
            'last_name': 'Assistant', 'email': 'new-assistant@example.test'})
        self.assertRedirects(response, reverse('team_management'))
        new = get_user_model().objects.get(email='new-assistant@example.test')
        self.assertFalse(hasattr(new, 'therapist_profile'))
        self.assertEqual(new.nuvia_profile.role, 'assistant')
        self.assertFalse(assistant_permission(new, 'billing', 'view'))
        response = self.client.post(reverse('team_member_action', args=[new.nuvia_profile.pk]),
            {'action': 'update_permissions', 'perm_clinical_view': 'on', 'perm_documents_view': 'on',
                'perm_billing_view': 'on', 'perm_billing_create': 'on'})
        self.assertRedirects(response, reverse('team_management'))
        new.nuvia_profile.refresh_from_db()
        self.assertFalse(assistant_permission(new, 'clinical', 'view'))
        self.assertNotIn('clinical', new.nuvia_profile.permissions)
        self.assertTrue(assistant_permission(new, 'billing', 'create'))
        sync.assert_called_once()

    def test_readonly_subscription_blocks_assistant_writes(self):
        self.subscription.status = 'canceled'
        self.subscription.save()
        response = self.client.post(reverse('assistant_contact_create'), {'first_name': 'No', 'last_name': 'Write'})
        self.assertContains(response, 'Ask your practice owner', status_code=403)
        self.assertFalse(Client.objects.filter(first_name='No').exists())
        response = self.client.get(reverse('assistant_workspace'))
        self.assertContains(response, 'read-only mode')
        self.assertNotContains(response, 'New contact')

    def test_contact_form_is_csrf_protected(self):
        from django.test import Client as TestClient
        browser = TestClient(enforce_csrf_checks=True)
        browser.force_login(self.assistant)
        response = browser.post(reverse('assistant_contact_create'), {'first_name': 'No', 'last_name': 'CSRF'})
        self.assertEqual(response.status_code, 403)

    def test_owner_cannot_accidentally_enter_assistant_views(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse('assistant_workspace')).status_code, 403)

    def test_included_assistant_does_not_increase_stripe_quantity(self):
        from apps.accounts.views import sync_subscription_user_quantity
        self.subscription.stripe_subscription_id = 'sub_assistant_test'
        self.subscription.save()
        with override_settings(STRIPE_SECRET_KEY='sk_test_unit_only'):
            with patch('apps.accounts.views.stripe.Subscription.retrieve', return_value={'items': {'data': [{'id': 'si_test'}]}}), patch('apps.accounts.views.stripe.Subscription.modify') as modify:
                self.assertTrue(sync_subscription_user_quantity(self.practice))
                self.assertEqual(modify.call_args.kwargs['items'][0]['quantity'], 1)
                self.member('second_assistant', 'assistant')
                self.assertTrue(sync_subscription_user_quantity(self.practice))
                self.assertEqual(modify.call_args.kwargs['items'][0]['quantity'], 2)

    def test_private_free_offer_allows_only_the_included_assistant(self):
        from django.core.exceptions import ValidationError
        from apps.practices.early_access import assert_free_seat_available
        self.practice.free_access_kind = 'early_access'
        self.practice.free_trial_ends_at = timezone.now() + timedelta(days=30)
        self.practice.save()
        # Excluding the existing account models its own reactivation.
        assert_free_seat_available(self.practice, role='assistant', exclude_user_id=self.assistant.pk)
        with self.assertRaises(ValidationError):
            assert_free_seat_available(self.practice, role='assistant')
        with self.assertRaises(ValidationError):
            assert_free_seat_available(self.practice, role='therapist')

    def test_frame_authorization_and_audit_keep_query_and_content_private(self):
        from apps.audit.models import AuditLog
        response = self.client.get(reverse('assistant_contact', args=[self.patient.pk]),
            {'_workspace_drawer': '1'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['X-Frame-Options'], 'SAMEORIGIN')
        self.client.get(reverse('assistant_workspace'), {'q': 'PRIVATE-SEARCH'})
        event = AuditLog.objects.filter(actor=self.assistant, object_type='access.assistant_workspace').latest('pk')
        self.assertEqual(event.action, 'view')
        self.assertNotIn('PRIVATE-SEARCH', str(event.metadata))
        self.assertNotIn('SENSITIVE-', str(event.metadata))
        self.client.post(reverse('team_management'), {'role': 'owner'})
        self.assertTrue(AuditLog.objects.filter(actor=self.assistant,
            action='denied', object_type='access.team_management').exists())

    def test_contact_cannot_assign_a_foreign_therapist(self):
        user = get_user_model().objects.create_user('foreign_clinician')
        foreign = TherapistProfile.objects.create(user=user, practice=self.other,
            license_number='FOREIGN-LICENSE', license_state='TX')
        response = self.client.post(reverse('assistant_contact', args=[self.patient.pk]),
            {'first_name': 'Demo', 'last_name': 'Patient', 'primary_therapist': foreign.pk})
        self.assertContains(response, 'Select a valid choice')
        self.patient.refresh_from_db()
        self.assertIsNone(self.patient.primary_therapist)
