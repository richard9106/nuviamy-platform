from django.utils.translation import gettext_lazy as ui_text
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class Invoice(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", ui_text("Draft")
        SENT = "sent", ui_text("Sent")
        PAID = "paid", ui_text("Paid")
        OVERDUE = "overdue", ui_text("Overdue")
        VOID = "void", ui_text("Void")

    practice = models.ForeignKey("practices.Practice", on_delete=models.CASCADE, related_name="invoices")
    client = models.ForeignKey("clients.Client", on_delete=models.CASCADE, related_name="invoices")
    appointment = models.ForeignKey(
        "appointments.Appointment",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="invoices",
    )
    package = models.ForeignKey(
        "billing.ServicePackage",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="invoices",
    )
    billing_type = models.CharField(max_length=12, choices=[('self_pay', 'Self-pay'), ('insurance', 'Insurance')], default='self_pay')
    insurance_payer = models.ForeignKey('billing.InsurancePayer', on_delete=models.PROTECT, null=True, blank=True, related_name='invoices')
    insurance_payer_name = models.CharField(max_length=140, blank=True)
    service_code = models.CharField(max_length=20, blank=True)
    insurance_state = models.CharField(max_length=2, blank=True)
    contracted_amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    client_responsibility = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    invoice_number = models.CharField(max_length=40)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    due_date = models.DateField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    published_by = models.ForeignKey(
        "auth.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="published_invoices",
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["practice", "invoice_number"], name="unique_invoice_number_per_practice"),
            models.CheckConstraint(condition=(~models.Q(billing_type='insurance') | models.Q(insurance_payer__isnull=False, client_responsibility__isnull=False, client_responsibility__gte=0, client_responsibility__lte=models.F('amount'))), name='insurance_invoice_valid_client_share')
        ]

    def clean(self):
        errors = {}
        if self.amount is not None and self.amount < Decimal("0.00"):
            errors["amount"] = "Invoice amount cannot be negative."
        if self.client_id and self.practice_id and self.client.practice_id != self.practice_id:
            errors["client"] = "Invoice client must belong to the same practice."
        if self.appointment_id:
            if self.appointment.practice_id != self.practice_id:
                errors["appointment"] = "Invoice appointment must belong to the same practice."
            if self.appointment.client_id != self.client_id:
                errors["appointment"] = "Invoice appointment must match the invoice client."
        if self.package_id:
            if self.package.practice_id != self.practice_id:
                errors["package"] = "Invoice package must belong to the same practice."
            if self.package.client_id != self.client_id:
                errors["package"] = "Invoice package must match the invoice client."
        if self.billing_type == 'insurance':
            if not self.insurance_payer_id:
                errors['client'] = 'An insurance invoice needs an identified payer.'
            elif self.insurance_payer.practice_id not in (None, self.practice_id):
                errors['client'] = 'Payer must belong to this practice.'
            if self.client_responsibility is None or self.client_responsibility < 0 or (self.amount is not None and self.client_responsibility > self.amount):
                errors['client_responsibility'] = 'Enter the confirmed client share between zero and the invoice total.'
        if self.status == self.Status.PAID and not self.paid_at:
            errors["paid_at"] = "Paid invoices must include paid_at."
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.invoice_number} - {self.client}"

    @property
    def payment_total(self):
        return self.payments.aggregate(total=models.Sum('amount'))['total'] or Decimal('0.00')

    @property
    def balance_due(self):
        return max(self.amount - self.payment_total, Decimal('0.00'))


    @property
    def insurance_responsibility(self):
        return self.amount - (self.client_responsibility or Decimal('0.00')) if self.billing_type == 'insurance' else Decimal('0.00')

    @property
    def client_balance_due(self):
        if self.billing_type != 'insurance':
            return self.balance_due
        paid = self.payments.exclude(method='insurance').aggregate(total=models.Sum('amount'))['total'] or Decimal('0.00')
        return max((self.client_responsibility or Decimal('0.00')) - paid, Decimal('0.00'))

    @property
    def insurance_balance_due(self):
        paid = self.payments.filter(method='insurance').aggregate(total=models.Sum('amount'))['total'] or Decimal('0.00')
        return max(self.insurance_responsibility - paid, Decimal('0.00'))


class ServicePackage(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", ui_text("Active")
        COMPLETED = "completed", ui_text("Completed")
        EXPIRED = "expired", ui_text("Expired")
        REFUNDED = "refunded", ui_text("Refunded")

    practice = models.ForeignKey("practices.Practice", on_delete=models.CASCADE, related_name="service_packages")
    client = models.ForeignKey("clients.Client", on_delete=models.CASCADE, related_name="service_packages")
    template = models.ForeignKey(
        "billing.SessionPackageTemplate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="service_packages",
    )
    name = models.CharField(max_length=120)
    sessions_purchased = models.PositiveIntegerField()
    sessions_used = models.PositiveIntegerField(default=0)
    total_price = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    purchased_at = models.DateField()
    expires_at = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-purchased_at", "-created_at"]

    @property
    def sessions_remaining(self):
        return max(self.sessions_purchased - self.sessions_used, 0)

    def clean(self):
        errors = {}
        if self.sessions_purchased <= 0:
            errors["sessions_purchased"] = "Package must include at least one session."
        if self.sessions_used > self.sessions_purchased:
            errors["sessions_used"] = "Used sessions cannot exceed purchased sessions."
        if self.total_price is not None and self.total_price < Decimal("0.00"):
            errors["total_price"] = "Package price cannot be negative."
        if self.client_id and self.practice_id and self.client.practice_id != self.practice_id:
            errors["client"] = "Package client must belong to the same practice."
        if self.template_id and self.practice_id and self.template.practice_id != self.practice_id:
            errors["template"] = "Package template must belong to the same practice."
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.name} - {self.client}"


class SessionPackageTemplate(models.Model):
    practice = models.ForeignKey("practices.Practice", on_delete=models.CASCADE, related_name="session_package_templates")
    name = models.CharField(max_length=120)
    sessions_included = models.PositiveIntegerField()
    price = models.DecimalField(max_digits=10, decimal_places=2)
    description = models.TextField(blank=True)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["practice", "name"], name="unique_session_package_template_per_practice")
        ]

    def clean(self):
        errors = {}
        if self.sessions_included <= 0:
            errors["sessions_included"] = "Template must include at least one session."
        if self.price is not None and self.price < Decimal("0.00"):
            errors["price"] = "Template price cannot be negative."
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.name} ({self.sessions_included} sessions)"


class InsurancePayer(models.Model):
    practice = models.ForeignKey(
        "practices.Practice",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="insurance_payers",
    )
    name = models.CharField(max_length=140)
    payer_id = models.CharField(max_length=80, blank=True)
    is_system_template = models.BooleanField(default=False)
    active = models.BooleanField(default=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["practice", "name"], name="unique_insurance_payer_per_practice"),
        ]

    def __str__(self):
        return self.name


class PracticeInsurancePayer(models.Model):
    practice = models.ForeignKey('practices.Practice', on_delete=models.CASCADE, related_name='payer_selections')
    payer = models.ForeignKey(InsurancePayer, on_delete=models.PROTECT, related_name='practice_selections')
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['practice', 'payer'], name='unique_practice_payer_selection')]


class InsuranceRate(models.Model):
    class ServiceCode(models.TextChoices):
        INTAKE = "90791", ui_text("90791 - Psychiatric diagnostic evaluation")
        PSYCHOTHERAPY_45 = "90834", ui_text("90834 - Psychotherapy, 45 minutes")
        PSYCHOTHERAPY_60 = "90837", ui_text("90837 - Psychotherapy, 60 minutes")
        FAMILY = "90847", ui_text("90847 - Family psychotherapy")
        GROUP = "90853", ui_text("90853 - Group psychotherapy")
        CRISIS = "90839", ui_text("90839 - Psychotherapy for crisis")
        OTHER = "other", ui_text("Other")

    practice = models.ForeignKey("practices.Practice", on_delete=models.CASCADE, related_name="insurance_rates")
    payer = models.ForeignKey(InsurancePayer, on_delete=models.CASCADE, related_name="rates")
    state = models.CharField(max_length=2)
    service_code = models.CharField(max_length=20, choices=ServiceCode.choices)
    service_label = models.CharField(max_length=160, blank=True)
    reimbursement_amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    active = models.BooleanField(default=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["state", "payer__name", "service_code"]
        constraints = [
            models.UniqueConstraint(fields=["practice", "payer", "state", "service_code"], name="unique_insurance_rate_per_state_service"),
        ]

    def clean(self):
        errors = {}
        if self.payer_id and self.practice_id and self.payer.practice_id and self.payer.practice_id != self.practice_id:
            errors["payer"] = "Insurance payer must be global or belong to the same practice."
        if self.reimbursement_amount is not None and self.reimbursement_amount < Decimal("0.00"):
            errors["reimbursement_amount"] = "Reimbursement amount cannot be negative."
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.payer} {self.state} {self.service_code}"


class PackageUsage(models.Model):
    class ChargeReason(models.TextChoices):
        COMPLETED = "completed", ui_text("Completed session")
        NO_SHOW = "no_show", ui_text("Approved no-show charge")

    package = models.ForeignKey(ServicePackage, on_delete=models.CASCADE, related_name="usages")
    appointment = models.OneToOneField("appointments.Appointment", on_delete=models.CASCADE, related_name="package_usage")
    quantity = models.PositiveIntegerField(default=1)
    charge_reason = models.CharField(max_length=20, choices=ChargeReason.choices, default=ChargeReason.COMPLETED)
    used_at = models.DateTimeField()
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-used_at"]

    def clean(self):
        errors = {}
        if self.quantity <= 0:
            errors["quantity"] = "Usage quantity must be greater than zero."
        if self.package_id and self.appointment_id:
            if self.package.status != ServicePackage.Status.ACTIVE:
                errors["package"] = "Only active packages can be used for sessions."
            if self.package.expires_at and self.package.expires_at < timezone.localdate():
                errors["package"] = "Expired packages cannot be used for sessions."
            if self.appointment.practice_id != self.package.practice_id:
                errors["appointment"] = "Usage appointment must belong to the same practice as the package."
            if self.appointment.client_id != self.package.client_id:
                errors["appointment"] = "Usage appointment must match the package client."
            if self.appointment.status == self.appointment.Status.CANCELLED:
                errors["appointment"] = "Cancelled appointments cannot consume package sessions."
            elif self.appointment.status == self.appointment.Status.SCHEDULED:
                errors["appointment"] = "Scheduled appointments cannot consume package sessions."
            elif self.appointment.status == self.appointment.Status.NO_SHOW and self.charge_reason != self.ChargeReason.NO_SHOW:
                errors["charge_reason"] = "No-show appointments require an approved no-show charge reason."
            elif self.appointment.status == self.appointment.Status.COMPLETED and self.charge_reason != self.ChargeReason.COMPLETED:
                errors["charge_reason"] = "Completed appointments require a completed session charge reason."
            existing_usage = self.package.usages.exclude(pk=self.pk).aggregate(total=models.Sum("quantity"))["total"] or 0
            if existing_usage + self.quantity > self.package.sessions_purchased:
                errors["quantity"] = "Package does not have enough remaining sessions."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)
        used = self.package.usages.aggregate(total=models.Sum("quantity"))["total"] or 0
        self.package.sessions_used = used
        if used >= self.package.sessions_purchased and self.package.status == ServicePackage.Status.ACTIVE:
            self.package.status = ServicePackage.Status.COMPLETED
        self.package.save(update_fields=["sessions_used", "status", "updated_at"])

    def delete(self, *args, **kwargs):
        package = self.package
        result = super().delete(*args, **kwargs)
        used = package.usages.aggregate(total=models.Sum("quantity"))["total"] or 0
        package.sessions_used = used
        if package.status == ServicePackage.Status.COMPLETED and used < package.sessions_purchased:
            package.status = ServicePackage.Status.ACTIVE
        package.save(update_fields=["sessions_used", "status", "updated_at"])
        return result

    def __str__(self):
        return f"{self.package} used for {self.appointment} ({self.get_charge_reason_display()})"


class Payment(models.Model):
    class Method(models.TextChoices):
        CASH = "cash", ui_text("Cash")
        CARD = "card", ui_text("Card")
        ACH = "ach", ui_text("ACH")
        INSURANCE = "insurance", ui_text("Insurance")
        OTHER = "other", ui_text("Other")

    practice = models.ForeignKey("practices.Practice", on_delete=models.CASCADE, related_name="payments")
    client = models.ForeignKey("clients.Client", on_delete=models.CASCADE, related_name="payments")
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="payments")
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    method = models.CharField(max_length=20, choices=Method.choices, default=Method.CARD)
    external_payment_id = models.CharField(max_length=120, blank=True)
    paid_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-paid_at"]

    def clean(self):
        errors = {}
        if self.amount is not None and self.amount <= Decimal("0.00"):
            errors["amount"] = "Payment amount must be greater than zero."
        if self.client_id and self.practice_id and self.client.practice_id != self.practice_id:
            errors["client"] = "Payment client must belong to the same practice."
        if self.invoice_id:
            if self.invoice.practice_id != self.practice_id:
                errors["invoice"] = "Payment invoice must belong to the same practice."
            if self.invoice.client_id != self.client_id:
                errors["invoice"] = "Payment invoice must match the payment client."
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.client} payment {self.amount}"


class PracticeSubscription(models.Model):
    BILLABLE_ROLES = {"owner", "admin", "therapist"}

    class Plan(models.TextChoices):
        SOLO = "solo", ui_text("Solo Therapist")
        GROUP = "group", ui_text("Group Practice")
        CLINIC = "clinic", ui_text("Clinic")

    class BillingPeriod(models.TextChoices):
        MONTHLY = "monthly", ui_text("Monthly")
        YEARLY = "yearly", ui_text("Yearly")

    class Status(models.TextChoices):
        INCOMPLETE = "incomplete", ui_text("Incomplete")
        TRIALING = "trialing", ui_text("Trialing")
        ACTIVE = "active", ui_text("Active")
        PAST_DUE = "past_due", ui_text("Past Due")
        CANCELED = "canceled", ui_text("Canceled")
        UNPAID = "unpaid", ui_text("Unpaid")

    practice = models.OneToOneField("practices.Practice", on_delete=models.CASCADE, related_name="subscription")
    plan = models.CharField(max_length=20, choices=Plan.choices)
    billing_period = models.CharField(max_length=20, choices=BillingPeriod.choices)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.INCOMPLETE)
    stripe_customer_id = models.CharField(max_length=120, blank=True)
    stripe_subscription_id = models.CharField(max_length=120, blank=True)
    stripe_price_id = models.CharField(max_length=120, blank=True)
    stripe_checkout_session_id = models.CharField(max_length=255, blank=True)
    current_period_end = models.DateTimeField(null=True, blank=True)
    cancel_at_period_end = models.BooleanField(default=False)
    cancel_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    cancellation_access_until = models.DateTimeField(null=True, blank=True)
    payment_failed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["practice__name"]

    @property
    def is_active(self):
        return self.status == self.Status.ACTIVE

    @property
    def cancellation_scheduled(self):
        return self.status in {self.Status.ACTIVE, self.Status.TRIALING, self.Status.PAST_DUE} and bool(self.cancel_at_period_end or self.cancel_at)

    @property
    def cancellation_effective_at(self):
        return self.cancel_at or (self.current_period_end if self.cancel_at_period_end else None)

    @property
    def cancellation_access_date(self):
        from datetime import timedelta, timezone
        if self.cancellation_access_until:
            return (self.cancellation_access_until.astimezone(timezone.utc) - timedelta(seconds=1)).date()
        return None

    @property
    def internal_user_limit(self):
        return None

    @classmethod
    def internal_user_limit_for_plan(cls, plan):
        return None

    @property
    def internal_user_count(self):
        return self.billable_user_count()

    @property
    def internal_user_slots_remaining(self):
        return None

    @classmethod
    def billable_user_count_for_practice(cls, practice, exclude_profile_id=None):
        profiles = practice.user_profiles.filter(user__is_active=True)
        if exclude_profile_id:
            profiles = profiles.exclude(pk=exclude_profile_id)
        clinical_seats = profiles.filter(role__in=cls.BILLABLE_ROLES).count()
        assistants = profiles.filter(role="assistant").count()
        return max(clinical_seats, 1) + max(assistants - 1, 0)

    def billable_user_count(self, exclude_profile_id=None):
        return self.billable_user_count_for_practice(self.practice, exclude_profile_id=exclude_profile_id)

    def can_add_internal_user(self, exclude_profile_id=None):
        return True

    def __str__(self):
        return f"{self.practice} - {self.get_plan_display()} ({self.get_status_display()})"
