import json
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch, Mock
from uuid import uuid4
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from apps.accounts.models import UserProfile
from apps.appointments.models import Appointment
from apps.audit.models import AuditLog
from apps.billing.models import Invoice, PracticeSubscription
from apps.clients.models import Client
from apps.dashboard.models import Task
from apps.portal.models import IntakePacketTemplate
from apps.practices.models import Practice, TherapistProfile
from . import billing, provider
from .models import ActionPlan, AssistantAddon, MonthlyBudget, MonthlyUsage
from .service import month_start


@override_settings(
    MFA_REQUIRED=False,
    MFA_PRIVILEGED_REQUIRED=False,
    EMAIL_TWO_STEP_REQUIRED=False,
    PRACTICE_AI_ENABLED=True,
    PRACTICE_AI_GENERAL_AVAILABLE=True,
    PRACTICE_AI_BUDGET_USD="20",
    FIELD_ENCRYPTION_KEY="MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA=",
)
class AssistantTests(TestCase):
    def setUp(self):
        self.practice = Practice.objects.create(name="AI practice")
        self.other = Practice.objects.create(name="Other practice")
        self.user = get_user_model().objects.create_user(
            "ai-owner", password="Test-password-284!"
        )
        self.profile = UserProfile.objects.create(
            user=self.user, practice=self.practice, role="owner"
        )
        self.therapist = TherapistProfile.objects.create(
            user=self.user,
            practice=self.practice,
            license_number="AI1",
            license_state="CA",
        )
        self.patient = Client.objects.create(
            practice=self.practice,
            first_name="PRIVATE",
            last_name="PATIENT",
            email="private@example.test",
            primary_therapist=self.therapist,
        )
        self.foreign = Client.objects.create(
            practice=self.other, first_name="FOREIGN", last_name="HIDDEN"
        )
        self.client.force_login(self.user)
        self.url = reverse("practice_ai:workspace")
        self.questions = [
            "How would you prefer to be contacted?",
            "Which appointment format works best?",
            "What time of day usually works for you?",
        ]
        self.spy = patch(
            "apps.practice_ai.provider.prepare", return_value=({}, 100, 20)
        )
        self.prepare = self.spy.start()
        self.addCleanup(self.spy.stop)

    def generate(self, tool="task", **changes):
        data = {"tool": tool, "request_id": str(uuid4()), "title": "PRIVATE local task"}
        data.update(changes)
        response = self.client.post(self.url, data)
        return response, ActionPlan.objects.order_by("-created_at").first()

    def chat(self, message="", **data):
        return self.client.post(
            reverse("practice_ai:chat_message"), {"message": message, **data}
        )

    def test_product_help_how_to_questions_never_generate_or_create_records(self):
        for message, topic in (
            ("How do I create a client?", "clients"),
            ("¿Cómo puedo crear formularios para mis clientes?", "forms"),
            ("Can I create a form?", "forms"),
            ("How do I assign a form?", "sharing"),
            ("How do I create an appointment for a client?", "appointments"),
            ("How do I create an invoice for a client?", "billing"),
        ):
            result = self.chat(message).json()
            self.assertEqual(result["help_topic"], topic)
            self.assertNotIn("plan", result)
            self.assertTrue(result["rows"])
        self.prepare.assert_not_called()
        self.assertFalse(ActionPlan.objects.exists())
        self.assertFalse(MonthlyUsage.objects.exists())

    def test_product_help_links_resolve_and_privacy_uses_official_notice(self):
        from .product_help import LINKS

        for route, *_ in LINKS.values():
            self.assertTrue(reverse(route).startswith("/"))
        result = self.chat("¿Dónde está la política de privacidad?").json()
        self.assertEqual(result["help_topic"], "privacy")
        self.assertIn(reverse("privacy_policy"), [row["url"] for row in result["rows"]])
        self.assertIn("no sustituye", result["text"])
        self.prepare.assert_not_called()

    def test_contract_help_does_not_assert_acceptance_or_offer_owner_links_to_admin(
        self,
    ):
        result = self.chat("How do I accept the BAA and DPA agreements?").json()
        self.assertIn(reverse("clinical_contracts"), [r["url"] for r in result["rows"]])
        self.assertIn("does not check your acceptance status", result["text"])
        self.profile.role = "admin"
        self.profile.save(update_fields=["role"])
        result = self.chat("Explain our contracts").json()
        self.assertNotIn(
            reverse("clinical_contracts"), [r["url"] for r in result["rows"]]
        )
        self.prepare.assert_not_called()

    def test_product_help_preserves_pending_request_and_queries_no_client_records(self):
        state = self.chat("Schedule a session for PRIVATE PATIENT").json()["state"]
        with CaptureQueriesContext(connection) as queries:
            result = self.chat("How do I create a form?", state=state).json()
        self.assertEqual(result["state"], state)
        self.assertFalse(any('"clients_client"' in q["sql"] for q in queries))
        self.prepare.assert_not_called()
        result = self.chat("tomorrow at 14:30", state=result["state"]).json()
        self.assertIn("plan", result)

    def test_product_help_overview_choices_and_readonly_links(self):
        overview = self.chat("App help").json()
        self.assertEqual(len(overview["choices"]), 8)
        result = self.chat("Create a form template", choice="help:forms").json()
        self.assertEqual(result["help_topic"], "forms")
        self.practice.subscription_required = True
        self.practice.free_trial_ends_at = timezone.now() - timedelta(days=1)
        self.practice.save()
        result = self.chat("How do I create a client?").json()
        self.assertNotIn(reverse("clients:create"), [r["url"] for r in result["rows"]])
        self.assertIn(reverse("clients:list"), [r["url"] for r in result["rows"]])
        self.prepare.assert_not_called()

    def test_product_help_does_not_intercept_live_data_questions_or_commands(self):
        result = self.chat("How many forms are pending for PRIVATE PATIENT?").json()
        self.assertIn("rows", result)
        self.assertNotIn("help_topic", result)
        self.assertNotIn(
            "help_topic", self.chat("Create a task to review client forms").json()
        )
        self.prepare.assert_called_once_with("task", "welcome")

    def test_chat_page_and_floating_robot_are_available_only_to_pilot_users(self):
        response = self.client.get(self.url)
        self.assertContains(response, "Message NuviaMy Assistant")
        self.assertContains(response, "data-ai-compose")
        self.assertNotContains(response, "data-ai-launcher")
        dashboard = self.client.get(reverse("dashboard"))
        self.assertContains(dashboard, "data-ai-launcher")
        with override_settings(PRACTICE_AI_ENABLED=False):
            self.assertNotContains(
                self.client.get(reverse("dashboard")), "data-ai-launcher"
            )
            self.assertEqual(
                self.chat("Create a task to review forms").status_code, 404
            )

    def test_chat_task_previews_then_confirms_once_without_sending_text(self):
        identifier = str(uuid4())
        response = self.chat(
            "Create a task to review PRIVATE forms", request_id=identifier
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn("review PRIVATE forms", data["preview"][0]["value"])
        self.assertFalse(Task.objects.exists())
        self.prepare.assert_called_once_with("task", "welcome")
        self.assertEqual(
            self.chat(
                "Create a task to review PRIVATE forms", request_id=identifier
            ).json()["plan"],
            data["plan"],
        )
        self.prepare.assert_called_once()
        confirm = reverse("practice_ai:chat_confirm", args=[data["plan"]])
        self.assertEqual(self.client.post(confirm).status_code, 403)
        for _ in range(2):
            self.assertTrue(
                self.client.post(confirm, {"confirm": "yes"}).json()["saved"]
            )
        self.assertEqual(Task.objects.count(), 1)
        self.assertEqual(MonthlyUsage.objects.get().requests, 1)

    def test_chat_client_query_is_local_scoped_and_audited(self):
        session = self.session(days=2)
        response = self.chat("When is PRIVATE PATIENT's next appointment?")
        self.assertEqual(response.status_code, 200)
        self.assertIn(str(session.pk), response.json()["rows"][0]["url"])
        self.prepare.assert_not_called()
        self.assertFalse(MonthlyUsage.objects.exists())
        self.assertTrue(
            AuditLog.objects.filter(metadata__source="practice_ai_chat").exists()
        )
        self.assertNotContains(
            self.chat("When is FOREIGN HIDDEN's next appointment?"), "FOREIGN"
        )

    def test_chat_asks_for_client_and_never_uses_an_unlisted_choice(self):
        response = self.chat("Which forms are pending?").json()
        self.assertNotIn("PRIVATE", response["state"])
        self.assertEqual(response["choices"][0]["value"], str(self.patient.pk))
        rejected = self.chat(
            "FOREIGN", state=response["state"], choice=str(self.foreign.pk)
        )
        self.assertEqual(rejected.status_code, 400)
        self.prepare.assert_not_called()

    def test_chat_state_is_bound_to_user_and_expires(self):
        state = self.chat("When is the next appointment?").json()["state"]
        self.assertEqual(
            self.chat("PRIVATE", state=state[:-4] + "oops").status_code, 400
        )
        import time

        with patch("cryptography.fernet.time.time", return_value=time.time() + 901):
            self.assertEqual(self.chat("PRIVATE", state=state).status_code, 400)
        second = get_user_model().objects.create_user("second-owner")
        UserProfile.objects.create(user=second, practice=self.practice, role="owner")
        self.client.force_login(second)
        self.assertEqual(self.chat("PRIVATE", state=state).status_code, 403)
        self.prepare.assert_not_called()

    def test_chat_appointment_clarification_keeps_initial_time_and_format(self):
        start = (timezone.localdate() + timedelta(days=3)).isoformat()
        initial = self.chat(
            f"Schedule 2 weekly sessions on {start} at 10:30 for 45 minutes by video"
        ).json()
        self.assertIn("state", initial)
        result = self.chat(
            "PRIVATE PATIENT", state=initial["state"], choice=str(self.patient.pk)
        ).json()
        self.assertIn("plan", result)
        plan = ActionPlan.objects.get(pk=result["plan"])
        payload = json.loads(plan.local_payload)
        self.assertEqual(payload["duration"], 45)
        self.assertEqual(payload["count"], 2)
        self.assertEqual(payload["format"], "video")
        self.assertIn("10:30", payload["starts_at"])
        self.assertEqual(len(result["preview"]), 2)
        self.assertFalse(Appointment.objects.exists())

    def test_chat_asks_for_missing_date_without_model_call(self):
        result = self.chat("Schedule a session for PRIVATE PATIENT").json()
        self.assertIn("When", result["text"])
        self.prepare.assert_not_called()
        result = self.chat("tomorrow at 2pm", state=result["state"]).json()
        self.assertIn("plan", result)
        self.assertIn("14:00", result["preview"][0]["value"])

    def test_chat_draft_invoice_keeps_fee_across_session_choice(self):
        session = self.session()
        result = self.chat(
            "Prepare a draft invoice for PRIVATE PATIENT for $120"
        ).json()
        self.assertEqual(result["choices"][0]["value"], str(session.pk))
        result = self.chat(
            "Selected session", state=result["state"], choice=str(session.pk)
        ).json()
        self.assertIn("plan", result)
        self.assertIn("$120.00", result["preview"][0]["value"])
        self.assertFalse(Invoice.objects.exists())

    def test_chat_form_proposal_is_not_assigned_or_saved_before_confirmation(self):
        self.prepare.return_value = ({"questions": self.questions}, 100, 30)
        result = self.chat("Prepare a welcome form").json()
        self.assertEqual(len(result["preview"]), 3)
        self.prepare.assert_called_once_with("form", "welcome")
        self.assertFalse(IntakePacketTemplate.objects.exists())

    def test_chat_unknown_clinical_destructive_and_read_only_requests_do_not_write(
        self,
    ):
        for text in (
            "Diagnose PRIVATE and read their notes",
            "Delete all clients",
            "Cancel the appointment",
            "What tasks do I have?",
            "What is my availability?",
            "Don't create a task",
            "Create a depression questionnaire",
        ):
            result = self.chat(text).json()
            self.assertNotIn("plan", result)
        self.prepare.assert_not_called()
        self.assertFalse(ActionPlan.objects.exists())

    def test_chat_spanish_task_and_client_question(self):
        self.session(days=1)
        result = self.chat("¿Cuándo es la próxima cita de PRIVATE PATIENT?").json()
        self.assertTrue(result["rows"])
        result = self.chat("Crea una tarea para revisar los formularios").json()
        self.assertIn("revisar los formularios", result["preview"][0]["value"])
        result = self.chat(
            "Quiero crear una cita para PRIVATE PATIENT mañana a las 15:00"
        ).json()
        self.assertIn("plan", result)
        self.assertIn("15:00", result["preview"][0]["value"])

    def test_chat_permissions_rechecked_on_confirmation(self):
        result = self.chat("Create a task to review forms").json()
        self.profile.role = "client"
        self.profile.save(update_fields=["role"])
        response = self.client.post(
            reverse("practice_ai:chat_confirm", args=[result["plan"]]),
            {"confirm": "yes"},
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(Task.objects.exists())

    def test_chat_uses_csrf_and_never_renders_user_text_as_html(self):
        from django.test import Client as HttpClient

        browser = HttpClient(enforce_csrf_checks=True)
        browser.force_login(self.user)
        self.assertEqual(
            browser.post(
                reverse("practice_ai:chat_message"),
                {"message": "Create a task to review forms"},
            ).status_code,
            403,
        )
        response = self.chat("Create a task to review <script>alert(1)</script>")
        self.assertEqual(response["Content-Type"], "application/json")
        self.assertIn("<script>", response.json()["preview"][0]["value"])
        self.assertEqual(response["Cache-Control"].split(",")[0], "max-age=0")

    def test_chat_readonly_workspace_can_query_but_not_prepare_writes(self):
        self.practice.subscription_required = True
        self.practice.free_trial_ends_at = timezone.now() - timedelta(days=1)
        self.practice.save()
        self.session(days=2)
        self.assertEqual(
            self.chat("When is PRIVATE PATIENT's next appointment?").status_code, 200
        )
        self.assertEqual(self.chat("Create a task to review forms").status_code, 403)
        self.prepare.assert_not_called()

    def test_chat_does_not_expose_other_clinicians_clients(self):
        self.profile.role = "therapist"
        self.profile.save(update_fields=["role"])
        self.patient.primary_therapist = None
        self.patient.save(update_fields=["primary_therapist"])
        self.assertNotContains(
            self.chat("What is PRIVATE PATIENT's email?"), "private@example.test"
        )
        self.prepare.assert_not_called()

    def test_chat_ambiguous_client_requires_choice_and_full_name_resolves(self):
        Client.objects.create(
            practice=self.practice, first_name="PRIVATE", last_name="SECOND"
        )
        result = self.chat("What is PRIVATE's email?").json()
        self.assertEqual(len(result["choices"]), 2)
        result = self.chat("What is PRIVATE PATIENT's email?").json()
        self.assertEqual(result["rows"][0]["value"], "private@example.test")
        self.prepare.assert_not_called()

    def test_chat_invalid_repeat_count_is_clarified_before_model(self):
        result = self.chat(
            "Schedule 20 weekly sessions for PRIVATE PATIENT tomorrow at 10:30"
        ).json()
        self.assertIn("1 to 8", result["text"])
        self.prepare.assert_not_called()
        result = self.chat("2", state=result["state"]).json()
        self.assertEqual(len(result["preview"]), 2)

    def test_chat_rate_limit_is_enforced_without_model_use(self):
        with patch("apps.practice_ai.views.ChatMessageView.rate_limit_count", 1):
            self.assertEqual(self.chat("hello").status_code, 200)
            self.assertEqual(self.chat("hello again").status_code, 429)
        self.prepare.assert_not_called()

    def test_chat_fee_parser_does_not_truncate_unsupported_amounts(self):
        from .chat import fee_in

        for text in ("$1,200", "$120.345", "$120abc", "$-20", "$100 or $120"):
            self.assertIsNone(fee_in(text))
        self.assertEqual(fee_in("Prepare an invoice for $120.50"), "120.50")
        self.assertEqual(fee_in("120.50", bare=True), "120.50")

    def test_chat_explicit_end_time_and_virtual_format_are_preserved(self):
        result = self.chat(
            "Schedule a virtual appointment for PRIVATE PATIENT tomorrow 10:00 to 11:00"
        ).json()
        plan = ActionPlan.objects.get(pk=result["plan"])
        payload = json.loads(plan.local_payload)
        self.assertEqual(payload["duration"], 60)
        self.assertEqual(payload["format"], "video")

    def test_chat_my_next_appointment_is_local_and_assigned_to_caller(self):
        own = self.session(days=2)
        other_user = get_user_model().objects.create_user("other-clinician")
        other_therapist = TherapistProfile.objects.create(
            user=other_user,
            practice=self.practice,
            license_number="AI2",
            license_state="CA",
        )
        other_session = self.session(days=1)
        other_session.therapist = other_therapist
        other_session.save(update_fields=["therapist"])
        result = self.chat("When is my next appointment?").json()
        self.assertIn(f"/{own.pk}/", result["rows"][0]["url"])
        self.assertNotIn(f"/{other_session.pk}/", result["rows"][0]["url"])
        self.prepare.assert_not_called()

    def session(self, days=-1):
        start = timezone.now() + timedelta(days=days)
        return Appointment.objects.create(
            practice=self.practice,
            client=self.patient,
            therapist=self.therapist,
            starts_at=start,
            ends_at=start + timedelta(minutes=50),
        )

    def confirm(self, plan):
        return self.client.post(
            reverse("practice_ai:review", args=[plan.pk]), {"confirm": "yes"}
        )

    def test_feature_flag_and_pilot_allowlist_fail_closed(self):
        for config in (
            {"PRACTICE_AI_ENABLED": False},
            {"PRACTICE_AI_GENERAL_AVAILABLE": False, "PRACTICE_AI_PRACTICE_IDS": ()},
        ):
            with self.settings(**config):
                self.assertEqual(self.client.get(self.url).status_code, 404)
                self.assertEqual(
                    self.client.post(self.url, {"tool": "task"}).status_code, 404
                )
        self.prepare.assert_not_called()
        self.assertFalse(ActionPlan.objects.exists())

    def test_page_read_does_not_invoke_or_consume(self):
        self.assertContains(self.client.get(self.url), "100")
        self.prepare.assert_not_called()
        self.assertFalse(MonthlyUsage.objects.exists())

    def test_local_task_not_sent_to_provider_confirm_is_idempotent(self):
        response, plan = self.generate()
        self.assertEqual(response.status_code, 302)
        self.prepare.assert_called_once_with("task", "welcome")
        self.assertFalse(Task.objects.exists())
        self.assertContains(self.client.get(response.url), "PRIVATE local task")
        self.assertEqual(self.confirm(plan).status_code, 302)
        self.confirm(plan)
        self.assertEqual(Task.objects.count(), 1)
        self.assertEqual(Task.objects.get().assignee, self.user)
        plan.refresh_from_db()
        self.assertEqual(plan.local_payload, "")
        self.assertEqual(MonthlyUsage.objects.get().requests, 1)
        self.assertEqual(len(mail.outbox), 0)
        self.assertNotIn(
            "PRIVATE",
            json.dumps(list(AuditLog.objects.values_list("metadata", flat=True))),
        )

    def test_repeated_generation_id_does_not_invoke_or_charge_twice(self):
        rid = str(uuid4())
        self.generate(request_id=rid)
        self.generate(request_id=rid)
        self.assertEqual(self.prepare.call_count, 1)
        self.assertEqual(MonthlyUsage.objects.get().requests, 1)

    def test_confirmation_requires_explicit_checkbox(self):
        _, plan = self.generate()
        self.assertEqual(
            self.client.post(
                reverse("practice_ai:review", args=[plan.pk]), {}
            ).status_code,
            403,
        )
        self.assertFalse(Task.objects.exists())

    def test_expired_proposal_cannot_write_and_cleanup_clears_private_payload(self):
        _, plan = self.generate()
        ActionPlan.objects.filter(pk=plan.pk).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        self.confirm(plan)
        self.assertFalse(Task.objects.exists())
        call_command("expire_ai_plans", verbosity=0)
        plan.refresh_from_db()
        self.assertEqual(plan.local_payload, "")
        self.assertEqual(plan.status, "failed")

    def test_local_payload_is_encrypted_in_database(self):
        _, plan = self.generate()
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT local_payload FROM practice_ai_actionplan WHERE id=%s",
                [plan.pk.hex if connection.vendor == "sqlite" else plan.pk],
            )
            value = cursor.fetchone()[0]
        self.assertTrue(value.startswith("fernet:"))
        self.assertNotIn("PRIVATE", value)

    def test_quota_shared_across_practice_users_and_monthly_reset(self):
        MonthlyUsage.objects.create(
            practice=self.practice, month=month_start(), requests=100
        )
        response, _ = self.generate()
        self.assertContains(response, "monthly allowance")
        self.prepare.assert_not_called()
        second = get_user_model().objects.create_user("second-owner")
        UserProfile.objects.create(user=second, practice=self.practice, role="admin")
        self.client.force_login(second)
        self.assertContains(self.generate()[0], "monthly allowance")
        MonthlyUsage.objects.filter(practice=self.practice).update(
            month=month_start() - timedelta(days=1)
        )
        self.assertEqual(self.generate()[0].status_code, 302)
        self.assertEqual(
            MonthlyUsage.objects.filter(practice=self.practice, month=month_start())
            .get()
            .requests,
            1,
        )

    def test_paid_allowance_is_total_1000_and_expires_without_overage(self):
        addon = AssistantAddon.objects.create(
            practice=self.practice,
            status="active",
            access_until=timezone.now() + timedelta(days=2),
        )
        MonthlyUsage.objects.create(
            practice=self.practice, month=month_start(), requests=999
        )
        self.assertEqual(self.generate()[0].status_code, 302)
        self.assertContains(self.generate()[0], "monthly allowance")
        addon.access_until = timezone.now() - timedelta(seconds=1)
        addon.save()
        self.assertContains(self.generate()[0], "monthly allowance")
        self.assertEqual(MonthlyUsage.objects.get().requests, 1000)

    def test_global_budget_blocks_provider_even_with_remaining_allowance(self):
        with self.settings(PRACTICE_AI_BUDGET_USD="0"):
            self.assertContains(self.generate()[0], "service budget")
        self.prepare.assert_not_called()
        self.assertFalse(ActionPlan.objects.exists())

    def test_provider_failure_never_writes_or_leaks_exception(self):
        self.prepare.side_effect = RuntimeError("PRIVATE provider details")
        response, plan = self.generate()
        self.assertContains(response, "assistant is unavailable")
        self.assertNotContains(response, "PRIVATE provider details")
        self.assertFalse(Task.objects.exists())
        self.assertEqual(ActionPlan.objects.get().status, "failed")
        self.assertEqual(MonthlyBudget.objects.get().reserved_usd, Decimal("0.001"))

    def test_foreign_request_and_revoked_permission_cannot_apply(self):
        _, plan = self.generate()
        other = get_user_model().objects.create_user("another-owner")
        UserProfile.objects.create(user=other, practice=self.practice, role="owner")
        self.client.force_login(other)
        self.assertEqual(
            self.client.get(reverse("practice_ai:review", args=[plan.pk])).status_code,
            404,
        )
        self.assertEqual(self.confirm(plan).status_code, 404)
        self.client.force_login(self.user)
        self.profile.role = "therapist"
        self.profile.permissions = {"tasks": {"view": True, "create": False}}
        self.profile.save()
        self.assertEqual(self.confirm(plan).status_code, 403)
        self.assertFalse(Task.objects.exists())

    def test_client_and_administrative_assistant_roles_cannot_use_ai(self):
        for role in ("assistant", "client"):
            self.profile.role = role
            self.profile.save()
            self.assertIn(self.client.get(self.url).status_code, (403, 404))
        self.prepare.assert_not_called()

    def test_readonly_subscription_and_csrf_block_generation(self):
        self.practice.subscription_required = True
        self.practice.free_trial_ends_at = timezone.now() - timedelta(days=1)
        self.practice.save()
        self.assertEqual(self.generate()[0].status_code, 302)
        self.prepare.assert_not_called()
        from django.test import Client as HttpClient

        browser = HttpClient(enforce_csrf_checks=True)
        browser.force_login(self.user)
        self.assertEqual(browser.post(self.url, {"tool": "task"}).status_code, 403)

    def test_form_template_stays_inactive_and_is_not_assigned(self):
        self.prepare.return_value = ({"questions": self.questions}, 100, 20)
        response, plan = self.generate("form", topic="welcome")
        self.assertEqual(response.status_code, 302)
        self.assertFalse(IntakePacketTemplate.objects.exists())
        self.confirm(plan)
        template = IntakePacketTemplate.objects.get()
        self.assertEqual(template.name, "Welcome form 1")
        self.assertFalse(template.active)
        self.assertFalse(template.requires_signature)
        self.assertEqual(template.questions, self.questions)
        self.assertEqual(len(mail.outbox), 0)

    def test_form_names_continue_after_highest_number_not_total_count(self):
        from .tools import next_form_name

        for name in (
            "Welcome form 1",
            "Welcome form 3",
            "Draft welcome 9d0da5",
            "Welcome form notes",
        ):
            IntakePacketTemplate.objects.create(
                practice=self.practice, name=name, questions=self.questions
            )
        self.assertEqual(next_form_name(self.practice, "welcome"), "Welcome form 4")

    def test_form_names_are_scoped_to_practice_and_topic(self):
        from .tools import next_form_name

        IntakePacketTemplate.objects.create(
            practice=self.other, name="Welcome form 99", questions=self.questions
        )
        IntakePacketTemplate.objects.create(
            practice=self.practice,
            name="Session feedback form 2",
            questions=self.questions,
        )
        self.assertEqual(next_form_name(self.practice, "welcome"), "Welcome form 1")
        self.assertEqual(
            next_form_name(self.practice, "session_feedback"), "Session feedback form 3"
        )
        self.assertEqual(
            next_form_name(self.practice, "practice_preferences"),
            "Practice preferences form 1",
        )

    def test_two_pending_form_proposals_receive_distinct_names_when_saved(self):
        self.prepare.return_value = ({"questions": self.questions}, 100, 20)
        _, first = self.generate("form", topic="welcome")
        _, second = self.generate("form", topic="welcome")
        self.confirm(first)
        self.confirm(second)
        self.confirm(first)
        self.assertEqual(
            list(
                IntakePacketTemplate.objects.order_by("pk").values_list(
                    "name", flat=True
                )
            ),
            ["Welcome form 1", "Welcome form 2"],
        )

    def test_appointments_created_only_after_review_with_notifications_off(self):
        start = (timezone.localtime() + timedelta(days=2)).replace(hour=10, minute=0)
        response, plan = self.generate(
            "appointments",
            client=self.patient.pk,
            therapist=self.therapist.pk,
            starts_at=start.strftime("%Y-%m-%dT%H:%M"),
            duration=50,
            count=2,
            format="video",
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Appointment.objects.exists())
        self.assertContains(self.client.get(response.url), "PRIVATE PATIENT")
        self.confirm(plan)
        self.assertEqual(Appointment.objects.count(), 2)
        self.assertFalse(Appointment.objects.filter(sync_enabled=True).exists())
        self.assertFalse(Appointment.objects.filter(reminder_enabled=True).exists())
        self.prepare.assert_called_once_with("appointments", "welcome")

    def test_foreign_client_rejected_before_provider_request(self):
        response, plan = self.generate(
            "appointments",
            client=self.foreign.pk,
            therapist=self.therapist.pk,
            starts_at="2030-01-02T10:00",
            duration=50,
            count=1,
            format="video",
        )
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(plan)
        self.prepare.assert_not_called()

    def test_scheduling_conflict_after_preview_rolls_back_whole_batch(self):
        start = timezone.localtime() + timedelta(days=2)
        _, plan = self.generate(
            "appointments",
            client=self.patient.pk,
            therapist=self.therapist.pk,
            starts_at=start.strftime("%Y-%m-%dT%H:%M"),
            duration=50,
            count=2,
            format="video",
        )
        actual = start.replace(second=0, microsecond=0) + timedelta(weeks=1)
        Appointment.objects.create(
            practice=self.practice,
            client=self.patient,
            therapist=self.therapist,
            starts_at=actual,
            ends_at=actual + timedelta(minutes=50),
        )
        self.confirm(plan)
        self.assertEqual(Appointment.objects.count(), 1)
        plan.refresh_from_db()
        self.assertEqual(plan.status, "ready")

    def test_invoice_is_draft_and_duplicate_session_invoice_is_rejected(self):
        session = self.session()
        _, plan = self.generate("invoice", appointment=session.pk, amount="125.00")
        self.assertFalse(Invoice.objects.exists())
        self.confirm(plan)
        invoice = Invoice.objects.get()
        self.assertEqual(invoice.status, "draft")
        self.assertIsNone(invoice.published_at)
        self.assertIsNone(invoice.paid_at)
        _, other = self.generate("invoice", appointment=session.pk, amount="125.00")
        self.confirm(other)
        self.assertEqual(Invoice.objects.count(), 1)

    def test_availability_is_explicit_and_never_reschedules(self):
        session = self.session(days=2)
        _, plan = self.generate(
            "availability",
            date=timezone.localdate() + timedelta(days=3),
            starts_at="09:00",
            ends_at="17:00",
        )
        self.confirm(plan)
        self.assertEqual(self.practice.availability_overrides.count(), 1)
        self.assertEqual(Appointment.objects.get().starts_at, session.starts_at)

    def test_provider_wire_payload_contains_only_enum_category_and_topic(self):
        # Bypass only this test's service mock to inspect the actual AWS boundary.
        self.spy.stop()
        fake = Mock()
        fake.converse.return_value = {
            "output": {
                "message": {
                    "content": [
                        {
                            "toolUse": {
                                "name": "form",
                                "input": {"questions": self.questions},
                            }
                        }
                    ]
                }
            },
            "usage": {"inputTokens": 100, "outputTokens": 30},
        }
        with patch("apps.practice_ai.provider.boto3.client", return_value=fake):
            response, plan = self.generate(
                "form",
                topic="welcome",
                client=self.patient.pk,
                prompt="PRIVATE medical text",
                api_key="PRIVATE",
            )
        self.assertEqual(response.status_code, 302)
        wire = fake.converse.call_args.kwargs
        self.assertEqual(
            json.loads(wire["messages"][0]["content"][0]["text"]),
            {"operation": "form", "topic": "welcome"},
        )
        self.assertNotIn("PRIVATE", json.dumps(wire))
        self.assertEqual(wire["modelId"], "amazon.nova-micro-v1:0")

    def test_provider_collapses_identical_calls_into_one_proposal(self):
        self.spy.stop()
        fake = Mock()
        fake.converse.return_value = {
            "output": {
                "message": {
                    "content": [
                        {"toolUse": {"name": "task", "input": {}}} for _ in range(3)
                    ]
                }
            },
            "usage": {"inputTokens": 200, "outputTokens": 60},
        }
        with patch("apps.practice_ai.provider.boto3.client", return_value=fake):
            self.assertEqual(provider.prepare("task"), ({}, 200, 60))
        fake.converse.assert_called_once()

    def test_provider_rejects_conflicting_or_different_tool_calls(self):
        self.spy.stop()
        for calls in (
            [
                {"name": "form", "input": {"questions": self.questions}},
                {"name": "form", "input": {"questions": ["Different question?"] * 3}},
            ],
            [{"name": "task", "input": {}}, {"name": "invoice", "input": {}}],
            [
                {"name": "task", "input": {}},
                {"name": "task", "input": {"title": "Injected"}},
            ],
        ):
            fake = Mock()
            fake.converse.return_value = {
                "output": {
                    "message": {"content": [{"toolUse": call} for call in calls]}
                }
            }
            with patch("apps.practice_ai.provider.boto3.client", return_value=fake):
                with self.assertRaises(ValidationError):
                    provider.prepare(calls[0]["name"])

    def test_provider_rejects_escalation_and_html(self):
        for payload in (
            {"client_id": 123},
            {"questions": ["<script>bad</script>"] * 3},
            {"questions": ["Fine question"] * 3, "sql": "drop table"},
        ):
            with self.assertRaises(ValidationError):
                provider.validate_proposal("form", payload)
        with self.assertRaises(ValidationError):
            provider.validate_proposal("task", {"title": "Injected"})

    def test_local_queries_show_next_session_without_provider_or_allowance(self):
        session = self.session(days=2)
        self.session(days=-1)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.post(
                reverse("practice_ai:consult"),
                {"client": self.patient.pk, "question": "next"},
            )
        self.assertContains(response, "PRIVATE PATIENT")
        self.assertContains(response, reverse("appointments:edit", args=[session.pk]))
        self.prepare.assert_not_called()
        self.assertFalse(MonthlyUsage.objects.exists())
        self.assertFalse(any("clinical_sessionnote" in q["sql"] for q in queries))

    def test_queries_reject_other_practice_and_clinician_and_resource_revocation(self):
        url = reverse("practice_ai:consult")
        self.assertNotContains(
            self.client.post(url, {"client": self.foreign.pk, "question": "contact"}),
            "FOREIGN HIDDEN",
        )
        self.profile.role = "therapist"
        self.profile.permissions = {
            "clients": {"view": True},
            "billing": {"view": False},
        }
        self.profile.save()
        self.patient.primary_therapist = None
        self.patient.save()
        self.assertNotContains(
            self.client.post(url, {"client": self.patient.pk, "question": "contact"}),
            "private@example.test",
        )
        self.patient.primary_therapist = self.therapist
        self.patient.save()
        self.assertContains(
            self.client.post(url, {"client": self.patient.pk, "question": "contact"}),
            "private@example.test",
        )
        self.assertNotContains(
            self.client.post(url, {"client": self.patient.pk, "question": "billing"}),
            "Client balance",
        )
        self.prepare.assert_not_called()

    def test_draft_invoice_is_not_shown_as_money_owed(self):
        Invoice.objects.create(
            practice=self.practice,
            client=self.patient,
            invoice_number="DRAFT-1",
            amount="125",
            status="draft",
        )
        response = self.client.post(
            reverse("practice_ai:consult"),
            {"client": self.patient.pk, "question": "billing"},
        )
        self.assertContains(response, "Draft: $125.00 (not sent)")
        self.assertNotContains(response, "Client balance: $125.00")

    @override_settings(
        STRIPE_SECRET_KEY="sk_test_fake",
        STRIPE_AI_MONTHLY_PRICE_ID="price_ai",
        PRACTICE_AI_BILLING_ENABLED=True,
    )
    def test_addon_checkout_quantity_price_and_separate_subscription(self):
        PracticeSubscription.objects.create(
            practice=self.practice,
            plan="solo",
            billing_period="yearly",
            status="active",
            stripe_subscription_id="sub_base",
            stripe_customer_id="cus_base",
        )
        price = {
            "id": "price_ai",
            "active": True,
            "currency": "usd",
            "unit_amount": 900,
            "recurring": {"interval": "month"},
        }
        with (
            patch("apps.practice_ai.billing.stripe.Price.retrieve", return_value=price),
            patch(
                "apps.practice_ai.billing.stripe.checkout.Session.create",
                return_value=Mock(id="cs_ai", url="https://checkout.stripe.com/test"),
            ) as checkout,
        ):
            response = self.client.post(
                reverse("practice_ai:addon", args=["checkout"]), {"accept_price": "yes"}
            )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            checkout.call_args.kwargs["line_items"],
            [{"price": "price_ai", "quantity": 1}],
        )
        self.assertEqual(PracticeSubscription.objects.get().billing_period, "yearly")
        self.assertEqual(AssistantAddon.objects.get().status, "pending")
        self.assertEqual(MonthlyUsage.objects.count(), 0)

    @override_settings(STRIPE_AI_MONTHLY_PRICE_ID="price_ai")
    def test_webhook_entitlement_checks_customer_price_and_quantity(self):
        PracticeSubscription.objects.create(
            practice=self.practice,
            plan="solo",
            billing_period="monthly",
            status="active",
            stripe_customer_id="cus_base",
        )
        addon = AssistantAddon.objects.create(practice=self.practice)
        sub = {
            "id": "sub_ai",
            "customer": "cus_base",
            "status": "active",
            "current_period_end": int(
                (timezone.now() + timedelta(days=30)).timestamp()
            ),
            "metadata": {
                "product": billing.PRODUCT,
                "practice_id": str(self.practice.pk),
            },
            "items": {
                "data": [
                    {
                        "quantity": 1,
                        "price": {
                            "id": "price_ai",
                            "active": True,
                            "currency": "usd",
                            "unit_amount": 900,
                            "recurring": {"interval": "month"},
                        },
                    }
                ]
            },
        }
        sub["customer"] = "cus_wrong"
        self.assertFalse(billing.sync_subscription(sub, addon))
        sub["customer"] = "cus_base"
        sub["items"]["data"][0]["quantity"] = 2
        self.assertFalse(billing.sync_subscription(sub, addon))
        sub["items"]["data"][0]["quantity"] = 1
        self.assertTrue(billing.sync_subscription(sub, addon))
        addon.refresh_from_db()
        self.assertEqual(addon.status, "active")
        self.assertEqual(PracticeSubscription.objects.get().stripe_subscription_id, "")

    @override_settings(
        STRIPE_SECRET_KEY="sk_test_fake",
        STRIPE_WEBHOOK_SECRET="whsec_fake",
        STRIPE_LIVE_VERIFY_WEBHOOK_SECRET="",
    )
    def test_ai_webhook_cannot_fall_into_main_subscription_sync(self):
        event = {
            "type": "customer.subscription.updated",
            "livemode": False,
            "data": {
                "object": {"id": "sub_ai", "metadata": {"product": billing.PRODUCT}}
            },
        }
        with (
            patch(
                "apps.billing.views.stripe.Webhook.construct_event", return_value=event
            ),
            patch("apps.billing.views._sync_subscription_from_stripe") as base,
        ):
            self.assertEqual(
                self.client.post(
                    reverse("billing:stripe_webhook"),
                    data="{}",
                    content_type="application/json",
                ).status_code,
                200,
            )
        base.assert_not_called()

    @override_settings(
        STRIPE_SECRET_KEY="rk_live_fake", STRIPE_AI_MONTHLY_PRICE_ID="price_ai"
    )
    def test_restricted_live_stripe_key_accepts_live_addon_events(self):
        PracticeSubscription.objects.create(
            practice=self.practice,
            plan="solo",
            billing_period="monthly",
            status="active",
            stripe_customer_id="cus_base",
        )
        addon = AssistantAddon.objects.create(
            practice=self.practice, stripe_subscription_id="sub_ai"
        )
        sub = {
            "id": "sub_ai",
            "customer": "cus_base",
            "status": "active",
            "current_period_end": int(
                (timezone.now() + timedelta(days=30)).timestamp()
            ),
            "metadata": {
                "product": billing.PRODUCT,
                "practice_id": str(self.practice.pk),
            },
            "items": {
                "data": [
                    {
                        "quantity": 1,
                        "price": {
                            "id": "price_ai",
                            "active": True,
                            "currency": "usd",
                            "unit_amount": 900,
                            "recurring": {"interval": "month"},
                        },
                    }
                ]
            },
        }
        event = {
            "type": "customer.subscription.updated",
            "livemode": True,
            "data": {"object": sub},
        }
        with patch(
            "apps.practice_ai.billing.stripe.Subscription.retrieve", return_value=sub
        ) as retrieve:
            self.assertTrue(billing.handle_event(event))
        retrieve.assert_called_once_with("sub_ai")
        addon.refresh_from_db()
        self.assertEqual(addon.status, "active")

    def test_cancel_remains_available_when_feature_is_disabled_or_workspace_expired(
        self,
    ):
        self.practice.subscription_required = True
        self.practice.free_trial_ends_at = timezone.now() - timedelta(days=1)
        self.practice.save()
        with (
            self.settings(PRACTICE_AI_ENABLED=False),
            patch("apps.practice_ai.billing.cancel") as cancel,
        ):
            response = self.client.post(reverse("practice_ai:addon", args=["cancel"]))
        self.assertEqual(response.status_code, 302)
        cancel.assert_called_once()
