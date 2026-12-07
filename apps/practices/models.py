from django.utils.translation import gettext_lazy as ui_text
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.text import slugify

from .fields import EncryptedTextField
from .timezones import validate_time_zone


class Practice(models.Model):
    class PracticeType(models.TextChoices):
        SOLO = 'solo', ui_text('Solo Practice')
        CLINIC = 'clinic', ui_text('Clinic / Group Practice')
    name = models.CharField(max_length=140)
    practice_type = models.CharField(max_length=60, 
                                     default=PracticeType.SOLO,
                                     choices=PracticeType.choices)
    time_zone = models.CharField(max_length=64, default='UTC', validators=[validate_time_zone])
    phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    address_line1 = models.CharField(max_length=140, blank=True)
    address_line2 = models.CharField(max_length=140, blank=True)
    city = models.CharField(max_length=60, blank=True)
    state = models.CharField(max_length=60, blank=True)
    postal_code = models.CharField(max_length=20, blank=True)
    description = models.TextField(blank=True)
    subscription_required = models.BooleanField(default=False)
    free_access_kind = models.CharField(max_length=20, default="trial")
    free_trial_started_at = models.DateTimeField(null=True, blank=True)
    free_trial_ends_at = models.DateTimeField(null=True, blank=True)
    public_booking_slug = models.SlugField(max_length=160, unique=True, blank=True)
    stripe_connect_account_id = models.CharField(max_length=120, blank=True)
    stripe_connect_details_submitted = models.BooleanField(default=False)
    stripe_connect_charges_enabled = models.BooleanField(default=False)
    stripe_connect_payouts_enabled = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        if not self.public_booking_slug:
            base = slugify(self.name)[:140] or "practice"
            slug = base
            suffix = 2
            while Practice.objects.filter(public_booking_slug=slug).exclude(pk=self.pk).exists():
                slug = f"{base}-{suffix}"
                suffix += 1
            self.public_booking_slug = slug
        super().save(*args, **kwargs)
    
    def __str__(self):
        return str(self.name + ' - ' + self.get_practice_type_display())

    @property
    def can_receive_client_payments(self):
        return bool(self.stripe_connect_account_id and self.stripe_connect_charges_enabled and self.stripe_connect_payouts_enabled)
    

class TherapistProfile(models.Model):
    user = models.OneToOneField('auth.User',
                                on_delete=models.CASCADE, 
                                related_name='therapist_profile')
    practice = models.ForeignKey(Practice,
                                 on_delete=models.CASCADE, 
                                 related_name='therapists')
    license_number = models.CharField(max_length=60)
    license_state = models.CharField(max_length=60)
    specialty = models.CharField(max_length=140, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['license_number', 'license_state'],
                name='unique_license_per_state')
        ]

    def __str__(self):
        display_name = self.user.get_full_name() or self.user.username
        return f"{display_name} - {self.practice.name}"


class ExternalIntegration(models.Model):
    class Provider(models.TextChoices):
        GOOGLE = "google", ui_text("Google")
        DROPBOX = "dropbox", ui_text("Dropbox")
        CHIME = 'chime', ui_text('NuviaMy video')

    class Status(models.TextChoices):
        DISCONNECTED = "disconnected", ui_text("Disconnected")
        CONNECTED = "connected", ui_text("Connected")
        NEEDS_REAUTH = "needs_reauth", ui_text("Needs reauthorization")

    practice = models.ForeignKey(Practice, on_delete=models.CASCADE, related_name="external_integrations")
    provider = models.CharField(max_length=30, choices=Provider.choices)
    status = models.CharField(max_length=30, choices=Status.choices, default=Status.DISCONNECTED)
    account_email = models.EmailField(blank=True)
    enabled_scopes = models.JSONField(default=list, blank=True)
    granted_scopes = models.JSONField(default=list, blank=True)
    access_token = EncryptedTextField(blank=True)
    refresh_token = EncryptedTextField(blank=True)
    token_expires_at = models.DateTimeField(null=True, blank=True)
    oauth_state = models.CharField(max_length=120, blank=True)
    send_email_enabled = models.BooleanField(default=False)
    read_email_enabled = models.BooleanField(default=False)
    calendar_enabled = models.BooleanField(default=False)
    file_storage_enabled = models.BooleanField(default=False)
    default_folder = models.CharField(max_length=180, blank=True)
    notes = models.TextField(blank=True)
    connected_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["provider"]
        constraints = [
            models.UniqueConstraint(fields=["practice", "provider"], name="unique_external_integration_per_practice_provider"),
        ]

    def clean(self):
        errors = {}
        if self.provider != self.Provider.GOOGLE and (self.send_email_enabled or self.read_email_enabled or self.calendar_enabled):
            errors["provider"] = "Only Google can be used for Gmail or Calendar features."
        if errors:
            raise ValidationError(errors)

    def disconnect(self):
        self.status = self.Status.DISCONNECTED
        self.account_email = ""
        self.enabled_scopes = []
        self.granted_scopes = []
        self.access_token = ""
        self.refresh_token = ""
        self.token_expires_at = None
        self.oauth_state = ""
        self.connected_at = None

    def __str__(self):
        return f"{self.practice.name} - {self.get_provider_display()}"


class EarlyAccessInvitation(models.Model):
    slot = models.PositiveSmallIntegerField(unique=True)
    email = models.EmailField()
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    redeemed_at = models.DateTimeField(null=True, blank=True)
    practice = models.OneToOneField(Practice, null=True, blank=True, on_delete=models.PROTECT)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(slot__gte=1, slot__lte=10), name="early_access_ten_slots")]


class FoundingTherapistInvitation(models.Model):
    """Separate six-month campaign; legacy twelve-month invitations stay unchanged."""
    slot = models.PositiveSmallIntegerField(unique=True)
    email = models.EmailField(blank=True)
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    redeemed_at = models.DateTimeField(null=True, blank=True)
    practice = models.OneToOneField(Practice, null=True, blank=True, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(slot__gte=1, slot__lte=50), name='founding_offer_fifty_slots'),
            models.UniqueConstraint(models.functions.Lower('email'), condition=~models.Q(email=''), name='founding_offer_unique_email'),
        ]
