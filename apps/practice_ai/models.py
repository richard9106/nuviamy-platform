"""Private plans and practice-wide quotas, separate from clinical records."""
from django.utils.translation import gettext_lazy as ui_text

import uuid
from django.conf import settings
from django.db import models
from apps.dashboard.fields import SupportEncryptedTextField


class AssistantAddon(models.Model):
    practice = models.OneToOneField(
        "practices.Practice", on_delete=models.PROTECT, related_name="ai_addon"
    )
    stripe_subscription_id = models.CharField(max_length=120, blank=True)
    stripe_checkout_id = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=30, default="inactive")
    access_until = models.DateTimeField(null=True, blank=True)
    cancel_at_period_end = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)


class MonthlyUsage(models.Model):
    practice = models.ForeignKey("practices.Practice", on_delete=models.PROTECT)
    month = models.DateField()
    requests = models.PositiveIntegerField(default=0)
    input_tokens = models.PositiveBigIntegerField(default=0)
    output_tokens = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["practice", "month"], name="ai_practice_month_unique"
            )
        ]


class MonthlyBudget(models.Model):
    month = models.DateField(unique=True)
    # Conservative reservations are never refunded after a provider call is attempted.
    reserved_usd = models.DecimalField(max_digits=10, decimal_places=4, default=0)


class ActionPlan(models.Model):
    class Status(models.TextChoices):
        GENERATING = "generating", ui_text("Preparing")
        READY = "ready", ui_text("Ready for review")
        APPLIED = "applied", ui_text("Applied")
        FAILED = "failed", ui_text("Could not prepare")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    practice = models.ForeignKey("practices.Practice", on_delete=models.PROTECT)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    tool = models.CharField(max_length=30)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.GENERATING
    )
    # Identity, exact scheduling and amounts never go to the model. Encrypted locally.
    local_payload = SupportEncryptedTextField()
    proposal = models.JSONField(default=dict)
    result_count = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    applied_at = models.DateTimeField(null=True, blank=True)
