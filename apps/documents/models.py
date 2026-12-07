from django.utils.translation import gettext_lazy as ui_text
from django.core.exceptions import ValidationError
from django.db import models
from uuid import uuid4


def client_document_upload_path(instance, filename):
    # Keep patient names and other user-supplied text out of storage keys.
    return f"practices/{instance.practice_id}/clients/{instance.client_id}/documents/{uuid4().hex}"


class ClientDocument(models.Model):
    class DocumentType(models.TextChoices):
        CONSENT = "consent", ui_text("Consent Form")
        INTAKE = "intake", ui_text("Intake Form")
        INSURANCE = "insurance", ui_text("Insurance Document")
        CLINICAL = "clinical", ui_text("Clinical Document")
        OTHER = "other", ui_text("Other")

    class ExternalStorageProvider(models.TextChoices):
        NONE = "none", ui_text("None")
        GOOGLE_DRIVE = "google_drive", ui_text("Google Drive")

    class SyncStatus(models.TextChoices):
        NOT_SYNCED = "not_synced", ui_text("Not Synced")
        PENDING = "pending", ui_text("Pending")
        SYNCED = "synced", ui_text("Synced")
        FAILED = "failed", ui_text("Failed")
        DISABLED = "disabled", ui_text("Disabled")

    practice = models.ForeignKey("practices.Practice", on_delete=models.CASCADE, related_name="documents")
    client = models.ForeignKey("clients.Client", on_delete=models.CASCADE, related_name="documents")
    uploaded_by = models.ForeignKey("auth.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="uploaded_documents")
    document_type = models.CharField(max_length=20, choices=DocumentType.choices, default=DocumentType.OTHER)
    title = models.CharField(max_length=160)
    file = models.FileField(upload_to=client_document_upload_path)
    original_filename = models.CharField(max_length=255, blank=True)
    content_type = models.CharField(max_length=120, blank=True)
    file_size = models.PositiveIntegerField(default=0)
    visible_to_client = models.BooleanField(default=False)
    description = models.TextField(blank=True)
    external_storage_provider = models.CharField(max_length=30, choices=ExternalStorageProvider.choices, default=ExternalStorageProvider.NONE)
    external_file_id = models.CharField(max_length=255, blank=True)
    external_file_url = models.URLField(blank=True)
    external_synced_at = models.DateTimeField(null=True, blank=True)
    external_sync_status = models.CharField(max_length=20, choices=SyncStatus.choices, default=SyncStatus.NOT_SYNCED)
    external_sync_error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def clean(self):
        if self.file and not self.file._committed:
            from .uploads import validate_document_upload
            try:
                self.content_type = validate_document_upload(self.file)
            except ValidationError as error:
                raise ValidationError({'file': error.messages})
        if self.client_id and self.practice_id and self.client.practice_id != self.practice_id:
            raise ValidationError({"client": "Document client must belong to the same practice."})

    def __str__(self):
        return self.title
