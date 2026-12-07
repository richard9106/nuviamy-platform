from django import forms
from django.conf import settings
from django.test import Client, SimpleTestCase
from django.urls import reverse
from django.utils import translation

from .localized_forms import InterfaceFormMixin


class InterfaceLanguageTests(SimpleTestCase):
    def test_english_is_default_even_with_spanish_browser(self):
        response = self.client.get(reverse('login'), HTTP_ACCEPT_LANGUAGE='es-ES,es;q=0.9')
        self.assertContains(response, 'lang="en-us"')
        self.assertContains(response, 'Sign in | NuviaMy')
        self.assertEqual(response.headers['Content-Language'], 'en-us')

    def test_language_selection_persists_and_renders_spanish(self):
        response = self.client.post(reverse('set_language'), {'language': 'es', 'next': reverse('login')})
        self.assertRedirects(response, reverse('login'), fetch_redirect_response=False)
        cookie = response.cookies[settings.LANGUAGE_COOKIE_NAME]
        self.assertEqual(cookie.value, 'es')
        self.assertTrue(cookie['httponly'])
        self.assertEqual(cookie['samesite'], 'Lax')
        response = self.client.get(reverse('login'))
        self.assertContains(response, 'lang="es"')
        self.assertContains(response, 'Iniciar sesión | NuviaMy')
        self.assertContains(response, 'Contraseña')
        self.assertIn('Cookie', response.headers['Vary'])
        self.client.post(reverse('set_language'), {'language': 'en-us', 'next': reverse('login')})
        self.assertContains(self.client.get(reverse('login')), 'Sign in | NuviaMy')

    def test_invalid_language_and_external_redirect_are_not_accepted(self):
        response = self.client.post(reverse('set_language'), {'language': 'xx', 'next': 'https://example.com/steal'})
        self.assertNotIn(settings.LANGUAGE_COOKIE_NAME, response.cookies)
        self.assertEqual(response['Location'], '/')
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = 'xx'
        self.assertEqual(self.client.get(reverse('login'))['Content-Language'], 'en-us')
        response = self.client.post(reverse('set_language'), {'language': 'fr', 'return_to': '//example.com/'})
        self.assertNotIn(settings.LANGUAGE_COOKIE_NAME, response.cookies)
        self.assertEqual(response['Location'], '/')

    def test_language_change_requires_csrf(self):
        response = Client(enforce_csrf_checks=True).post(reverse('set_language'), {'language': 'es'})
        self.assertEqual(response.status_code, 403)

    def test_js_catalog_follows_the_selected_language(self):
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = 'es'
        response = self.client.get(reverse('javascript_catalog'))
        self.assertContains(response, 'Paso %(step)s de %(total)s')

    def test_translated_form_label_does_not_translate_entered_values(self):
        class ExampleForm(InterfaceFormMixin, forms.Form):
            first_name = forms.CharField()
        with translation.override('es'):
            form = ExampleForm({'first_name': 'Appointments'})
            self.assertEqual(form['first_name'].label, 'Nombre')
            self.assertTrue(form.is_valid())
            self.assertEqual(form.cleaned_data['first_name'], 'Appointments')

    def test_contract_offer_is_independent_of_interface_language(self):
        from .standard_agreements import offer_digest
        with translation.override('en-us'):
            expected = offer_digest()
        with translation.override('es'):
            self.assertEqual(offer_digest(), expected)

    def test_authored_question_is_not_translated_as_an_interface_label(self):
        from types import SimpleNamespace
        from apps.portal.forms import ClientIntakeResponseForm
        assignment = SimpleNamespace(packet_questions=['Appointments'], answers={})
        with translation.override('es'):
            form = ClientIntakeResponseForm({'question_0': 'Practice'}, assignment=assignment)
            self.assertEqual(form['question_0'].label, 'Appointments')
            self.assertTrue(form.is_valid(), form.errors)
            self.assertEqual(form.prepared_answers()['question_0']['answer'], 'Practice')

    def test_display_locale_keeps_protocol_values_neutral(self):
        from datetime import datetime
        from decimal import Decimal
        from django.template import Context, Template
        from apps.billing.templatetags.money import regional_date, regional_time
        with translation.override('es'):
            rendered = Template('<input value="{{ amount|unlocalize }}"><script>{% localize off %}const amount = {{ amount }};{% endlocalize %}</script>').render(Context({'amount': Decimal('120.50')}))
            self.assertIn('value="120.50"', rendered)
            self.assertIn('const amount = 120.50;', rendered)
            self.assertEqual(regional_date(datetime(2026, 12, 3)), '03/12/2026')
            self.assertEqual(regional_time(datetime(2026, 12, 3, 15, 30)), '15:30')

    def test_spanish_date_controls_render_and_accept_iso_values(self):
        from datetime import date, datetime
        class ExampleForm(InterfaceFormMixin, forms.Form):
            day = forms.DateField(widget=forms.DateInput(attrs={'type': 'date'}))
            starts = forms.DateTimeField(widget=forms.DateTimeInput(attrs={'type': 'datetime-local'}))
        with translation.override('es'):
            form = ExampleForm(initial={'day': date(2026, 12, 3), 'starts': datetime(2026, 12, 3, 15, 30)})
            self.assertIn('value="2026-12-03"', str(form['day']))
            self.assertIn('value="2026-12-03T15:30"', str(form['starts']))
            bound = ExampleForm({'day': '2026-12-03', 'starts': '2026-12-03T15:30'})
            self.assertTrue(bound.is_valid(), bound.errors)


    def test_video_offer_digest_is_independent_of_interface_language(self):
        from apps.telehealth.activation import offer, digest
        with translation.override('en-us'):
            expected = digest(offer())
        with translation.override('es'):
            self.assertEqual(digest(offer()), expected)

    def test_language_selection_does_not_change_registration_country_or_currency(self):
        from apps.accounts.forms import PracticeSignupForm
        with translation.override('es'):
            form = PracticeSignupForm()
            self.assertNotIn('country_code', form.fields)
            self.assertNotIn('billing_currency', form.fields)
        from apps.billing.templatetags.money import money
        with translation.override('es'):
            self.assertTrue(money('39.00', 'USD'))
            self.assertNotIn('€', money('39.00', 'USD'))


from django.test import TestCase, override_settings


@override_settings(MFA_REQUIRED=False)
class SpanishWorkspaceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from django.contrib.auth import get_user_model
        from apps.accounts.models import UserProfile
        from apps.practices.models import Practice, TherapistProfile
        from apps.clients.models import Client as Patient
        cls.owner = get_user_model().objects.create_user(username='language-owner', first_name='Demo')
        cls.practice = Practice.objects.create(name='Language Test Practice')
        clinician = TherapistProfile.objects.create(user=cls.owner, practice=cls.practice,
            license_number='LANG-TEST', license_state='CA')
        UserProfile.objects.create(user=cls.owner, practice=cls.practice, role='owner')
        cls.patient = Patient.objects.create(practice=cls.practice, primary_therapist=clinician,
            first_name='Appointments', last_name='Fictional')

    def test_spanish_workspace_and_drawers_keep_authored_names(self):
        self.client.force_login(self.owner)
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = 'es'
        pages = ['dashboard', 'profile_settings', 'getting_started', 'appointments:list',
                 'appointments:create', 'clients:list', 'clients:create', 'billing:list']
        for name in pages:
            with self.subTest(page=name):
                response = self.client.get(reverse(name))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers['Content-Language'], 'es')
        response = self.client.get(reverse('clients:detail', args=[self.patient.pk]))
        self.assertContains(response, 'Appointments Fictional')
        self.assertEqual(response.headers['Content-Language'], 'es')

    def test_language_cookie_does_not_authorize_anonymous_patient_access(self):
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = 'es'
        response = self.client.get(reverse('clients:detail', args=[self.patient.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('login'), response.url)


    def test_public_home_translates_headline_and_uses_automatic_flag_selector(self):
        import re
        for language, first, second in [
            ('en-us', 'More time for care.', 'Less time on admin.'),
            ('es', 'Más tiempo para tus clientes.', 'Menos tareas administrativas.'),
        ]:
            with self.subTest(language=language):
                self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = language
                response = self.client.get(reverse('home'))
                self.assertContains(response, first)
                self.assertContains(response, second)
                html = response.content.decode()
                headline = re.search(r'<h1>(.*?)</h1>', html, re.S).group(1)
                self.assertNotIn(r'\n', headline)
                selector = re.search(r'<form class="language-switcher".*?</form>', html, re.S).group(0)
                self.assertIn('🇺🇸 English', selector)
                self.assertIn('🇪🇸 Español', selector)
                self.assertNotIn('<button', selector)
                self.assertIn('language-switcher.', html)
