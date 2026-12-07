"""Read-only client answers rendered locally. No model invocation, prompt or quota."""
from apps.accounts.localized_forms import InterfaceFormMixin

from django import forms
from django.core.exceptions import PermissionDenied
from django.urls import reverse
from django.utils import timezone
from apps.accounts.access import has_practice_permission
from apps.appointments.access import manages_sessions, scope_sessions
from apps.appointments.models import Appointment
from apps.billing.models import Invoice
from apps.portal.models import ClientIntakeAssignment

QUESTIONS = {
    "next": ("When is the next appointment?", "appointments"),
    "recent": ("What were the recent appointments?", "appointments"),
    "contact": ("What are the contact details?", "clients"),
    "forms": ("Which forms are awaiting completion?", "intake"),
    "billing": ("Are there draft or unpaid invoices?", "billing"),
}


def permitted(user, question):
    return question in QUESTIONS and has_practice_permission(
        user, QUESTIONS[question][1], "view"
    )


class ClientQuestionForm(InterfaceFormMixin, forms.Form):
    def __init__(self, *args, practice, user, **kwargs):
        super().__init__(*args, **kwargs)
        clients = practice.clients.all()
        if not has_practice_permission(user, "clients", "view"):
            clients = clients.none()
        elif not manages_sessions(user):
            clients = clients.filter(primary_therapist__user=user)
        self.fields["client"] = forms.ModelChoiceField(clients, label="Client")
        self.fields["question"] = forms.ChoiceField(
            choices=[
                (key, value[0])
                for key, value in QUESTIONS.items()
                if permitted(user, key)
            ]
        )


def answer(practice, user, client, question):
    if not has_practice_permission(user, "clients", "view") or not permitted(
        user, question
    ):
        raise PermissionDenied
    if client.practice_id != practice.pk or (
        not manages_sessions(user)
        and (
            not client.primary_therapist_id
            or client.primary_therapist.user_id != user.pk
        )
    ):
        raise PermissionDenied
    rows = []
    title = QUESTIONS[question][0]
    now = timezone.now()
    if question in {"next", "recent"}:
        sessions = scope_sessions(
            Appointment.objects.filter(practice=practice, client=client).select_related(
                "therapist__user"
            ),
            user,
        )
        if question == "next":
            # Include an in-progress session; exclude canceled/no-show sessions.
            sessions = sessions.filter(ends_at__gt=now, status="scheduled").order_by(
                "starts_at"
            )[:1]
        else:
            sessions = sessions.filter(ends_at__lte=now).order_by("-starts_at")[:5]
        for session in sessions:
            rows.append(
                {
                    "label": timezone.localtime(session.starts_at).strftime(
                        "%b %d, %Y · %I:%M %p"
                    ),
                    "value": f"{session.get_appointment_type_display()} · {session.get_status_display()} · {session.therapist.user.get_full_name() or session.therapist.user.username}",
                    "url": reverse("appointments:edit", args=[session.pk])
                    if has_practice_permission(user, "appointments", "edit")
                    else reverse("appointments:list"),
                }
            )
    elif question == "contact":
        rows = [
            {"label": "Email", "value": client.email or "Not provided"},
            {"label": "Phone", "value": client.phone or "Not provided"},
        ]
    elif question == "forms":
        assignments = (
            ClientIntakeAssignment.objects.filter(
                practice=practice, client=client, status="assigned"
            )
            .select_related("template")
            .order_by("created_at")
        )
        count = assignments.count()
        title = f"{count} form(s) awaiting the client"
        rows = [
            {
                "label": item.template.name,
                "value": "Awaiting completion",
                "url": reverse("clients:detail", args=[client.pk]) + "?tab=forms",
            }
            for item in assignments[:10]
        ]
    else:
        invoices = (
            Invoice.objects.filter(practice=practice, client=client)
            .exclude(status__in=["paid", "void"])
            .order_by("-created_at")
        )
        # Draft amounts are proposals, not amounts currently owed.
        rows = [
            {
                "label": item.invoice_number,
                "value": f"Draft: ${item.amount:.2f} (not sent)"
                if item.status == "draft"
                else f"{item.get_status_display()} · Client balance: ${item.client_balance_due:.2f}",
                "url": reverse("billing:list"),
            }
            for item in invoices[:10]
        ]
        title = "Draft and unpaid invoices · up to 10 latest"
    return {
        "client_name": str(client),
        "title": title,
        "rows": rows,
        "zone": practice.time_zone,
    }
