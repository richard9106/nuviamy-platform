from datetime import timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import UserProfile
from apps.appointments.models import Appointment, PracticeWorkingHour
from apps.billing.models import Invoice, PracticeSubscription
from apps.clients.models import Client
from apps.clinical.models import SessionNote
from apps.portal.models import ClientIntakeAssignment, IntakePacketTemplate
from apps.practices.models import Practice, TherapistProfile
from .first_session import metric
from .models import FirstSessionJourney, JourneyMetric


@override_settings(
    MFA_REQUIRED=False, MFA_PRIVILEGED_REQUIRED=False, EMAIL_TWO_STEP_REQUIRED=False
)
class FirstSessionTests(TestCase):
    def setUp(self):
        self.practice = Practice.objects.create(name="Guided practice")
        self.other = Practice.objects.create(name="Foreign practice")
        self.user = get_user_model().objects.create_user(
            "guide-owner", email="guide@example.test"
        )
        self.profile = UserProfile.objects.create(
            user=self.user, practice=self.practice, role="owner"
        )
        self.therapist = TherapistProfile.objects.create(
            user=self.user,
            practice=self.practice,
            license_number="GUIDE-001",
            license_state="CA",
        )
        self.patient = Client.objects.create(
            practice=self.practice,
            primary_therapist=self.therapist,
            first_name="Alex",
            last_name="Example",
        )
        self.state = FirstSessionJourney.objects.create(
            practice=self.practice, user=self.user, client=self.patient
        )
        self.client.force_login(self.user)

    def guide(self):
        return self.client.get(reverse("getting_started"))

    def action(self, action, **data):
        return self.client.post(
            reverse("first_session_action"), {"action": action, **data}
        )

    def confirm_setup(self):
        PracticeWorkingHour.objects.get_or_create(
            practice=self.practice,
            weekday=0,
            starts_at="09:00",
            ends_at="17:00",
            active=True,
        )
        self.state.setup_confirmed = True
        self.state.save()

    def session(self, past=False, **changes):
        start = timezone.now() + timedelta(days=-2 if past else 2)
        fields = dict(
            practice=self.practice,
            client=self.patient,
            therapist=self.therapist,
            starts_at=start,
            ends_at=start + timedelta(minutes=50),
        )
        fields.update(changes)
        return Appointment.objects.create(**fields)

    def test_dashboard_first_session_entry_is_inside_greeting_and_not_duplicated(self):
        response = self.client.get(reverse('dashboard'))
        html = response.content.decode()
        banner = html.split('data-tour-target="welcome"', 1)[1].split('</section>', 1)[0]
        self.assertIn('data-first-session-card', banner)
        self.assertIn('welcome-actions', banner)
        self.assertEqual(html.count('href="'+reverse('getting_started')+'"'), 1)
        self.assertNotIn('panel first-session-card', html)
        self.assertIn('Quick tour', banner)
        self.assertIn('tourOpenButton.hidden = true', html)

    def test_six_steps_are_split_and_get_is_read_only(self):
        before = (
            FirstSessionJourney.objects.count(),
            JourneyMetric.objects.count(),
            Client.objects.count(),
        )
        response = self.guide()
        self.assertEqual(len(response.context["steps"]), 6)
        self.assertEqual(len(response.context["preparation_steps"]), 4)
        self.assertEqual(len(response.context["followup_steps"]), 2)
        self.assertEqual(response.context["next_step"]["key"], "setup")
        self.assertContains(response, "Continue · Review your practice")
        self.assertEqual(
            before,
            (
                FirstSessionJourney.objects.count(),
                JourneyMetric.objects.count(),
                Client.objects.count(),
            ),
        )

    def test_unrelated_records_do_not_complete_the_selected_client(self):
        patient = Client.objects.create(
            practice=self.practice,
            primary_therapist=self.therapist,
            first_name="Other",
            last_name="Client",
        )
        template = IntakePacketTemplate.objects.create(
            practice=self.practice, name="Unrelated form"
        )
        ClientIntakeAssignment.objects.create(
            practice=self.practice, client=patient, template=template
        )
        self.session(client=patient, past=True)
        foreign = Client.objects.create(
            practice=self.other, first_name="Foreign", last_name="Private"
        )
        self.assertNotContains(self.guide(), "Foreign Private")
        response = self.guide()
        self.assertFalse(
            next(s for s in response.context["steps"] if s["key"] == "forms")[
                "complete"
            ]
        )
        self.assertIsNone(response.context["appointment"])
        self.assertNotEqual(response.context["client"].pk, foreign.pk)

    def test_selection_persists_across_sessions_and_foreign_ids_are_rejected(self):
        patient = Client.objects.create(
            practice=self.practice,
            primary_therapist=self.therapist,
            first_name="Selected",
            last_name="Example",
        )
        foreign = Client.objects.create(
            practice=self.other, first_name="Foreign", last_name="Private"
        )
        self.assertEqual(
            self.action("select_client", client=foreign.pk).status_code, 404
        )
        self.assertEqual(self.action("select_client", client="bad-id").status_code, 404)
        self.assertRedirects(
            self.action("select_client", client=patient.pk), reverse("getting_started")
        )
        self.client.logout()
        self.client.force_login(self.user)
        self.assertEqual(self.guide().context["client"].pk, patient.pk)

    def test_saved_foreign_pointer_is_not_replaced_with_another_chart(self):
        foreign = Client.objects.create(
            practice=self.other, first_name="Foreign", last_name="Private"
        )
        self.state.client = foreign
        self.state.save()
        response = self.guide()
        self.assertIsNone(response.context["client"])
        self.assertNotContains(response, "Foreign Private")

    def test_therapist_sees_only_assigned_clients_and_sessions(self):
        other_user = get_user_model().objects.create_user("other-clinician")
        other_therapist = TherapistProfile.objects.create(
            user=other_user,
            practice=self.practice,
            license_number="GUIDE-002",
            license_state="NY",
        )
        other_patient = Client.objects.create(
            practice=self.practice,
            primary_therapist=other_therapist,
            first_name="Not",
            last_name="My client",
        )
        self.profile.role = "therapist"
        self.profile.save()
        response = self.guide()
        self.assertNotContains(response, "Not My client")
        self.assertNotIn("invoice", [s["key"] for s in response.context["steps"]])
        self.assertEqual(
            self.action("select_client", client=other_patient.pk).status_code, 404
        )

    def test_skip_restore_and_pause_never_mutate_records_or_send_email(self):
        self.confirm_setup()
        count = (
            ClientIntakeAssignment.objects.count(),
            Appointment.objects.count(),
            Invoice.objects.count(),
        )
        self.action("skip", step="forms")
        response = self.guide()
        self.assertEqual(response.context["next_step"]["key"], "appointment")
        self.action("restore", step="forms")
        self.assertEqual(self.guide().context["next_step"]["key"], "forms")
        self.assertContains(
            self.client.get(reverse("dashboard")), "data-first-session-card"
        )
        self.action("pause")
        self.assertNotContains(
            self.client.get(reverse("dashboard")), "data-first-session-card"
        )
        self.action("resume")
        self.assertFalse(self.guide().context["hidden"])
        self.assertContains(
            self.client.get(reverse("dashboard")), "data-first-session-card"
        )
        self.assertEqual(
            count,
            (
                ClientIntakeAssignment.objects.count(),
                Appointment.objects.count(),
                Invoice.objects.count(),
            ),
        )
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(self.action("skip", step="note").status_code, 403)

    def test_future_session_waits_before_documentation_and_billing(self):
        self.confirm_setup()
        self.state.skipped = ["forms"]
        self.state.save()
        appointment = self.session()
        response = self.guide()
        self.assertTrue(response.context["prepared"])
        self.assertIsNone(response.context["next_step"])
        self.assertFalse(response.context["ended"])
        for name in ["clinical:create", "billing:invoice_create"]:
            self.assertEqual(
                self.client.get(
                    reverse(name),
                    {"appointment": appointment.pk, "_first_session": "1"},
                ).status_code,
                403,
            )
        self.assertEqual(
            self.client.get(
                reverse("clinical:create"), {"appointment": appointment.pk}
            ).status_code,
            200,
        )

    def test_note_and_invoice_must_match_same_appointment(self):
        self.confirm_setup()
        self.state.skipped = ["forms"]
        self.state.save()
        appointment = self.session(past=True)
        another = self.session(
            past=True,
            starts_at=appointment.starts_at - timedelta(days=1),
            ends_at=appointment.ends_at - timedelta(days=1),
        )
        self.state.appointment = appointment
        self.state.save()
        note = SessionNote.objects.create(
            practice=self.practice,
            client=self.patient,
            therapist=self.therapist,
            appointment=another,
            content="Fictional example only",
        )
        invoice = Invoice.objects.create(
            practice=self.practice,
            client=self.patient,
            appointment=another,
            invoice_number="OTHER-1",
            amount="95",
        )
        response = self.guide()
        self.assertEqual(response.context["next_step"]["key"], "note")
        note.appointment = appointment
        note.save()
        response = self.guide()
        self.assertEqual(response.context["next_step"]["key"], "invoice")
        invoice.appointment = appointment
        invoice.save()
        self.assertTrue(self.guide().context["finished"])
        invoice.status = "void"
        invoice.save()
        self.assertFalse(self.guide().context["finished"])

    def test_cancelled_session_does_not_count_or_get_selected(self):
        appointment = self.session(status="cancelled")
        self.assertIsNone(self.guide().context["appointment"])
        self.assertEqual(
            self.action("select_appointment", appointment=appointment.pk).status_code,
            404,
        )

    def test_explicit_session_selection_checks_client_and_clinician_scope(self):
        appointment = self.session()
        self.assertRedirects(
            self.action("select_appointment", appointment=appointment.pk),
            reverse("getting_started"),
        )
        patient = Client.objects.create(
            practice=self.practice, first_name="Different", last_name="Client"
        )
        other = self.session(client=patient)
        self.assertEqual(
            self.action("select_appointment", appointment=other.pk).status_code, 404
        )

    def test_open_counter_does_not_store_record_identifiers(self):
        self.confirm_setup()
        response = self.action("opened")
        self.assertEqual(response.status_code, 204)
        row = JourneyMetric.objects.get(event="open_forms")
        self.assertEqual(row.count, 1)
        self.assertEqual(
            {f.name for f in JourneyMetric._meta.fields},
            {"id", "day", "event", "count"},
        )
        metric("patient_email@example.test")
        self.assertFalse(JourneyMetric.objects.filter(event__contains="@").exists())

    def test_setup_timezone_validation_and_preservation_of_existing_instant(self):
        appointment = self.session()
        instant = appointment.starts_at
        self.confirm_setup()
        url = reverse("first_session_setup")
        response = self.client.post(
            url,
            {
                "name": "Guided practice",
                "email": "practice@example.test",
                "phone": "",
                "time_zone": "America/New_York",
            },
        )
        self.assertRedirects(response, reverse("getting_started"))
        self.practice.refresh_from_db()
        self.assertEqual(self.practice.time_zone, "America/New_York")
        appointment.refresh_from_db()
        self.assertEqual(appointment.starts_at, instant)
        response = self.client.post(
            url,
            {
                "name": "Guided practice",
                "email": "practice@example.test",
                "phone": "",
                "time_zone": "Bad/Zone",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.practice.refresh_from_db()
        self.assertEqual(self.practice.time_zone, "America/New_York")
        self.practice.time_zone = "Invalid/Zone"
        with self.assertRaises(ValidationError):
            self.practice.full_clean()

    def test_setup_requires_real_active_availability(self):
        PracticeWorkingHour.objects.create(
            practice=self.practice,
            weekday=0,
            starts_at="09:00",
            ends_at="17:00",
            active=False,
        )
        response = self.client.post(
            reverse("first_session_setup"),
            {"name": "Guided practice", "time_zone": "UTC"},
        )
        self.assertContains(response, "Add available hours")
        self.state.refresh_from_db()
        self.assertFalse(self.state.setup_confirmed)

    def test_demo_has_no_record_or_message_side_effects(self):
        counts = (
            Client.objects.count(),
            Appointment.objects.count(),
            SessionNote.objects.count(),
            Invoice.objects.count(),
        )
        self.assertContains(
            self.client.get(reverse("first_session_demo")), "Illustration only"
        )
        self.assertEqual(
            counts,
            (
                Client.objects.count(),
                Appointment.objects.count(),
                SessionNote.objects.count(),
                Invoice.objects.count(),
            ),
        )
        self.assertEqual(len(mail.outbox), 0)

    def test_csrf_and_subscription_guards_remain_effective(self):
        from django.test import Client as Browser

        protected = Browser(enforce_csrf_checks=True)
        protected.force_login(self.user)
        self.assertEqual(
            protected.post(
                reverse("first_session_action"), {"action": "pause"}
            ).status_code,
            403,
        )
        self.practice.subscription_required = True
        self.practice.save()
        PracticeSubscription.objects.create(practice=self.practice, status="canceled")
        self.assertEqual(self.action("pause").status_code, 302)
        self.state.refresh_from_db()
        self.assertFalse(self.state.hidden)

    @patch("apps.appointments.views.sync_appointment_to_google")
    def test_guided_appointment_is_bound_to_client_and_returns_to_guide(self, sync):
        other = Client.objects.create(
            practice=self.practice, first_name="Wrong", last_name="Client"
        )
        start = timezone.now() + timedelta(days=2)
        response = self.client.post(
            reverse("appointments:create") + "?_first_session=1",
            {
                "client": other.pk,
                "therapist": self.therapist.pk,
                "starts_at": start.strftime("%Y-%m-%dT%H:%M"),
                "ends_at": (start + timedelta(minutes=50)).strftime("%Y-%m-%dT%H:%M"),
                "session_kind": "standard",
                "appointment_type": "in_person",
                "status": "scheduled",
            },
        )
        self.assertRedirects(response, reverse("getting_started"))
        appointment = Appointment.objects.get()
        self.assertEqual(appointment.client_id, self.patient.pk)
        self.state.refresh_from_db()
        self.assertEqual(self.state.appointment_id, appointment.pk)
        self.assertTrue(sync.called)

    def test_guided_invoice_is_draft_and_linked_even_with_tampered_post(self):
        appointment = self.session(past=True)
        response = self.client.post(
            reverse("billing:invoice_create")
            + f"?_first_session=1&appointment={appointment.pk}",
            {
                "client": self.patient.pk,
                "appointment": "",
                "invoice_number": "GUIDE-INV",
                "amount": "95",
                "status": "sent",
                "billing_type": "self_pay",
                "notes": "Example only",
            },
        )
        self.assertRedirects(response, reverse("getting_started"))
        invoice = Invoice.objects.get()
        self.assertEqual(invoice.status, "draft")
        self.assertEqual(invoice.appointment_id, appointment.pk)
        self.assertIsNone(invoice.published_at)
        self.assertEqual(len(mail.outbox), 0)

    def test_guide_forms_retain_frame_boundary(self):
        response = self.client.get(
            reverse("first_session_setup"), {"_workspace_drawer": "1"}
        )
        self.assertEqual(response["X-Frame-Options"], "SAMEORIGIN")
        self.assertEqual(
            self.client.get(reverse("getting_started"), {"_workspace_drawer": "1"})[
                "X-Frame-Options"
            ],
            "DENY",
        )

    def test_timezone_middleware_restores_context_and_handles_dst(self):
        from django.test import RequestFactory
        from apps.practices.timezones import PracticeTimezoneMiddleware
        from django.http import HttpResponse

        self.practice.time_zone = "America/New_York"
        self.practice.save()
        self.user.nuvia_profile.practice = self.practice
        seen = []
        request = RequestFactory().get("/")
        request.user = self.user

        def response(req):
            seen.append(timezone.get_current_timezone_name())
            return HttpResponse("ok")

        with timezone.override(ZoneInfo("Europe/Madrid")):
            PracticeTimezoneMiddleware(response)(request)
            self.assertEqual(timezone.get_current_timezone_name(), "Europe/Madrid")
        self.assertEqual(seen, ["America/New_York"])
        from datetime import datetime

        self.assertNotEqual(
            datetime(2026, 1, 1, tzinfo=ZoneInfo(self.practice.time_zone)).utcoffset(),
            datetime(2026, 7, 1, tzinfo=ZoneInfo(self.practice.time_zone)).utcoffset(),
        )

    def test_new_client_is_captured_without_creating_a_portal_or_sending_mail(self):
        self.patient.delete()
        response = self.client.post(
            reverse("clients:create") + "?_first_session=1",
            {
                "first_name": "New",
                "last_name": "Example",
                "primary_therapist": self.therapist.pk,
                "status": "active",
                "billing_type": "self_pay",
                "email": "new@example.test",
            },
        )
        self.assertRedirects(response, reverse("getting_started"))
        self.state.refresh_from_db()
        self.assertEqual(self.state.client.first_name, "New")
        from apps.portal.models import ClientPortalAccess

        self.assertEqual(ClientPortalAccess.objects.count(), 0)
        self.assertEqual(len(mail.outbox), 0)

    def test_note_capture_returns_to_same_session_without_signing(self):
        appointment = self.session(past=True)
        response = self.client.post(
            reverse("clinical:create")
            + f"?_first_session=1&appointment={appointment.pk}",
            {
                "client": self.patient.pk,
                "therapist": self.therapist.pk,
                "appointment": appointment.pk,
                "note_type": "progress_note",
                "content": "Fictional session documentation for a test.",
            },
        )
        self.assertRedirects(response, reverse("getting_started"))
        note = SessionNote.objects.get()
        self.assertEqual(note.appointment_id, appointment.pk)
        self.assertFalse(note.is_locked)
        self.assertFalse(hasattr(note, "signature"))
        self.assertEqual(len(mail.outbox), 0)

    def test_forms_review_is_still_required_and_returns_to_guide(self):
        template = IntakePacketTemplate.objects.create(
            practice=self.practice, name="Demo intake", questions=["Example question"]
        )
        url = (
            reverse("clients:share_forms", args=[self.patient.pk]) + "?_first_session=1"
        )
        response = self.client.post(
            url, {"templates": [template.pk], "action": "review"}
        )
        self.assertEqual(ClientIntakeAssignment.objects.count(), 0)
        self.assertEqual(len(mail.outbox), 0)
        self.assertContains(response, "Review before sending")
        token = response.context["share_token"]
        self.assertEqual(
            self.client.post(url, {"action": "send", "share_token": token}).status_code,
            302,
        )
        self.assertEqual(ClientIntakeAssignment.objects.count(), 0)
        response = self.client.post(
            url, {"action": "send", "share_token": token, "confirm": "on"}
        )
        self.assertRedirects(response, reverse("getting_started"))
        self.assertEqual(
            ClientIntakeAssignment.objects.filter(client=self.patient).count(), 1
        )
        self.assertEqual(len(mail.outbox), 0)

    def test_portal_setup_pending_is_not_reported_as_ready(self):
        from apps.portal.models import ClientPortalAccess

        user = get_user_model().objects.create_user("guide-portal", password=None)
        ClientPortalAccess.objects.create(
            practice=self.practice, client=self.patient, user=user
        )
        response = self.guide()
        self.assertFalse(response.context["portal_ready"])
        self.assertContains(response, "Account setup pending")

    def test_clinical_content_never_appears_in_progress_or_metrics(self):
        appointment = self.session(past=True)
        SessionNote.objects.create(
            practice=self.practice,
            client=self.patient,
            therapist=self.therapist,
            appointment=appointment,
            content="PRIVATE-CLINICAL-MARKER",
        )
        response = self.guide()
        self.assertNotContains(response, "PRIVATE-CLINICAL-MARKER")
        self.assertFalse(
            JourneyMetric.objects.filter(event__contains="PRIVATE").exists()
        )
