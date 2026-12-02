from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from apps.accounts.models import UserProfile
from apps.clients.models import Client
from apps.practices.models import Practice, TherapistProfile


@override_settings(MFA_REQUIRED=False, MFA_PRIVILEGED_REQUIRED=False, EMAIL_TWO_STEP_REQUIRED=False)
class GettingStartedTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('setup-owner', email='setup@example.test')
        self.practice = Practice.objects.create(name='Setup practice')
        UserProfile.objects.create(user=self.user, practice=self.practice, role='owner')
        self.therapist = TherapistProfile.objects.create(user=self.user, practice=self.practice, license_number='SETUP001', license_state='CA')
        self.client.force_login(self.user)

    def test_progress_only_uses_this_practice_and_updates_automatically(self):
        other = Practice.objects.create(name='Foreign')
        Client.objects.create(practice=other, first_name='Foreign', last_name='Client')
        r = self.client.get(reverse('getting_started'))
        self.assertEqual(len(r.context['steps']), 6)
        self.assertEqual(r.context['completed'], 0)
        Client.objects.create(practice=self.practice, first_name='Alex', last_name='Example', primary_therapist=self.therapist)
        r = self.client.get(reverse('getting_started'))
        self.assertEqual(r.context['completed'], 1)
        self.assertContains(r, 'Import contacts')

    def test_role_permissions_hide_restricted_actions(self):
        p = self.user.nuvia_profile
        p.role = 'therapist'
        p.permissions = {'tasks': {'view': True}}
        p.save()
        r = self.client.get(reverse('getting_started'))
        self.assertEqual(r.context['steps'], [])
        self.assertNotContains(r, 'Import contacts')

    def test_welcome_request_prefills_existing_protected_support_form(self):
        r = self.client.get(reverse('support_contact') + '?intent=welcome')
        self.assertEqual(r.context['form'].initial['topic'], 'setup')
        self.assertIn('Time zone', r.context['form'].initial['message'])
        self.assertTrue(r.context['form'].fields['email'].disabled)

    def test_marketing_shows_real_offer_boundaries_and_new_photos(self):
        self.client.logout()
        r = self.client.get(reverse('home'))
        self.assertContains(r, '/static/marketing/therapy-session-welcome')
        self.assertContains(r, '/static/marketing/therapists-collaborating')
        self.assertContains(r, '20-minute setup call')
        self.assertContains(r, 'payment processing fees are separate')
