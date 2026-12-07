"""Deterministic, local tool executor. Never sends records or results to the model."""
from django.utils.translation import gettext_lazy as ui_text

import re
from datetime import timedelta
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone
from apps.appointments.models import Appointment, PracticeAvailabilityOverride
from apps.billing.models import Invoice
from apps.dashboard.models import Task
from apps.portal.models import IntakePacketTemplate
from .forms import ActionRequestForm


def next_form_name(practice, topic):
    """Friendly per-topic names; apply() holds the practice lock while saving."""
    prefix = {
        "welcome": "Welcome form",
        "practice_preferences": "Practice preferences form",
        "session_feedback": "Session feedback form",
    }[topic]
    pattern = re.compile(re.escape(prefix) + r" (\d+)$", re.IGNORECASE)
    numbers = (
        int(match[1])
        for name in IntakePacketTemplate.objects.filter(
            practice=practice, name__istartswith=prefix + " "
        ).values_list("name", flat=True)
        if (match := pattern.fullmatch(name))
    )
    return f"{prefix} {max(numbers, default=0) + 1}"


def local_form(plan, user):
    import json

    payload = json.loads(plan.local_payload)
    payload["request_id"] = str(plan.pk)
    form = ActionRequestForm(payload, tool=plan.tool, practice=plan.practice, user=user)
    if not form.is_valid():
        raise ValidationError(
            ui_text("The selected records or details are no longer available. Prepare a new request.")
        )
    return form


def objects_for(plan, user):
    from .provider import validate_proposal

    validate_proposal(plan.tool, plan.proposal)
    form = local_form(plan, user)
    data = form.cleaned_data
    practice = plan.practice
    if plan.tool == "appointments":
        first = timezone.localtime(data["starts_at"])
        objects = []
        for index in range(data["count"]):
            # Keep the same wall-clock time across DST; reject ambiguous/nonexistent instants.
            from django.forms.utils import from_current_timezone

            naive = first.replace(tzinfo=None) + timedelta(weeks=index)
            start = from_current_timezone(naive)
            obj = Appointment(
                practice=practice,
                client=data["client"],
                therapist=data["therapist"],
                starts_at=start,
                ends_at=start + timedelta(minutes=data["duration"]),
                appointment_type=data["format"],
                status="scheduled",
                sync_enabled=False,
                sync_status="disabled",
                reminder_enabled=False,
                reminder_status="disabled",
            )
            obj.full_clean()
            objects.append(obj)
        return objects
    if plan.tool == "invoice":
        session = data["appointment"]
        if (
            Invoice.objects.filter(practice=practice, appointment=session)
            .exclude(status="void")
            .exists()
        ):
            raise ValidationError(
                ui_text("This session already has an invoice. Review it in Billing.")
            )
        obj = Invoice(
            practice=practice,
            client=session.client,
            appointment=session,
            invoice_number="AI-" + plan.pk.hex[:16].upper(),
            amount=data["amount"],
            status="draft",
        )
    elif plan.tool == "form":
        obj = IntakePacketTemplate(
            practice=practice,
            name=next_form_name(practice, data["topic"]),
            questions=plan.proposal["questions"],
            active=False,
        )
    elif plan.tool == "task":
        obj = Task(
            practice=practice,
            title=data["title"],
            due_date=data.get("due_date"),
            assignee=user,
            created_by=user,
        )
    else:
        date, start, end = data["date"], data["starts_at"], data["ends_at"]
        existing = PracticeAvailabilityOverride.objects.filter(
            practice=practice, date=date
        )
        if (
            existing.filter(starts_at__isnull=True).exists()
            or existing.filter(starts_at__lt=end, ends_at__gt=start).exists()
        ):
            raise ValidationError(
                ui_text("This date already has an overlapping availability change. Review it in Calendar.")
            )
        obj = PracticeAvailabilityOverride(
            practice=practice,
            date=date,
            starts_at=start,
            ends_at=end,
            is_available=True,
        )
    obj.full_clean()
    return [obj]


def destination(tool):
    return reverse(
        {
            "appointments": "appointments:list",
            "form": "intake:list",
            "invoice": "billing:list",
            "task": "tasks_list",
            "availability": "appointments:list",
        }[tool]
    )
