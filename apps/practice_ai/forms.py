from django.utils.translation import gettext_lazy as ui_text
from apps.accounts.localized_forms import InterfaceFormMixin
import uuid
from django import forms
from django.utils import timezone
from apps.appointments.access import manages_sessions, scope_sessions
from apps.appointments.models import Appointment
from .provider import TOPICS


class ActionRequestForm(InterfaceFormMixin, forms.Form):
    request_id = forms.UUIDField(widget=forms.HiddenInput, initial=uuid.uuid4)

    def __init__(self, *args, tool, practice, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.tool, self.practice, self.user = tool, practice, user
        clients = practice.clients.filter(status="active")
        therapists = practice.therapists.filter(user__is_active=True).select_related(
            "user"
        )
        if not manages_sessions(user):
            clients = clients.filter(primary_therapist__user=user)
            therapists = therapists.filter(user=user)
        if tool == "appointments":
            self.fields.update(
                {
                    "client": forms.ModelChoiceField(clients),
                    "therapist": forms.ModelChoiceField(therapists),
                    "starts_at": forms.DateTimeField(
                        widget=forms.DateTimeInput(attrs={"type": "datetime-local"})
                    ),
                    "duration": forms.IntegerField(
                        min_value=15,
                        max_value=180,
                        initial=50,
                        label="Duration (minutes)",
                    ),
                    "count": forms.IntegerField(
                        min_value=1,
                        max_value=8,
                        initial=1,
                        label="Number of weekly sessions",
                    ),
                    "format": forms.ChoiceField(
                        choices=Appointment.AppointmentType.choices
                    ),
                }
            )
        elif tool == "invoice":
            sessions = scope_sessions(
                Appointment.objects.filter(
                    practice=practice,
                    ends_at__lte=timezone.now(),
                    client__billing_type="self_pay",
                ).exclude(status__in=["cancelled", "no_show"]),
                user,
            )
            self.fields.update(
                {
                    "appointment": forms.ModelChoiceField(sessions),
                    "amount": forms.DecimalField(
                        min_value=0,
                        max_value=99999,
                        max_digits=7,
                        decimal_places=2,
                        label="Amount (USD)",
                    ),
                }
            )
        elif tool == "form":
            self.fields["topic"] = forms.ChoiceField(
                choices=[(v, v.replace("_", " ").title()) for v in sorted(TOPICS)]
            )
        elif tool == "task":
            self.fields.update(
                {
                    "title": forms.CharField(
                        max_length=160, label="Task title (stays inside NuviaMy)"
                    ),
                    "due_date": forms.DateField(
                        required=False, widget=forms.DateInput(attrs={"type": "date"})
                    ),
                }
            )
        elif tool == "availability":
            self.fields.update(
                {
                    "date": forms.DateField(
                        widget=forms.DateInput(attrs={"type": "date"})
                    ),
                    "starts_at": forms.TimeField(
                        widget=forms.TimeInput(attrs={"type": "time"})
                    ),
                    "ends_at": forms.TimeField(
                        widget=forms.TimeInput(attrs={"type": "time"})
                    ),
                }
            )

    def clean(self):
        data = super().clean()
        if self.tool == "appointments" and data.get("starts_at"):
            if data["starts_at"] <= timezone.now():
                self.add_error("starts_at", ui_text("Choose a future session."))
        if (
            self.tool == "availability"
            and data.get("date")
            and data["date"] < timezone.localdate()
        ):
            self.add_error("date", ui_text("Choose today or a future date."))
        return data

    def payload(self):
        result = {}
        for name, value in self.cleaned_data.items():
            if name == "request_id":
                continue
            if hasattr(value, "pk"):
                value = value.pk
            elif hasattr(value, "isoformat"):
                value = value.isoformat()
            elif value is not None and not isinstance(value, (str, int)):
                value = str(value)
            result[name] = value
        return result
