"""One permission-scoped client and appointment throughout guided onboarding."""

from urllib.parse import urlencode
import logging

from django.db import DatabaseError, transaction
from django.db.models import F
from django.urls import reverse
from django.utils import timezone

from apps.accounts.access import get_practice_for_user, has_practice_permission
from apps.appointments.access import manages_sessions, scope_sessions
from apps.appointments.models import Appointment
from apps.billing.models import Invoice
from apps.clinical.models import SessionNote
from apps.clients.models import Client
from apps.portal.models import (
    ClientIntakeAssignment,
    ClientPortalAccess,
    IntakePacketTemplate,
)
from .models import FirstSessionJourney, JourneyMetric

logger = logging.getLogger(__name__)

OPTIONAL = {"forms", "invoice"}
EVENTS = {
    f"{verb}_{step}"
    for verb in ("open", "done", "skip")
    for step in ("setup", "client", "forms", "appointment", "note", "invoice")
} | {"pause", "resume", "select_client", "select_appointment"}


def metric(event):
    if event not in EVENTS:
        return
    try:
        with transaction.atomic():
            row, _ = JourneyMetric.objects.get_or_create(
                day=timezone.now().date(), event=event
            )
            JourneyMetric.objects.filter(pk=row.pk).update(count=F("count") + 1)
    except DatabaseError:
        # Counter failure must never roll back a clinical or billing save.
        logger.warning("First-session action counter unavailable")


def can(user, resource, action="view"):
    return has_practice_permission(user, resource, "view") and has_practice_permission(
        user, resource, action
    )


def clients_for(user, practice):
    query = Client.objects.filter(practice=practice)
    if not can(user, "clients"):
        return query.none()
    if not manages_sessions(user):
        query = query.filter(primary_therapist__user=user)
    return query


def state_for(user, practice):
    return FirstSessionJourney.objects.filter(
        user=user, practice=practice
    ).first() or FirstSessionJourney(user=user, practice=practice)


def guide_url(name, **kwargs):
    query = kwargs.pop("query", {})
    return (
        reverse(name, kwargs=kwargs) + "?" + urlencode({"_first_session": "1", **query})
    )


def journey_context(request):
    if hasattr(request, "_first_session_context"):
        return request._first_session_context
    user = request.user
    practice = get_practice_for_user(user)
    if not practice:
        return None
    state = state_for(user, practice)
    clients = clients_for(user, practice).select_related("primary_therapist__user")
    # Never substitute a different person's chart when a saved pointer loses access.
    client = (
        clients.filter(pk=state.client_id).first()
        if state.client_id
        else clients.order_by("pk").first()
    )
    sessions = scope_sessions(
        Appointment.objects.filter(practice=practice, client=client), user
    )
    if not client or not can(user, "appointments"):
        sessions = Appointment.objects.none()
    sessions = sessions.exclude(status__in=["cancelled", "no_show"]).select_related(
        "client", "therapist__user"
    )
    appointment = (
        sessions.filter(pk=state.appointment_id).first()
        if state.appointment_id
        else sessions.order_by("starts_at", "pk").first()
    )
    forms = (
        ClientIntakeAssignment.objects.filter(practice=practice, client=client)
        if client and can(user, "intake")
        else ClientIntakeAssignment.objects.none()
    )
    portal = (
        ClientPortalAccess.objects.filter(
            practice=practice, client=client, is_active=True, user__is_active=True
        ).first()
        if client and can(user, "intake")
        else None
    )
    ended = bool(
        appointment
        and (appointment.ends_at <= timezone.now() or appointment.status == "completed")
    )
    note = (
        scope_sessions(
            SessionNote.objects.filter(
                practice=practice, client=client, appointment=appointment
            ),
            user,
        )
        .exclude(note_type="treatment_plan")
        .exclude(content="")
        .only("pk", "is_locked")
        .order_by("created_at")
        .first()
        if appointment and can(user, "clinical")
        else None
    )
    invoice = (
        Invoice.objects.filter(
            practice=practice, client=client, appointment=appointment
        )
        .exclude(status="void")
        .order_by("created_at")
        .first()
        if appointment and can(user, "billing")
        else None
    )
    availability = (
        practice.working_hours.filter(active=True).exists()
        or practice.availability_overrides.filter(
            is_available=True, date__gte=timezone.localdate()
        ).exists()
    )
    steps = []

    def add(
        key,
        title,
        copy,
        resource,
        complete,
        url,
        review=None,
        ready=True,
        action="create",
    ):
        if not can(user, resource):
            return
        skipped = key in OPTIONAL and key in state.skipped and not complete
        steps.append(
            {
                "key": key,
                "title": title,
                "copy": copy,
                "complete": bool(complete),
                "skipped": skipped,
                "resolved": bool(complete or skipped),
                "url": review if complete else url,
                "ready": bool(ready and can(user, resource, action)),
                "optional": key in OPTIONAL,
            }
        )

    add(
        "setup",
        "Review your practice",
        "Confirm your details, time zone and available hours.",
        "appointments",
        availability and state.setup_confirmed,
        guide_url("first_session_setup"),
        guide_url("first_session_setup"),
        action="edit",
    )
    add(
        "client",
        "Choose your first client",
        "Add a client and assign their clinician, or select an existing record below.",
        "clients",
        client
        and client.primary_therapist_id
        and client.primary_therapist.user.is_active,
        guide_url("clients:create")
        if not client
        else guide_url("clients:edit", pk=client.pk),
        reverse("clients:detail", args=[client.pk]) if client else None,
    )
    form_url = (
        guide_url("clients:share_forms", pk=client.pk)
        if client
        and IntakePacketTemplate.objects.filter(practice=practice, active=True).exists()
        else guide_url("intake:template_create")
    )
    add(
        "forms",
        "Prepare intake forms",
        "Assign only what this client needs. Review before any invitation or email is sent.",
        "intake",
        forms.exists(),
        form_url,
        reverse("clients:detail", args=[client.pk]) + "?tab=forms" if client else None,
        ready=bool(client),
    )
    add(
        "appointment",
        "Schedule the first session",
        "Review the client, clinician, time and format before saving.",
        "appointments",
        appointment,
        guide_url("appointments:create", query={"client": client.pk}) if client else "",
        guide_url("appointments:edit", pk=appointment.pk) if appointment else None,
        ready=bool(client and client.primary_therapist_id),
    )
    add(
        "note",
        "Document the session",
        "Save the session note after the appointment. Review and sign it when appropriate.",
        "clinical",
        ended and note,
        guide_url("clinical:create", query={"appointment": appointment.pk})
        if appointment
        else "",
        reverse("clinical:edit", args=[note.pk]) if note else None,
        ready=ended,
    )
    add(
        "invoice",
        "Create the invoice",
        "Review the service and amount. Creating a draft does not send an invoice or charge a card.",
        "billing",
        ended and invoice,
        guide_url("billing:invoice_create", query={"appointment": appointment.pk})
        if appointment
        else "",
        reverse("billing:invoice_edit", args=[invoice.pk]) if invoice else None,
        ready=ended,
    )
    prior = True
    next_step = None
    for step in steps:
        step["available"] = prior and step["ready"]
        if not step["resolved"] and prior and step["ready"] and next_step is None:
            next_step = step
        prior = prior and step["resolved"]
    prep = [s for s in steps if s["key"] in {"setup", "client", "forms", "appointment"}]
    follow = [s for s in steps if s["key"] in {"note", "invoice"}]
    result = {
        "state": state,
        "practice": practice,
        "client": client,
        "appointment": appointment,
        "clients": clients.order_by("last_name")[:100],
        "sessions": sessions.order_by("starts_at")[:100],
        "steps": steps,
        "preparation_steps": prep,
        "followup_steps": follow,
        "completed": sum(s["resolved"] for s in steps),
        "total": len(steps),
        "next_step": next_step,
        "prepared": bool(prep and all(s["resolved"] for s in prep)),
        "finished": bool(steps and all(s["resolved"] for s in steps)),
        "ended": ended,
        "forms_assigned": forms.count(),
        "forms_pending": forms.filter(status="assigned").count(),
        "portal_ready": bool(portal and portal.user.has_usable_password()),
        "portal_invited": bool(portal),
        "note_signed": bool(note and note.is_locked),
        "note_exists": bool(note),
        "hidden": state.hidden,
        "can_import": can(user, "clients", "create"),
    }
    request._first_session_context = result
    return result


def in_guide(request):
    return (
        request.GET.get("_first_session") == "1"
        or request.POST.get("_first_session") == "1"
    )


def capture(request, obj):
    if not in_guide(request):
        return False
    context = journey_context(request)
    if not context or obj.practice_id != context["practice"].pk:
        return False
    state = context["state"]
    if isinstance(obj, Client):
        if (
            not clients_for(request.user, context["practice"])
            .filter(pk=obj.pk)
            .exists()
        ):
            return False
        state.client = obj
        if context["client"] is None or context["client"].pk != obj.pk:
            state.appointment = None
            state.skipped = []
        key = "client"
    elif isinstance(obj, Appointment):
        if not context["client"] or obj.client_id != context["client"].pk:
            return False
        state.client = context["client"]
        state.appointment = obj
        key = "appointment"
    elif isinstance(obj, (SessionNote, Invoice)):
        if (
            not context["appointment"]
            or obj.appointment_id != context["appointment"].pk
        ):
            return False
        state.client = context["client"]
        state.appointment = context["appointment"]
        key = "note" if isinstance(obj, SessionNote) else "invoice"
    else:
        return False
    FirstSessionJourney.objects.update_or_create(
        user=request.user,
        practice=context["practice"],
        defaults={
            "client": state.client,
            "appointment": state.appointment,
            "skipped": state.skipped,
        },
    )
    metric("done_" + key)
    return True


class FirstSessionCaptureMixin:
    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        if in_guide(self.request):
            context = journey_context(self.request)
            if form._meta.model is Client:
                form.fields["primary_therapist"].required = True
                form.fields["primary_therapist"].queryset = form.fields[
                    "primary_therapist"
                ].queryset.filter(user__is_active=True)
                if not manages_sessions(self.request.user):
                    form.fields["primary_therapist"].queryset = form.fields[
                        "primary_therapist"
                    ].queryset.filter(user=self.request.user)
                options = list(form.fields["primary_therapist"].queryset[:2])
                if len(options) == 1:
                    form.initial.setdefault("primary_therapist", options[0].pk)
            target = context and context["appointment"]
            client = context and context["client"]
            if client and "client" in form.fields:
                form.initial["client"] = client.pk
                form.fields["client"].disabled = True
            if target and self.permission_resource in {"clinical", "billing"}:
                if not context["ended"]:
                    from django.core.exceptions import PermissionDenied

                    raise PermissionDenied("Guided follow-up opens after the session.")
                for name, value in [
                    ("appointment", target.pk),
                    ("therapist", target.therapist_id),
                ]:
                    if name in form.fields:
                        form.initial[name] = value
                        form.fields[name].disabled = True
            if self.permission_resource == "billing" and not getattr(
                self, "object", None
            ):
                form.initial["status"] = "draft"
                form.fields["status"].disabled = True
                form.fields.pop("paid_at", None)
        return form

    def form_valid(self, form):
        response = super().form_valid(form)
        if capture(self.request, self.object):
            response["Location"] = reverse("getting_started")
        return response
