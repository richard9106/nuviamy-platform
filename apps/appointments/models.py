from django.utils.translation import gettext_lazy as ui_text
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class PracticeWorkingHour(models.Model):
    class Weekday(models.IntegerChoices):
        MONDAY = 0, "Monday"
        TUESDAY = 1, "Tuesday"
        WEDNESDAY = 2, "Wednesday"
        THURSDAY = 3, "Thursday"
        FRIDAY = 4, "Friday"
        SATURDAY = 5, "Saturday"
        SUNDAY = 6, "Sunday"

    practice = models.ForeignKey("practices.Practice", on_delete=models.CASCADE, related_name="working_hours")
    weekday = models.PositiveSmallIntegerField(choices=Weekday.choices)
    starts_at = models.TimeField()
    ends_at = models.TimeField()
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["weekday", "starts_at"]

    def clean(self):
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValidationError({"ends_at": "Working hours must end after they start."})

    def __str__(self):
        return f"{self.practice} {self.get_weekday_display()} {self.starts_at}-{self.ends_at}"


class PracticeAvailabilityOverride(models.Model):
    practice = models.ForeignKey("practices.Practice", on_delete=models.CASCADE, related_name="availability_overrides")
    date = models.DateField()
    starts_at = models.TimeField(null=True, blank=True)
    ends_at = models.TimeField(null=True, blank=True)
    is_available = models.BooleanField(default=True)
    note = models.CharField(max_length=160, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["date", "starts_at", "ends_at"]

    def clean(self):
        errors = {}
        if self.is_available and (not self.starts_at or not self.ends_at):
            errors["starts_at"] = "Available hours need a start and end time."
        if bool(self.starts_at) != bool(self.ends_at):
            errors["ends_at"] = "Enter both start and end time, or leave both blank for a full unavailable day."
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            errors["ends_at"] = "Availability must end after it starts."
        if not self.is_available and not self.starts_at and not self.ends_at and not self.date:
            errors["date"] = "Choose the unavailable date."
        if errors:
            raise ValidationError(errors)

    @property
    def is_full_day_unavailable(self):
        return not self.is_available and not self.starts_at and not self.ends_at

    def __str__(self):
        if self.is_full_day_unavailable:
            return f"{self.practice} unavailable on {self.date}"
        status = "available" if self.is_available else "unavailable"
        return f"{self.practice} {status} on {self.date} {self.starts_at}-{self.ends_at}"


def practice_allows_interval(practice, starts_at, ends_at):
    local_start = timezone.localtime(starts_at)
    local_end = timezone.localtime(ends_at)
    interval_date = local_start.date()
    start_time = local_start.time()
    end_time = local_end.time()
    overrides = list(practice.availability_overrides.filter(date=interval_date))
    if any(override.is_full_day_unavailable for override in overrides):
        return False

    available_overrides = [override for override in overrides if override.is_available]
    unavailable_overrides = [override for override in overrides if not override.is_available and override.starts_at and override.ends_at]
    if any(override.starts_at < end_time and override.ends_at > start_time for override in unavailable_overrides):
        return False

    if available_overrides:
        return any(override.starts_at <= start_time and override.ends_at >= end_time for override in available_overrides)

    configured_hours = practice.working_hours.filter(active=True)
    if not configured_hours.exists():
        return True
    return configured_hours.filter(
        weekday=local_start.weekday(),
        starts_at__lte=start_time,
        ends_at__gte=end_time,
    ).exists()


class Appointment(models.Model):
    """Scheduled session between a client and a therapist."""

    class Status(models.TextChoices):
        SCHEDULED = "scheduled", ui_text("Scheduled")
        COMPLETED = "completed", ui_text("Completed")
        CANCELLED = "cancelled", ui_text("Cancelled")
        NO_SHOW = "no_show", ui_text("No Show")

    class SessionKind(models.TextChoices):
        STANDARD = 'standard', ui_text('Standard session')
        INITIAL_CONSULTATION = 'initial_consultation', ui_text('Initial consultation')

    class AppointmentType(models.TextChoices):
        IN_PERSON = "in_person", ui_text("In Person")
        VIDEO = "video", ui_text("Video Call")
        PHONE = "phone", ui_text("Phone Call")

    class CalendarProvider(models.TextChoices):
        NONE = "none", ui_text("None")
        GOOGLE = "google", ui_text("Google Calendar")

    class SyncStatus(models.TextChoices):
        NOT_SYNCED = "not_synced", ui_text("Not Synced")
        PENDING = "pending", ui_text("Pending")
        SYNCED = "synced", ui_text("Synced")
        FAILED = "failed", ui_text("Failed")
        DISABLED = "disabled", ui_text("Disabled")

    class ReminderStatus(models.TextChoices):
        NOT_SCHEDULED = "not_scheduled", ui_text("Not Scheduled")
        PENDING = "pending", ui_text("Pending")
        SENT = "sent", ui_text("Sent")
        FAILED = "failed", ui_text("Failed")
        DISABLED = "disabled", ui_text("Disabled")

    practice = models.ForeignKey(
        "practices.Practice",
        on_delete=models.CASCADE,
        related_name="appointments",
    )
    client = models.ForeignKey(
        "clients.Client",
        on_delete=models.CASCADE,
        related_name="appointments",
    )
    therapist = models.ForeignKey(
        "practices.TherapistProfile",
        on_delete=models.CASCADE,
        related_name="appointments",
    )
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.SCHEDULED,
    )
    session_kind = models.CharField(max_length=30, choices=SessionKind.choices, default=SessionKind.STANDARD)
    appointment_type = models.CharField(
        max_length=20,
        choices=AppointmentType.choices,
        default=AppointmentType.VIDEO,
    )
    location = models.CharField(max_length=255, blank=True)
    meeting_url = models.URLField(blank=True)
    notes = models.TextField(blank=True)

    # Future calendar sync metadata. OAuth tokens should live in a separate
    # integration model, never directly on appointments.
    sync_enabled = models.BooleanField(default=False)
    external_calendar_provider = models.CharField(
        max_length=20,
        choices=CalendarProvider.choices,
        default=CalendarProvider.NONE,
    )
    external_calendar_id = models.CharField(max_length=255, blank=True)
    external_event_id = models.CharField(max_length=255, blank=True)
    external_event_url = models.URLField(blank=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    sync_status = models.CharField(
        max_length=20,
        choices=SyncStatus.choices,
        default=SyncStatus.NOT_SYNCED,
    )
    sync_error = models.TextField(blank=True)
    reminder_enabled = models.BooleanField(default=True)
    reminder_status = models.CharField(max_length=20, choices=ReminderStatus.choices, default=ReminderStatus.PENDING)
    reminder_sent_at = models.DateTimeField(null=True, blank=True)
    reminder_error = models.TextField(blank=True)
    series_id = models.UUIDField(null=True, blank=True, db_index=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["starts_at"]

    def clean(self):
        super().clean()
        errors = {}

        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            errors["ends_at"] = "The appointment must end after it starts."

        if self.practice_id and self.starts_at and self.ends_at:
            if not practice_allows_interval(self.practice, self.starts_at, self.ends_at):
                errors["starts_at"] = "Appointment must be within practice working hours."

        if self.client_id and self.practice_id and self.client.practice_id != self.practice_id:
            errors["client"] = "The client must belong to the same practice as the appointment."

        if self.therapist_id and self.practice_id and self.therapist.practice_id != self.practice_id:
            errors["therapist"] = "The therapist must belong to the same practice as the appointment."

        if self.therapist_id and self.starts_at and self.ends_at and self.status == self.Status.SCHEDULED:
            overlapping = Appointment.objects.filter(
                practice_id=self.practice_id,
                therapist_id=self.therapist_id,
                status=self.Status.SCHEDULED,
                starts_at__lt=self.ends_at,
                ends_at__gt=self.starts_at,
            )
            if self.pk:
                overlapping = overlapping.exclude(pk=self.pk)
            if overlapping.exists():
                errors["starts_at"] = "This therapist already has an overlapping scheduled appointment."

        if not self.sync_enabled and self.sync_status not in {
            self.SyncStatus.NOT_SYNCED,
            self.SyncStatus.DISABLED,
        }:
            errors["sync_status"] = "Disabled calendar sync cannot be marked pending, synced, or failed."

        if not self.reminder_enabled and self.reminder_status not in {
            self.ReminderStatus.NOT_SCHEDULED,
            self.ReminderStatus.DISABLED,
        }:
            errors["reminder_status"] = "Disabled reminders cannot be marked pending, sent, or failed."

        if errors:
            raise ValidationError(errors)

    @property
    def duration_minutes(self):
        return int((self.ends_at - self.starts_at).total_seconds() // 60)

    def __str__(self):
        return f"{self.client} with {self.therapist} at {self.starts_at:%Y-%m-%d %H:%M}"
import uuid


class SessionEmailNotification(models.Model):
    """Minimal durable outbox: no patient names, message bodies or email addresses."""

    class Kind(models.TextChoices):
        CREATED = 'created', ui_text('A session was scheduled')
        UPDATED = 'updated', ui_text('A session was updated')
        CANCELLED = 'cancelled', ui_text('A session was cancelled')
        CANCELLATION_REQUEST = 'cancellation_request', ui_text('A client requested a cancellation')
        RESCHEDULE_REQUEST = 'reschedule_request', ui_text('A client requested a different time')

    class State(models.TextChoices):
        PENDING = 'pending', ui_text('Pending')
        SENT = 'sent', ui_text('Accepted by email provider')
        SKIPPED = 'skipped', ui_text('No longer eligible')
        FAILED = 'failed', ui_text('Delivery attempts exhausted')

    event_key = models.CharField(max_length=64, unique=True)
    practice = models.ForeignKey('practices.Practice', on_delete=models.CASCADE)
    recipient = models.ForeignKey('auth.User', on_delete=models.CASCADE)
    appointment = models.ForeignKey(Appointment, on_delete=models.CASCADE)
    portal_request = models.ForeignKey('portal.ClientPortalRequest', null=True, blank=True, on_delete=models.CASCADE)
    kind = models.CharField(max_length=30, choices=Kind.choices)
    state = models.CharField(max_length=12, choices=State.choices, default=State.PENDING)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now, db_index=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class CalendarEvent(models.Model):
    """Non-clinical calendar entry, separate from patient sessions and billing."""
    practice = models.ForeignKey('practices.Practice', on_delete=models.CASCADE, related_name='calendar_events')
    therapist = models.ForeignKey('practices.TherapistProfile', on_delete=models.CASCADE, related_name='calendar_events')
    title = models.CharField(max_length=120)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    location = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['starts_at', 'pk']
        indexes = [models.Index(fields=['practice', 'starts_at'], name='calendar_event_practice_start')]
        constraints = [models.CheckConstraint(condition=models.Q(ends_at__gt=models.F('starts_at')), name='calendar_event_positive_duration')]

    def clean(self):
        if self.therapist_id and self.practice_id and self.therapist.practice_id != self.practice_id:
            raise ValidationError({'therapist': 'Choose a therapist from this practice.'})
        if self.starts_at and self.ends_at:
            if self.ends_at <= self.starts_at:
                raise ValidationError({'ends_at': 'End time must be after start time.'})
            if timezone.localtime(self.starts_at).date() != timezone.localtime(self.ends_at).date():
                raise ValidationError({'ends_at': 'Events must start and end on the same day.'})

    @property
    def status(self):
        return 'scheduled'
