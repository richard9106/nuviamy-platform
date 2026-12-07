"""Guided preparation and follow-up for a single first session."""
from django.utils.translation import gettext_lazy as ui_text
from apps.accounts.localized_forms import InterfaceFormMixin

from zoneinfo import available_timezones

from django import forms
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.cache import never_cache
from django.views.generic import FormView, TemplateView

from apps.accounts.access import ClientPortalRedirectMixin, get_practice_for_user
from apps.appointments.access import scope_sessions
from apps.appointments.models import Appointment
from apps.audit.models import AuditLog
from apps.audit.utils import log_audit_event
from apps.practices.models import Practice
from .first_session import (
    OPTIONAL,
    can,
    clients_for,
    journey_context,
    metric,
    state_for,
)


class GuideAccess(LoginRequiredMixin, ClientPortalRedirectMixin):
    def practice_for(self):
        practice = get_practice_for_user(self.request.user)
        if not practice:
            raise Http404
        return practice


@method_decorator(never_cache, name="dispatch")
class GettingStartedView(GuideAccess, TemplateView):
    template_name = "dashboard/getting_started.html"

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), **journey_context(self.request)}


def record_id(value):
    if not value or not value.isascii() or not value.isdigit() or len(value) > 18:
        raise Http404
    return int(value)


class FirstSessionActionView(GuideAccess, View):
    @transaction.atomic
    def post(self, request):
        practice = self.practice_for()
        context = journey_context(request)
        if not context["steps"]:
            raise PermissionDenied
        # Serialize preferences for this practice, including first creation.
        Practice.objects.select_for_update().get(pk=practice.pk)
        state = state_for(request.user, practice)
        action = request.POST.get("action")
        event = None
        if action == "select_client":
            if not can(request.user, "clients"):
                raise PermissionDenied
            state.client = get_object_or_404(
                clients_for(request.user, practice),
                pk=record_id(request.POST.get("client")),
            )
            state.appointment = None
            state.skipped = []
            event = "select_client"
        elif action == "select_appointment":
            state.appointment = get_object_or_404(
                scope_sessions(
                    Appointment.objects.filter(
                        practice=practice, client=context["client"]
                    ).exclude(status__in=["cancelled", "no_show"]),
                    request.user,
                ),
                pk=record_id(request.POST.get("appointment")),
            )
            state.client = context["client"]
            event = "select_appointment"
        elif action in {"pause", "resume"}:
            state.hidden = action == "pause"
            event = action
        elif action in {"skip", "restore"}:
            key = request.POST.get("step")
            step = next((s for s in context["steps"] if s["key"] == key), None)
            if key not in OPTIONAL or not step or not step["ready"]:
                raise PermissionDenied
            skipped = set(state.skipped)
            if action == "skip":
                skipped.add(key)
                event = "skip_" + key
            else:
                skipped.discard(key)
            state.skipped = sorted(skipped)
        elif action in {"continue", "opened"}:
            step = context["next_step"]
            if not step or not step["available"]:
                messages.info(
                    request,
                    ui_text("The next step is not available yet. Review your session summary."),
                )
                return redirect("getting_started")
            # Persist auto-detected records before leaving the guide.
            state.client = context["client"]
            state.appointment = context["appointment"]
            state.save()
            metric("open_" + step["key"])
            if action == "opened":
                from django.http import HttpResponse

                return HttpResponse(status=204)
            return redirect(step["url"])
        else:
            raise Http404
        state.save()
        log_audit_event(
            request,
            AuditLog.Action.UPDATE,
            "dashboard.FirstSessionJourney",
            state.pk,
            practice=practice,
            metadata={"event": action},
        )
        if event:
            metric(event)
        return redirect("getting_started")


class PracticeSetupForm(InterfaceFormMixin, forms.ModelForm):
    common_zones = [
        "America/New_York",
        "America/Chicago",
        "America/Denver",
        "America/Los_Angeles",
        "America/Phoenix",
        "America/Anchorage",
        "Pacific/Honolulu",
        "Europe/Madrid",
        "UTC",
    ]
    time_zone = forms.ChoiceField(
        choices=[
            (z, z.replace("_", " "))
            for z in common_zones + sorted(available_timezones() - set(common_zones))
        ],
        help_text="Choose your practice location. All workspace dates and time inputs use this time zone.",
    )

    class Meta:
        model = Practice
        fields = ["name", "email", "phone", "time_zone"]


class FirstSessionSetupView(GuideAccess, FormView):
    template_name = "dashboard/first_session_setup.html"
    form_class = PracticeSetupForm

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "instance": self.practice_for()}

    def get_form(self, form_class=None):
        if not can(self.request.user, "appointments", "edit"):
            raise PermissionDenied
        form = super().get_form(form_class)
        if self.request.user.nuvia_profile.role not in {"owner", "admin"}:
            for field in form.fields.values():
                field.disabled = True
        return form

    def get_context_data(self, **kwargs):
        practice = self.practice_for()
        return {
            **super().get_context_data(**kwargs),
            "practice": practice,
            "working_hours": practice.working_hours.filter(active=True),
            "overrides": practice.availability_overrides.filter(
                is_available=True, date__gte=timezone.localdate()
            ),
            "can_manage": self.request.user.nuvia_profile.role in {"owner", "admin"},
        }

    @transaction.atomic
    def form_valid(self, form):
        practice = self.practice_for()
        if not (
            practice.working_hours.filter(active=True).exists()
            or practice.availability_overrides.filter(
                is_available=True, date__gte=timezone.localdate()
            ).exists()
        ):
            form.add_error(
                None, ui_text("Add available hours before confirming your practice setup.")
            )
            return self.form_invalid(form)
        if self.request.user.nuvia_profile.role in {"owner", "admin"}:
            form.save()
        state = state_for(self.request.user, practice)
        state.setup_confirmed = True
        state.save()
        log_audit_event(
            self.request,
            AuditLog.Action.UPDATE,
            "practices.Practice",
            practice.pk,
            practice=practice,
            metadata={"event": "first_session_setup_confirmed"},
        )
        metric("done_setup")
        return redirect("getting_started")


class FirstSessionDemoView(GuideAccess, TemplateView):
    template_name = "dashboard/first_session_demo.html"

    def get_context_data(self, **kwargs):
        if not can(self.request.user, "clients"):
            raise PermissionDenied
        return super().get_context_data(**kwargs)
