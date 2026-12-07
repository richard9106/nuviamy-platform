from django.utils.translation import gettext_lazy as ui_text
import uuid
from copy import deepcopy

from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from apps.appointments.models import Appointment, practice_allows_interval
from apps.practices.fields import EncryptedTextField


class ClientPortalAccess(models.Model):
    """Links a Django user to a client record for portal access."""

    user = models.OneToOneField("auth.User", on_delete=models.CASCADE, related_name="client_portal_access")
    practice = models.ForeignKey("practices.Practice", on_delete=models.CASCADE, related_name="portal_accesses")
    client = models.OneToOneField("clients.Client", on_delete=models.CASCADE, related_name="portal_access")
    is_active = models.BooleanField(default=True)
    invited_at = models.DateTimeField(null=True, blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def clean(self):
        if self.client_id and self.practice_id and self.client.practice_id != self.practice_id:
            raise ValidationError({"client": "Portal client must belong to the same practice."})

    def __str__(self):
        return f"Portal access for {self.client}"


class ClientPortalRequest(models.Model):
    class Category(models.TextChoices):
        INITIAL_CONSULTATION = 'initial_consultation', ui_text('Initial consultation request')
        RESCHEDULE = "reschedule", ui_text("I need to reschedule")
        CANCELLATION = "cancellation", ui_text("I need to cancel")
        BILLING = "billing", ui_text("Billing question")
        DOCUMENT = "document", ui_text("Document question")
        GENERAL = "general", ui_text("General message")

    class Status(models.TextChoices):
        NEW = "new", ui_text("New")
        REVIEWED = "reviewed", ui_text("Reviewed")
        RESOLVED = "resolved", ui_text("Resolved")

    practice = models.ForeignKey("practices.Practice", on_delete=models.CASCADE, related_name="portal_requests")
    client = models.ForeignKey("clients.Client", on_delete=models.CASCADE, related_name="portal_requests")
    appointment = models.ForeignKey("appointments.Appointment", on_delete=models.SET_NULL, null=True, blank=True, related_name="portal_requests")
    submitted_by = models.ForeignKey("auth.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="portal_requests")
    category = models.CharField(max_length=30, choices=Category.choices)
    subject = models.CharField(max_length=160)
    message = models.TextField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["appointment"],
                condition=models.Q(
                    appointment__isnull=False,
                    status__in=["new", "reviewed"],
                ),
                name="one_open_change_request_per_appointment",
            ),
        ]

    def clean(self):
        if self.client_id and self.practice_id and self.client.practice_id != self.practice_id:
            raise ValidationError({"client": "Portal request client must belong to the same practice."})
        if self.appointment_id:
            if self.appointment.practice_id != self.practice_id:
                raise ValidationError({"appointment": "Portal request appointment must belong to the same practice."})
            if self.appointment.client_id != self.client_id:
                raise ValidationError({"appointment": "Portal request appointment must belong to the same client."})

    def __str__(self):
        return f"{self.get_category_display()} from {self.client}"


class PortalConversation(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", ui_text("Open")
        RESOLVED = "resolved", ui_text("Resolved")

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    practice = models.ForeignKey("practices.Practice", on_delete=models.CASCADE, related_name="portal_conversations")
    client = models.ForeignKey("clients.Client", on_delete=models.CASCADE, related_name="portal_conversations")
    subject = models.CharField(max_length=160)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    created_by = models.ForeignKey("auth.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="started_portal_conversations")
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey("auth.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="resolved_portal_conversations")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def clean(self):
        if self.client_id and self.practice_id and self.client.practice_id != self.practice_id:
            raise ValidationError({"client": "Conversation client must belong to the same practice."})

    def __str__(self):
        return f"{self.subject} ({self.client})"


class PortalMessage(models.Model):
    class AuthorKind(models.TextChoices):
        CLIENT = "client", ui_text("Client")
        STAFF = "staff", ui_text("Practice team")

    conversation = models.ForeignKey(PortalConversation, on_delete=models.CASCADE, related_name="messages")
    practice = models.ForeignKey("practices.Practice", on_delete=models.CASCADE, related_name="portal_messages")
    author = models.ForeignKey("auth.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="portal_messages")
    author_kind = models.CharField(max_length=20, choices=AuthorKind.choices)
    body = models.TextField(max_length=10000)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at"]

    def clean(self):
        if self.conversation_id and self.practice_id and self.conversation.practice_id != self.practice_id:
            raise ValidationError({"practice": "Message must belong to the conversation practice."})

    def __str__(self):
        return f"{self.get_author_kind_display()} message in {self.conversation}"


class PublicBookingRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", ui_text("Pending")
        APPROVED = "approved", ui_text("Approved")
        DECLINED = "declined", ui_text("Declined")

    practice = models.ForeignKey("practices.Practice", on_delete=models.CASCADE, related_name="public_booking_requests")
    client = models.ForeignKey("clients.Client", on_delete=models.SET_NULL, null=True, blank=True, related_name="public_booking_requests")
    appointment = models.ForeignKey("appointments.Appointment", on_delete=models.SET_NULL, null=True, blank=True, related_name="public_booking_requests")
    approved_by = models.ForeignKey("auth.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="approved_booking_requests")
    first_name = models.CharField(max_length=80)
    last_name = models.CharField(max_length=80)
    email = models.EmailField()
    phone = models.CharField(max_length=20, blank=True)
    requested_starts_at = models.DateTimeField()
    requested_ends_at = models.DateTimeField()
    appointment_type = models.CharField(max_length=20, choices=Appointment.AppointmentType.choices, default=Appointment.AppointmentType.VIDEO)
    reason = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def clean(self):
        errors = {}
        if self.requested_starts_at and self.requested_ends_at and self.requested_ends_at <= self.requested_starts_at:
            errors["requested_ends_at"] = "Requested appointment must end after it starts."
        if self.requested_starts_at and self.requested_starts_at < timezone.now():
            errors["requested_starts_at"] = "Choose a future appointment time."
        if self.practice_id and self.requested_starts_at and self.requested_ends_at:
            if not practice_allows_interval(self.practice, self.requested_starts_at, self.requested_ends_at):
                errors["requested_starts_at"] = "Choose a time within the practice working hours."
        if self.client_id and self.practice_id and self.client.practice_id != self.practice_id:
            errors["client"] = "Booking request client must belong to the same practice."
        if self.appointment_id and self.practice_id and self.appointment.practice_id != self.practice_id:
            errors["appointment"] = "Booking request appointment must belong to the same practice."
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"Booking request from {self.first_name} {self.last_name}"


def intake_question_label(question):
    if isinstance(question, dict):
        return str(question.get('label') or question.get('question') or question.get('id') or 'Question')
    return str(question)


class IntakePacketTemplate(models.Model):
    practice = models.ForeignKey("practices.Practice", on_delete=models.CASCADE, related_name="intake_templates")
    name = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    questions = models.JSONField(default=list, blank=True)
    active = models.BooleanField(default=True)
    requires_signature = models.BooleanField(default=False)
    measure_code = models.CharField(max_length=30, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["practice", "name"], name="unique_intake_template_name_per_practice"),
            models.UniqueConstraint(fields=['practice', 'measure_code'], condition=~models.Q(measure_code=''), name='unique_standard_measure_per_practice'),
        ]

    def clean(self):
        if not self.questions:
            raise ValidationError({"questions": "Add at least one intake question."})
        if self.measure_code:
            from .measures import DEFINITIONS, questions_for
            if self.measure_code not in DEFINITIONS or self.questions != questions_for(self.measure_code):
                raise ValidationError(ui_text('Standard measure questions cannot be changed.'))

    @property
    def page_count(self):
        from .intake_schema import pages_from_questions
        return len(pages_from_questions(self.questions))

    @property
    def question_labels(self):
        return [intake_question_label(question) for question in self.questions]

    def __str__(self):
        return self.name


class ClientIntakeAssignment(models.Model):
    class Status(models.TextChoices):
        ASSIGNED = "assigned", ui_text("Assigned")
        SUBMITTED = "submitted", ui_text("Submitted")
        REVIEWED = "reviewed", ui_text("Reviewed")

    practice = models.ForeignKey("practices.Practice", on_delete=models.CASCADE, related_name="intake_assignments")
    client = models.ForeignKey("clients.Client", on_delete=models.CASCADE, related_name="intake_assignments")
    template = models.ForeignKey(IntakePacketTemplate, on_delete=models.PROTECT, related_name="assignments")
    assigned_by = models.ForeignKey("auth.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="assigned_intakes")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ASSIGNED)
    template_snapshot = models.JSONField(default=dict, blank=True)
    answers = models.JSONField(default=dict, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey("auth.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="reviewed_intakes")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if self.pk and ClientIntakeSignature.objects.filter(assignment_id=self.pk).exists():
            original = type(self).objects.get(pk=self.pk)
            for field in ('practice_id', 'client_id', 'template_id', 'template_snapshot', 'answers', 'submitted_at'):
                if getattr(self, field) != getattr(original, field):
                    raise ValidationError(ui_text('Signed form contents cannot be changed.'))
            if self.status not in {self.Status.SUBMITTED, self.Status.REVIEWED}:
                raise ValidationError(ui_text('A signed form cannot return to draft.'))
        if self._state.adding and not self.template_snapshot:
            self.template_snapshot = {
                "name": self.template.name,
                "description": self.template.description,
                "questions": deepcopy(self.template.questions),
                "requires_signature": self.template.requires_signature,
                "measure_code": self.template.measure_code,
            }
        super().save(*args, **kwargs)

    @property
    def packet_name(self):
        return self.template_snapshot.get("name", self.template.name)

    @property
    def measure_score(self):
        from .measures import score_assignment
        return score_assignment(self)

    @property
    def measure_definition(self):
        from .measures import DEFINITIONS
        code = self.template_snapshot.get('measure_code')
        return DEFINITIONS.get(code) if isinstance(code, str) else None

    @property
    def packet_description(self):
        return self.template_snapshot.get("description", self.template.description)

    @property
    def packet_questions(self):
        return self.template_snapshot.get("questions", self.template.questions)

    @property
    def requires_signature(self):
        # Historical assignments keep their original unsigned workflow.
        return self.template_snapshot.get('requires_signature', False)

    @property
    def response_items(self):
        keys = self.template_snapshot.get('answer_keys') or list(self.answers)
        if keys and all(key.startswith('question_') and key[9:].isdigit() for key in keys):
            keys = sorted(keys, key=lambda key: int(key[9:]))
        # Include every stored answer, including legacy named fields.
        keys = list(dict.fromkeys([*keys, *self.answers]))
        items = []
        for key in keys:
            if key not in self.answers:
                continue
            value = self.answers[key]
            label = key.replace('_', ' ').capitalize()
            if key.startswith('question_') and key[9:].isdigit():
                index = int(key[9:])
                if index < len(self.packet_questions):
                    label = intake_question_label(self.packet_questions[index])
            if isinstance(value, dict):
                answer = value.get('answer', value)
                if isinstance(answer, list):
                    answer = '\n'.join(str(item) for item in answer)
                items.append({'question': intake_question_label(value.get('question', label)), 'answer': answer})
            else:
                items.append({'question': label, 'answer': value})
        return items

    def clean(self):
        errors = {}
        if self.client_id and self.practice_id and self.client.practice_id != self.practice_id:
            errors["client"] = "Intake client must belong to the same practice."
        if self.template_id and self.practice_id and self.template.practice_id != self.practice_id:
            errors["template"] = "Intake template must belong to the same practice."
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.template} for {self.client}"


class PortalProfileSubmission(models.Model):
    practice = models.ForeignKey('practices.Practice', on_delete=models.PROTECT)
    client = models.ForeignKey('clients.Client', on_delete=models.PROTECT, related_name='profile_submissions')
    submitted_by = models.ForeignKey('auth.User', on_delete=models.PROTECT)
    details = EncryptedTextField()
    submission_key = models.UUIDField(default=uuid.uuid4, unique=True)
    document_ids = models.JSONField(default=list)
    status = models.CharField(max_length=20, default='pending', choices=[('pending', 'Pending review'), ('applied', 'Applied'), ('reviewed', 'Reviewed without applying')])
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey('auth.User', on_delete=models.PROTECT, null=True, blank=True, related_name='+')

    @property
    def submitted_details(self):
        import json
        return json.loads(self.details)

    class Meta:
        ordering = ['-created_at']


class IntakeSignatureQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError(ui_text('Submitted signatures cannot be changed.'))

    def delete(self):
        raise ValidationError(ui_text('Submitted signatures cannot be deleted.'))

    def bulk_update(self, *args, **kwargs):
        raise ValidationError(ui_text('Submitted signatures cannot be changed.'))


class ClientIntakeSignature(models.Model):
    assignment = models.OneToOneField(ClientIntakeAssignment, on_delete=models.PROTECT, related_name='electronic_signature')
    signed_by = models.ForeignKey('auth.User', on_delete=models.PROTECT)
    signer_name = models.CharField(max_length=200)
    relationship = models.CharField(max_length=20, default='self')
    signed_at = models.DateTimeField(default=timezone.now, editable=False)
    digest = models.CharField(max_length=64)
    consent_text = models.TextField()
    objects = IntakeSignatureQuerySet.as_manager()

    def clean(self):
        if not self.assignment.requires_signature or self.assignment.status == ClientIntakeAssignment.Status.ASSIGNED:
            raise ValidationError(ui_text('Review and submit the assigned form before signing.'))
        if self.relationship != 'self' or not ClientPortalAccess.objects.filter(user_id=self.signed_by_id,
            practice_id=self.assignment.practice_id, client_id=self.assignment.client_id, is_active=True).exists():
            raise ValidationError(ui_text('Only the linked client may sign this form.'))
        if self.digest != intake_signature_digest(self.assignment):
            raise ValidationError(ui_text('The signature does not match the form content.'))

    def save(self, *args, **kwargs):
        if self.pk or not self._state.adding:
            raise ValidationError(ui_text('Submitted signatures cannot be changed.'))
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(ui_text('Submitted signatures cannot be deleted.'))


def intake_signature_digest(assignment):
    import hashlib
    import json
    payload = {'assignment': assignment.pk, 'practice': assignment.practice_id, 'client': assignment.client_id,
               'template': assignment.template_snapshot, 'answers': assignment.answers}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
