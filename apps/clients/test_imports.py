import json

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from apps.accounts.models import UserProfile
from apps.audit.models import AuditLog
from apps.practices.models import Practice
from apps.practices.fields import get_fernet
from .models import Client

KEY = 'MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA='


@override_settings(FIELD_ENCRYPTION_KEY=KEY, MFA_REQUIRED=False, MFA_PRIVILEGED_REQUIRED=False,
                   EMAIL_TWO_STEP_REQUIRED=False, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class ContactImportTests(TestCase):
    def setUp(self):
        self.practice = Practice.objects.create(name='Import practice')
        self.user = get_user_model().objects.create_user('import-owner', email='owner@example.test')
        UserProfile.objects.create(user=self.user, practice=self.practice, role='owner')
        self.client.force_login(self.user)
        self.url = reverse('clients:import')

    def preview(self, text='first_name,last_name,email,phone\nAlex,Morgan,alex@example.test,123\n'):
        return self.client.post(self.url, {'file': SimpleUploadedFile('contacts.csv', text.encode())})

    def test_preview_confirmation_duplicate_replay_and_no_delivery(self):
        response = self.preview()
        self.assertEqual(Client.objects.count(), 0)
        self.assertEqual(response.context['new_count'], 1)
        self.assertIn('no-store', response['Cache-Control'])
        token = response.context['preview_token']
        self.assertNotIn('alex@example.test', token)
        for _ in range(2):
            response = self.client.post(self.url, {'action': 'confirm', 'preview_token': token})
            self.assertRedirects(response, reverse('clients:list'))
        record = Client.objects.get()
        self.assertEqual(record.practice, self.practice)
        self.assertFalse(record.email_reminders_allowed)
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(AuditLog.objects.filter(object_type='clients.Client', metadata__event='contact_csv_import').count(), 1)

    def test_duplicates_within_file_and_existing_name_or_email_are_skipped(self):
        Client.objects.create(practice=self.practice, first_name='Alex', last_name='Morgan', email='old@example.test')
        r = self.preview('first_name,last_name,email\nalex,morgan,new@example.test\nOther,Name,old@example.test\nNew,Person,new2@example.test\nNEW,PERSON,new3@example.test\n')
        self.assertEqual(r.context['duplicate_count'], 3)
        self.client.post(self.url, {'action': 'confirm', 'preview_token': r.context['preview_token']})
        self.assertEqual(Client.objects.count(), 2)
        self.assertEqual(Client.objects.get(first_name='Alex').email, 'old@example.test')

    def test_duplicates_are_rechecked_on_confirmation(self):
        r = self.preview()
        Client.objects.create(practice=self.practice, first_name='Alex', last_name='Morgan')
        self.client.post(self.url, {'action': 'confirm', 'preview_token': r.context['preview_token']})
        self.assertEqual(Client.objects.count(), 1)

    def test_foreign_practice_records_do_not_affect_preview_and_tokens_are_bound(self):
        other = Practice.objects.create(name='Other')
        Client.objects.create(practice=other, first_name='Alex', last_name='Morgan')
        r = self.preview()
        self.assertEqual(r.context['new_count'], 1)
        token = r.context['preview_token']
        user = get_user_model().objects.create_user('other-owner')
        UserProfile.objects.create(user=user, practice=other, role='owner')
        self.client.force_login(user)
        r = self.client.post(self.url, {'action': 'confirm', 'preview_token': token})
        self.assertContains(r, 'invalid or expired')
        self.assertEqual(Client.objects.count(), 1)

    def test_tampered_expired_and_missing_previews_do_not_create_records(self):
        r = self.preview()
        token = r.context['preview_token']
        expired = get_fernet().encrypt_at_time(get_fernet().decrypt(token.encode()), 1).decode()
        for invalid in [token + 'tampered', expired, '']:
            with self.subTest(token=invalid[:8]):
                r = self.client.post(self.url, {'action': 'confirm', 'preview_token': invalid})
                self.assertContains(r, 'invalid or expired')
        self.assertFalse(Client.objects.exists())

    def test_invalid_file_is_atomic_and_unknown_columns_are_rejected(self):
        for text in ['first_name,last_name,email\nAlex,Morgan,alex@example.test\nInvalid,,bad-email\n',
                     'first_name,last_name,clinical_note\nAlex,Morgan,Secret\n',
                     'first_name,first_name,last_name\nAlex,Other,Morgan\n',
                     'first_name,last_name\nAlex,Morgan,extra\n']:
            self.assertContains(self.preview(text), 'errorlist')
        self.assertFalse(Client.objects.exists())

    def test_limits_and_unavailable_encryption(self):
        r = self.preview('first_name,last_name\n' + 'Alex,Morgan\n' * 501)
        self.assertContains(r, '500 contacts')
        r = self.client.post(self.url, {'file': SimpleUploadedFile('large.csv', b'a' * (512 * 1024 + 1))})
        self.assertContains(r, '512 KB')
        with override_settings(FIELD_ENCRYPTION_KEY=''):
            self.assertContains(self.preview(), 'temporarily unavailable')
        self.assertFalse(Client.objects.exists())

    def test_permissions_and_csrf_are_required(self):
        profile = self.user.nuvia_profile
        profile.role = 'therapist'
        profile.permissions = {'clients': {'view': True, 'create': False}}
        profile.save()
        self.assertEqual(self.preview().status_code, 302)
        from django.test import Client as HttpClient
        csrf = HttpClient(enforce_csrf_checks=True)
        csrf.force_login(self.user)
        self.assertEqual(csrf.post(self.url, {'action': 'confirm'}).status_code, 403)
        self.assertFalse(Client.objects.exists())

    def test_expired_subscription_blocks_preview_and_confirmation(self):
        from unittest.mock import patch
        with patch('apps.billing.access.subscription_access', return_value={'mode': 'readonly'}):
            r = self.preview()
            self.assertRedirects(r, reverse('billing:subscription_access'))
        self.assertFalse(Client.objects.exists())

    def test_sample_and_html_escaping(self):
        r = self.client.get(self.url + '?sample=1')
        self.assertEqual(r['Content-Type'], 'text/csv')
        r = self.preview('first_name,last_name\n<script>alert(1)</script>,Example\n')
        self.assertContains(r, '&lt;script&gt;')
        self.assertNotContains(r, '<script>alert(1)</script>')
