from django.utils.translation import gettext_lazy as ui_text
from django.core.exceptions import ValidationError
from django.db import models


class UserProfile(models.Model):
    """Application role and practice membership for a Django user."""

    class Role(models.TextChoices):
        OWNER = "owner", ui_text("Practice Owner")
        THERAPIST = "therapist", ui_text("Therapist")
        ADMIN = "admin", ui_text("Practice Admin")
        ASSISTANT = "assistant", ui_text("Administrative assistant")
        CLIENT = "client", ui_text("Client")

    user = models.OneToOneField(
        "auth.User",
        on_delete=models.CASCADE,
        related_name="nuvia_profile",
    )
    practice = models.ForeignKey(
        "practices.Practice",
        on_delete=models.CASCADE,
        related_name="user_profiles",
    )
    role = models.CharField(max_length=20, choices=Role.choices)
    class Theme(models.TextChoices):
        GARDEN = "garden", ui_text("Pink & sage")
        ROSE = "rose", ui_text("Rose & cream")
        COASTAL = "coastal", ui_text("Coastal blue")

    workspace_theme = models.CharField(max_length=16, choices=Theme.choices, default=Theme.GARDEN)
    phone = models.CharField(max_length=20, blank=True)
    session_email_notifications = models.BooleanField(default=False)
    request_email_notifications = models.BooleanField(default=False)
    must_change_password = models.BooleanField(default=False)
    permissions = models.JSONField(default=dict, blank=True)
    profile_photo = models.ImageField(upload_to='profile-photos/', blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["user__username"]

    def clean(self):
        errors = {}
        if self.role == self.Role.THERAPIST:
            therapist_profile = getattr(self.user, "therapist_profile", None)
            if therapist_profile and therapist_profile.practice_id != self.practice_id:
                errors["practice"] = "Therapist user profile must belong to the same practice as the therapist profile."
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.user} - {self.get_role_display()}"

# Keep authentication state independent of practice roles (including superusers).
from .security_models import AccountSecurity, RateLimitBucket  # noqa: E402,F401
from .contract_models import ClinicalContractRequest, ClinicalContractBundle, ClinicalContractSignature, StandardAgreementAcceptance  # noqa: E402,F401
