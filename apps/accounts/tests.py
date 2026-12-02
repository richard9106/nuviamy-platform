from apps.accounts.standard_agreements import offer_digest
from unittest.mock import patch
from io import BytesIO
from zipfile import ZipFile

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import UserProfile
from apps.billing.models import PracticeSubscription
from apps.practices.models import ExternalIntegration, Practice, TherapistProfile


class UserProfileModelTests(TestCase):
    def test_therapist_profile_must_match_same_practice(self):
        practice = Practice.objects.create(name="NuviaMy Wellness")
        other_practice = Practice.objects.create(name="Other Clinic")
        user = get_user_model().objects.create_user(username="drsmith")
        TherapistProfile.objects.create(
            user=user,
            practice=practice,
            license_number="ABC123",
            license_state="CA",
        )
        profile = UserProfile(user=user, practice=other_practice, role=UserProfile.Role.THERAPIST)

        with self.assertRaisesMessage(ValidationError, "same practice"):
            profile.full_clean()

    def test_admin_role_can_be_assigned_to_practice(self):
        practice = Practice.objects.create(name="NuviaMy Wellness")
        user = get_user_model().objects.create_user(username="practiceadmin")
        profile = UserProfile(user=user, practice=practice, role=UserProfile.Role.ADMIN)

        profile.full_clean()
        self.assertEqual(str(profile), "practiceadmin - Practice Admin")

    def test_subscription_counts_active_internal_users_for_billing(self):
        practice = Practice.objects.create(name="NuviaMy Wellness")
        owner = get_user_model().objects.create_user(username="owner")
        owner_profile = UserProfile.objects.create(user=owner, practice=practice, role=UserProfile.Role.OWNER)
        subscription = PracticeSubscription.objects.create(
            practice=practice,
            plan=PracticeSubscription.Plan.SOLO,
            billing_period=PracticeSubscription.BillingPeriod.MONTHLY,
            status=PracticeSubscription.Status.ACTIVE,
        )
        existing_admin = get_user_model().objects.create_user(username="existing-admin")
        UserProfile.objects.create(user=existing_admin, practice=practice, role=UserProfile.Role.ADMIN)
        admin = get_user_model().objects.create_user(username="admin")
        admin_profile = UserProfile(user=admin, practice=practice, role=UserProfile.Role.ADMIN)

        owner_profile.full_clean()
        admin_profile.full_clean()
        self.assertEqual(subscription.internal_user_count, 2)
        self.assertIsNone(subscription.internal_user_slots_remaining)
        self.assertTrue(subscription.can_add_internal_user())

    def test_client_profile_does_not_count_against_subscription_plan_limit(self):
        practice = Practice.objects.create(name="NuviaMy Wellness")
        owner = get_user_model().objects.create_user(username="owner")
        UserProfile.objects.create(user=owner, practice=practice, role=UserProfile.Role.OWNER)
        subscription = PracticeSubscription.objects.create(
            practice=practice,
            plan=PracticeSubscription.Plan.SOLO,
            billing_period=PracticeSubscription.BillingPeriod.MONTHLY,
            status=PracticeSubscription.Status.ACTIVE,
        )
        client_user = get_user_model().objects.create_user(username="client")
        client_profile = UserProfile(user=client_user, practice=practice, role=UserProfile.Role.CLIENT)

        client_profile.full_clean()
        self.assertEqual(subscription.internal_user_count, 1)


@override_settings(MFA_REQUIRED=False)
class PracticeSignupViewTests(TestCase):
    def valid_payload(self, **overrides):
        data = {
            "practice_name": "NuviaMy Wellness",
            "accept_terms": True, "legal_name": "Test legal practice", "registered_address": "Test street, CA, USA", "representative_title": "Owner", "agreement_digest": offer_digest(),
            "practice_type": Practice.PracticeType.SOLO,
            "practice_email": "hello@nuviamy.test",
            "practice_phone": "555-0100",
            "first_name": "Jane",
            "last_name": "Smith",
            "email": "drsmith@example.com",
            "password1": "StrongPass123!",
            "password2": "StrongPass123!",
            "license_number": "ABC123",
            "license_state": "CA",
            "specialty": "Trauma-informed care",
        }
        data.update(overrides)
        return data

    def test_signup_page_loads(self):
        response = self.client.get(reverse("signup"), {"plan": "group", "period": "yearly"})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Create your practice workspace")
        self.assertContains(response, "Free access — no payment commitment")
        self.assertContains(response, "30-day free trial")
        self.assertContains(response, "Back to home")
        self.assertNotContains(response, "Username")

    def test_signup_groups_fields_into_four_progressive_steps(self):
        from django.templatetags.static import static
        response = self.client.get(reverse("signup"))
        self.assertContains(response, 'data-signup-step=', count=4)
        self.assertContains(response, 'data-signup-next hidden')
        self.assertContains(response, 'data-signup-submit>')
        self.assertContains(response, static('signup.js'))
        self.assertContains(response, 'name="agreement_digest"')
        self.assertContains(response, 'name="accept_terms"')
        self.assertNotContains(response, '<section class="signup-step" hidden')

    def test_signup_rejected_fields_remain_available_for_step_error_recovery(self):
        response = self.client.post(reverse("signup"), data=self.valid_payload(
            email="invalid-email", license_number="", accept_terms=False))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Passwords must be entered again')
        self.assertContains(response, 'value="NuviaMy Wellness"')
        self.assertNotContains(response, 'value="StrongPass123!"')
        self.assertEqual(get_user_model().objects.filter(email="invalid-email").count(), 0)

    def test_signup_creates_practice_user_therapist_and_owner_profile(self):
        response = self.client.post(reverse("signup"), data=self.valid_payload(plan="group", period="yearly"))

        self.assertRedirects(response, reverse("dashboard"), fetch_redirect_response=False)
        user = get_user_model().objects.get(email="drsmith@example.com")
        practice = Practice.objects.get(name="NuviaMy Wellness")
        therapist = TherapistProfile.objects.get(user=user)
        profile = UserProfile.objects.get(user=user)
        self.assertEqual(therapist.practice, practice)
        self.assertEqual(profile.practice, practice)
        self.assertEqual(profile.role, UserProfile.Role.OWNER)
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.id)

    @override_settings(SIGNUP_NOTIFICATION_EMAIL="operator@example.com")
    def test_successful_signup_sends_one_operator_notification_after_commit(self):
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            response = self.client.post(reverse("signup"), data=self.valid_payload())
            self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(callbacks), 1)
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, ["operator@example.com"])
        self.assertIn("Jane Smith", message.body)
        self.assertIn("drsmith@example.com", message.body)
        self.assertIn("NuviaMy Wellness", message.body)
        self.assertNotIn("StrongPass123!", message.body)

    def test_invalid_signup_does_not_send_notification(self):
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            self.client.post(reverse("signup"), data=self.valid_payload(accept_terms=False))
        self.assertEqual(len(callbacks), 0)
        self.assertEqual(len(mail.outbox), 0)

    @override_settings(SIGNUP_NOTIFICATION_EMAIL="operator@example.com")
    @patch("apps.accounts.notifications.send_mail", side_effect=OSError("SMTP unavailable"))
    def test_notification_failure_does_not_break_signup(self, send):
        with self.assertLogs("apps.accounts.notifications", level="ERROR"):
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(reverse("signup"), data=self.valid_payload())
        self.assertEqual(response.status_code, 302)
        self.assertTrue(get_user_model().objects.filter(email="drsmith@example.com").exists())
        send.assert_called_once()

    @override_settings(SIGNUP_NOTIFICATION_EMAIL="")
    def test_signup_alert_can_be_disabled(self):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("signup"), data=self.valid_payload())
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(mail.outbox), 0)

    def test_signup_rejects_duplicate_email(self):
        get_user_model().objects.create_user(username="drsmith", email="drsmith@example.com")

        response = self.client.post(reverse("signup"), data=self.valid_payload())

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "A user with this email already exists")

    def test_signup_generates_unique_internal_username_from_email(self):
        get_user_model().objects.create_user(username="drsmith")

        response = self.client.post(reverse("signup"), data=self.valid_payload())

        self.assertRedirects(response, reverse("dashboard"), fetch_redirect_response=False)
        user = get_user_model().objects.get(email="drsmith@example.com")
        self.assertEqual(user.username, "drsmith-2")

    def test_signup_rejects_license_duplicate_in_same_state(self):
        practice = Practice.objects.create(name="Existing Practice")
        user = get_user_model().objects.create_user(username="existing")
        TherapistProfile.objects.create(
            user=user,
            practice=practice,
            license_number="ABC123",
            license_state="CA",
        )

        response = self.client.post(reverse("signup"), data=self.valid_payload())

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "A therapist profile with this license already exists")


@override_settings(MFA_REQUIRED=False)
class ProfileSettingsViewTests(TestCase):
    def create_practice_user(self):
        user = get_user_model().objects.create_user(
            username="drsmith",
            email="drsmith@example.com",
            password="StrongPass123!",
            first_name="Jane",
            last_name="Smith",
        )
        practice = Practice.objects.create(name="NuviaMy Wellness")
        TherapistProfile.objects.create(user=user, practice=practice, license_number="ABC123", license_state="CA")
        UserProfile.objects.create(user=user, practice=practice, role=UserProfile.Role.OWNER)
        return user, practice

    def test_profile_settings_requires_login(self):
        response = self.client.get(reverse("profile_settings"))

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, f"{reverse('login')}?next={reverse('profile_settings')}")

    def test_profile_settings_can_edit_login_details_without_changing_integrations(self):
        user, practice = self.create_practice_user()
        practice.stripe_connect_account_id = "acct_practice"
        practice.save(update_fields=["stripe_connect_account_id"])
        PracticeSubscription.objects.create(
            practice=practice,
            plan=PracticeSubscription.Plan.SOLO,
            billing_period=PracticeSubscription.BillingPeriod.MONTHLY,
            status="active",
            stripe_customer_id="cus_test",
            stripe_subscription_id="sub_test",
        )

        self.client.force_login(user)
        response = self.client.post(reverse("profile_settings"), {
            "first_name": "Janet",
            "last_name": "Smith",
            "email": "janet@example.com",
            "phone": "555-0199",
        })

        self.assertRedirects(response, reverse("profile_settings"))
        user.refresh_from_db()
        practice.refresh_from_db()
        self.assertEqual(user.email, "janet@example.com")
        self.assertEqual(user.nuvia_profile.phone, "555-0199")
        self.assertEqual(practice.stripe_connect_account_id, "acct_practice")
        self.assertEqual(practice.subscription.stripe_customer_id, "cus_test")

    def test_profile_settings_shows_subscription(self):
        user, practice = self.create_practice_user()
        PracticeSubscription.objects.create(
            practice=practice,
            plan=PracticeSubscription.Plan.GROUP,
            billing_period=PracticeSubscription.BillingPeriod.YEARLY,
            status="trialing",
            stripe_customer_id="cus_test",
            stripe_subscription_id="sub_test",
        )

        self.client.force_login(user)
        response = self.client.get(reverse("profile_settings"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Profile settings")
        self.assertContains(response, "Per-user subscription")
        self.assertContains(response, "Yearly billing")
        self.assertContains(response, "1 active user")
        self.assertContains(response, "Billing period")
        self.assertContains(response, "Change billing period")
        self.assertContains(response, 'id="plan-change-modal"')
        self.assertContains(response, 'data-plan-change-form')
        self.assertContains(response, "Monthly")
        self.assertContains(response, "Annual")
        self.assertContains(response, reverse("billing:change_plan", args=["group", "yearly"]))
        self.assertNotContains(response, "cus_test")
        self.assertNotContains(response, "sub_test")
        self.assertContains(response, reverse("billing:customer_portal"))
        self.assertContains(response, "Manage billing in Stripe")

    def test_owner_can_export_practice_data(self):
        user, practice = self.create_practice_user()

        self.client.force_login(user)
        response = self.client.post(reverse('practice_data_export'), {'scope': 'all'})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/zip')
        with ZipFile(BytesIO(response.content)) as archive:
            self.assertIn('practice-data.json', archive.namelist())
        self.assertTrue(practice.audit_logs.filter(action='export').exists())

    def test_owner_can_choose_pdf_excel_and_svg_export_formats(self):
        _user, _practice = self.create_practice_user()
        self.client.force_login(_user)

        for export_format, content_type in [('pdf', 'application/pdf'), ('xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'), ('svg', 'image/svg+xml')]:
            with self.subTest(export_format=export_format):
                response = self.client.post(reverse('practice_data_export'), {'scope': 'all', 'format': export_format})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response['Content-Type'], content_type)

    def test_dashboard_profile_menu_links_to_profile_settings(self):
        user, _practice = self.create_practice_user()

        self.client.force_login(user)
        response = self.client.get(reverse("dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reverse("profile_settings"))
        self.assertContains(response, 'class="mobile-account-menu"')

    @override_settings(STRIPE_SECRET_KEY="stripe-secret-placeholder")
    @patch("apps.accounts.views.stripe.Invoice.list")
    def test_profile_settings_shows_stripe_subscription_invoices(self, mock_invoice_list):
        user, practice = self.create_practice_user()
        PracticeSubscription.objects.create(
            practice=practice,
            plan=PracticeSubscription.Plan.GROUP,
            billing_period=PracticeSubscription.BillingPeriod.MONTHLY,
            status="active",
            stripe_customer_id="cus_test",
            stripe_subscription_id="sub_test",
        )
        mock_invoice_list.return_value = {
            "data": [{
                "id": "in_123",
                "number": "NUVIA-001",
                "status": "paid",
                "currency": "usd",
                "amount_paid": 7900,
                "created": 1704067200,
                "hosted_invoice_url": "https://invoice.stripe.test/view",
                "invoice_pdf": "https://invoice.stripe.test/pdf",
            }]
        }

        self.client.force_login(user)
        response = self.client.get(reverse("profile_settings"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "NuviaMy invoices")
        self.assertContains(response, "NUVIA-001")
        self.assertContains(response, "USD 79.00")
        self.assertContains(response, "https://invoice.stripe.test/view")
        self.assertContains(response, "https://invoice.stripe.test/pdf")
        mock_invoice_list.assert_called_once_with(customer="cus_test", limit=10)


@override_settings(MFA_REQUIRED=False)
class TeamManagementViewTests(TestCase):
    def create_practice_user(self, role=UserProfile.Role.OWNER, plan=PracticeSubscription.Plan.GROUP):
        user = get_user_model().objects.create_user(
            username="owner",
            email="owner@example.com",
            password="StrongPass123!",
            first_name="Jane",
            last_name="Smith",
        )
        practice = Practice.objects.create(name="NuviaMy Wellness")
        TherapistProfile.objects.create(user=user, practice=practice, license_number="OWNER123", license_state="CA")
        UserProfile.objects.create(user=user, practice=practice, role=role)
        PracticeSubscription.objects.create(
            practice=practice,
            plan=plan,
            billing_period=PracticeSubscription.BillingPeriod.MONTHLY,
            status=PracticeSubscription.Status.ACTIVE,
        )
        return user, practice

    def team_payload(self, **overrides):
        data = {
            "role": UserProfile.Role.THERAPIST,
            "first_name": "Laura",
            "last_name": "Jones",
            "email": "laura@example.com",
            "phone": "555-0101",
            "license_number": "THER123",
            "license_state": "CA",
            "specialty": "Anxiety care",
        }
        data.update(overrides)
        return data

    def test_team_management_requires_login(self):
        response = self.client.get(reverse("team_management"))

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, f"{reverse('login')}?next={reverse('team_management')}")

    def test_owner_can_view_team_management(self):
        user, _practice = self.create_practice_user()

        self.client.force_login(user)
        response = self.client.get(reverse("team_management"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Team management")
        self.assertContains(response, "1 active user")
        self.assertContains(response, "Per-user billing")
        self.assertContains(response, "Add team member")
        self.assertContains(response, "owner@example.com")
        self.assertContains(response, "one-time link")

    def test_owner_can_invite_therapist_without_a_shared_password(self):
        user, practice = self.create_practice_user()

        self.client.force_login(user)
        response = self.client.post(reverse("team_management"), self.team_payload(), follow=True)

        self.assertEqual(response.status_code, 200)
        member = get_user_model().objects.get(email="laura@example.com")
        profile = member.nuvia_profile
        therapist = member.therapist_profile
        self.assertEqual(profile.practice, practice)
        self.assertEqual(profile.role, UserProfile.Role.THERAPIST)
        self.assertFalse(profile.must_change_password)
        self.assertEqual(therapist.practice, practice)
        self.assertNotContains(response, "Temporary password:")
        self.assertContains(response, "Laura Jones")

    def test_owner_can_create_admin_without_license(self):
        user, practice = self.create_practice_user()

        self.client.force_login(user)
        response = self.client.post(reverse("team_management"), self.team_payload(
            role=UserProfile.Role.ADMIN,
            email="admin@example.com",
            license_number="",
            license_state="",
        ))

        self.assertRedirects(response, reverse("team_management"))
        admin = get_user_model().objects.get(email="admin@example.com")
        self.assertEqual(admin.nuvia_profile.practice, practice)
        self.assertEqual(admin.nuvia_profile.role, UserProfile.Role.ADMIN)
        self.assertFalse(hasattr(admin, "therapist_profile"))

    def test_legacy_custom_password_payload_cannot_set_team_credentials(self):
        user, _practice = self.create_practice_user()

        self.client.force_login(user)
        response = self.client.post(reverse("team_management"), self.team_payload(
            role=UserProfile.Role.ADMIN,
            email="admin-custom@example.com",
            license_number="",
            license_state="",
            password_mode="custom",
            password="CustomStrongPass123!",
            send_invitation_email="",
        ))

        self.assertRedirects(response, reverse("team_management"))
        admin = get_user_model().objects.get(email="admin-custom@example.com")
        self.assertFalse(admin.has_usable_password())
        self.assertFalse(admin.nuvia_profile.must_change_password)

    @patch("apps.accounts.invitations.send_mail", return_value=1)
    def test_owner_emails_setup_link(self, mock_send_mail):
        user, _practice = self.create_practice_user()

        self.client.force_login(user)
        response = self.client.post(reverse("team_management"), self.team_payload(send_invitation_email="on"), follow=True)

        self.assertRedirects(response, reverse("team_management"))
        mock_send_mail.assert_called_once()
        email_args = mock_send_mail.call_args.args
        self.assertEqual(email_args[3], ["laura@example.com"])
        self.assertIn("/accounts/invitations/", email_args[1])
        self.assertNotIn("Temporary password:", email_args[1])
        self.assertContains(response, "Invitation sent to")

    @patch("apps.accounts.invitations.send_mail", return_value=1)
    def test_invitation_uses_transactional_mail_even_with_google_connected(self, send):
        user, practice = self.create_practice_user()
        ExternalIntegration.objects.create(practice=practice, provider='google', status='connected', send_email_enabled=True)
        self.client.force_login(user)
        response = self.client.post(reverse('team_management'), self.team_payload(), follow=True)
        self.assertEqual(response.status_code, 200)
        send.assert_called_once()

    @patch("apps.accounts.invitations.send_mail", return_value=0)
    def test_email_failure_never_exposes_password_or_invitation_link(self, mock_send_mail):
        user, _practice = self.create_practice_user()

        self.client.force_login(user)
        response = self.client.post(reverse("team_management"), self.team_payload(send_invitation_email="on"), follow=True)

        self.assertRedirects(response, reverse("team_management"))
        mock_send_mail.assert_called_once()
        self.assertContains(response, "email could not be sent")
        self.assertNotContains(response, "Temporary password:")

    def test_team_management_allows_adding_beyond_old_plan_limit(self):
        user, practice = self.create_practice_user(plan=PracticeSubscription.Plan.SOLO)
        existing_member = get_user_model().objects.create_user(username="existing-member")
        UserProfile.objects.create(user=existing_member, practice=practice, role=UserProfile.Role.ADMIN)

        self.client.force_login(user)
        response = self.client.post(reverse("team_management"), self.team_payload())

        self.assertRedirects(response, reverse("team_management"))
        self.assertTrue(get_user_model().objects.filter(email="laura@example.com").exists())

    @override_settings(STRIPE_SECRET_KEY="stripe-secret-placeholder")
    @patch("apps.accounts.views.stripe.Subscription.modify")
    @patch("apps.accounts.views.stripe.Subscription.retrieve")
    def test_team_member_creation_syncs_stripe_user_quantity(self, mock_retrieve, mock_modify):
        user, practice = self.create_practice_user()
        subscription = practice.subscription
        subscription.stripe_subscription_id = "sub_123"
        subscription.save(update_fields=["stripe_subscription_id"])
        mock_retrieve.return_value = {"items": {"data": [{"id": "si_123"}]}}

        self.client.force_login(user)
        response = self.client.post(reverse("team_management"), self.team_payload())

        self.assertRedirects(response, reverse("team_management"))
        mock_modify.assert_called_once_with(
            "sub_123",
            items=[{"id": "si_123", "quantity": 2}],
            proration_behavior="create_prorations",
            metadata={"practice_id": str(practice.pk), "quantity": "2"},
        )

    def test_therapist_cannot_manage_team(self):
        user, _practice = self.create_practice_user(role=UserProfile.Role.THERAPIST)

        self.client.force_login(user)
        response = self.client.get(reverse("team_management"), follow=True)

        self.assertRedirects(response, reverse("dashboard"))
        self.assertContains(response, "Team management is reserved")

    def test_therapist_direct_permission_url_returns_to_safe_page(self):
        user, _practice = self.create_practice_user(role=UserProfile.Role.THERAPIST)
        user.nuvia_profile.permissions = {'billing': {'view': False}}
        user.nuvia_profile.save(update_fields=['permissions'])

        self.client.force_login(user)
        response = self.client.get(reverse('billing:list'), follow=True)

        self.assertRedirects(response, reverse('dashboard'))
        self.assertContains(response, 'safe page')

    def test_navigation_hides_resources_without_view_permission(self):
        user, _practice = self.create_practice_user(role=UserProfile.Role.THERAPIST)
        user.nuvia_profile.permissions = {
            'clients': {'view': True},
            'billing': {'view': False},
        }
        user.nuvia_profile.save(update_fields=['permissions'])

        self.client.force_login(user)
        response = self.client.get(reverse('dashboard'))

        self.assertContains(response, 'Clients')
        self.assertNotContains(response, 'href="/billing/"')

    def test_client_user_is_redirected_away_from_team_management(self):
        _owner, practice = self.create_practice_user()
        client_user = get_user_model().objects.create_user(username="client", password="StrongPass123!")
        UserProfile.objects.create(user=client_user, practice=practice, role=UserProfile.Role.CLIENT)

        self.client.force_login(client_user)
        response = self.client.get(reverse("team_management"))

        self.assertRedirects(response, reverse("portal:dashboard"), fetch_redirect_response=False)

    def test_internal_user_temp_password_change_redirects_to_dashboard(self):
        user, practice = self.create_practice_user()
        admin = get_user_model().objects.create_user(username="admin", password="TempPass123!")
        UserProfile.objects.create(
            user=admin,
            practice=practice,
            role=UserProfile.Role.ADMIN,
            must_change_password=True,
        )

        self.client.force_login(admin)
        response = self.client.post(reverse("force_password_change"), {
            "new_password1": "NewStrongPass123!",
            "new_password2": "NewStrongPass123!",
        })

        self.assertRedirects(response, reverse("dashboard"))

    def test_owner_can_deactivate_and_reactivate_team_member(self):
        owner, practice = self.create_practice_user()
        member = get_user_model().objects.create_user(username="member", email="member@example.com")
        member_profile = UserProfile.objects.create(user=member, practice=practice, role=UserProfile.Role.ADMIN)

        self.client.force_login(owner)
        response = self.client.post(reverse("team_member_action", args=[member_profile.pk]), {"action": "deactivate"})

        self.assertRedirects(response, reverse("team_management"))
        member.refresh_from_db()
        self.assertFalse(member.is_active)

        response = self.client.post(reverse("team_member_action", args=[member_profile.pk]), {"action": "reactivate"})

        self.assertRedirects(response, reverse("team_management"))
        member.refresh_from_db()
        self.assertTrue(member.is_active)

    def test_last_active_owner_cannot_be_deactivated(self):
        owner, practice = self.create_practice_user()
        owner_profile = owner.nuvia_profile

        self.client.force_login(owner)
        response = self.client.post(reverse("team_member_action", args=[owner_profile.pk]), {"action": "deactivate"}, follow=True)

        self.assertRedirects(response, reverse("team_management"))
        owner.refresh_from_db()
        self.assertTrue(owner.is_active)
        self.assertContains(response, "at least one active owner")

    @patch("apps.accounts.views.send_account_access_email", return_value=True)
    def test_resend_invitation_cannot_replace_an_activated_users_password(self, mock_send_invitation):
        owner, practice = self.create_practice_user()
        member = get_user_model().objects.create_user(username="member", email="member@example.com", password="OldPass123!")
        member_profile = UserProfile.objects.create(user=member, practice=practice, role=UserProfile.Role.ADMIN, must_change_password=False)

        self.client.force_login(owner)
        response = self.client.post(reverse("team_member_action", args=[member_profile.pk]), {"action": "resend_invitation"})

        self.assertRedirects(response, reverse("team_management"))
        member.refresh_from_db()
        member_profile.refresh_from_db()
        self.assertFalse(member_profile.must_change_password)
        self.assertTrue(member.check_password("OldPass123!"))
        mock_send_invitation.assert_not_called()

    def test_owner_can_delete_deactivated_team_member(self):
        owner, practice = self.create_practice_user()
        member = get_user_model().objects.create_user(username="delete-me", email="delete@example.com", is_active=False)
        member_profile = UserProfile.objects.create(user=member, practice=practice, role=UserProfile.Role.ADMIN)

        self.client.force_login(owner)
        response = self.client.post(reverse("team_member_action", args=[member_profile.pk]), {"action": "delete"})

        self.assertRedirects(response, reverse("team_management"))
        self.assertFalse(get_user_model().objects.filter(pk=member.pk).exists())

    def test_owner_can_update_therapist_permissions(self):
        owner, practice = self.create_practice_user()
        therapist_user = get_user_model().objects.create_user(username='therapist', email='therapist@example.com')
        therapist_profile = UserProfile.objects.create(
            user=therapist_user,
            practice=practice,
            role=UserProfile.Role.THERAPIST,
            permissions={'billing': {'view': False, 'create': False, 'edit': False, 'delete': False}},
        )

        self.client.force_login(owner)
        response = self.client.post(reverse('team_member_action', args=[therapist_profile.pk]), {
            'action': 'update_permissions',
            'perm_billing_view': 'on',
            'perm_clients_view': 'on',
            'perm_clients_create': 'on',
        })

        self.assertRedirects(response, reverse('team_management'))
        therapist_profile.refresh_from_db()
        self.assertTrue(therapist_profile.permissions['billing']['view'])
        self.assertFalse(therapist_profile.permissions['billing']['create'])


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class PasswordResetTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(
            username="drsmith",
            email="drsmith@example.com",
            password="OldStrongPass123!",
        )

    def test_login_links_to_password_reset(self):
        response = self.client.get(reverse("login"))

        self.assertContains(response, reverse("password_reset"))

    def test_existing_email_receives_reset_link(self):
        response = self.client.post(reverse("password_reset"), {"email": "drsmith@example.com"})

        self.assertRedirects(response, reverse("password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("/password-reset/", mail.outbox[0].body)
        self.assertIn("Reset your NuviaMy password", mail.outbox[0].subject)

    def test_unknown_email_does_not_reveal_account(self):
        response = self.client.post(reverse("password_reset"), {"email": "unknown@example.com"})

        self.assertRedirects(response, reverse("password_reset_done"))
        self.assertEqual(len(mail.outbox), 0)

    def test_reset_link_changes_password(self):
        self.client.post(reverse("password_reset"), {"email": "drsmith@example.com"})
        reset_email = mail.outbox[0].body
        path = reset_email.split("http://testserver", 1)[1].split()[0]
        response = self.client.get(path)
        self.assertEqual(response.status_code, 302)
        path = response.url
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Set new password")

        response = self.client.post(path, {
            "new_password1": "NewStrongPass123!",
            "new_password2": "NewStrongPass123!",
        })

        self.assertRedirects(response, reverse("password_reset_complete"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("NewStrongPass123!"))

    def test_password_reset_is_rate_limited(self):
        cache.clear()
        for _ in range(5):
            response = self.client.post(reverse("password_reset"), {"email": "unknown@example.com"})
            self.assertEqual(response.status_code, 302)

        response = self.client.post(reverse("password_reset"), {"email": "unknown@example.com"})

        self.assertEqual(response.status_code, 429)
        self.assertEqual(len(mail.outbox), 0)


class LoginRateLimitTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_login_is_rate_limited(self):
        for _ in range(10):
            response = self.client.post(reverse("login"), {"username": "unknown@example.com", "password": "wrong"})
            self.assertEqual(response.status_code, 200)

        response = self.client.post(reverse("login"), {"username": "unknown@example.com", "password": "wrong"})

        self.assertEqual(response.status_code, 429)
