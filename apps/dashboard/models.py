from django.utils.translation import gettext_lazy as ui_text
from django.conf import settings
from django.db import models
import uuid

from apps.practices.models import Practice
from .fields import SupportEncryptedTextField


class SupportTicket(models.Model):
    class Topic(models.TextChoices):
        SETUP = 'setup', ui_text('Practice setup')
        BILLING = 'billing', ui_text('Billing or payments')
        INTEGRATIONS = 'integrations', ui_text('Google Calendar or Stripe')
        TECHNICAL = 'technical', ui_text('Technical issue')
        OTHER = 'other', ui_text('Other')
        EARLY_ACCESS = 'early_access', ui_text('Founding therapist application')

    class Status(models.TextChoices):
        OPEN = 'open', ui_text('Open')
        CLOSED = 'closed', ui_text('Closed')

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    requester = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                 on_delete=models.PROTECT, related_name='support_tickets')
    practice = models.ForeignKey(Practice, null=True, blank=True, on_delete=models.PROTECT)
    contact_name = SupportEncryptedTextField(blank=True)
    contact_email = SupportEncryptedTextField()
    topic = models.CharField(max_length=20, choices=Topic.choices)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.OPEN)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'Support request {self.pk}'


class SupportMessage(models.Model):
    ticket = models.ForeignKey(SupportTicket, on_delete=models.PROTECT, related_name='messages')
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT)
    is_operator = models.BooleanField(default=False)
    body = SupportEncryptedTextField(max_length=4000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'pk']

    def __str__(self):
        return f'Support message {self.pk}'


class Customer(models.Model):
    name = models.CharField(max_length=140)
    email = models.EmailField(unique=True)
    segment = models.CharField(max_length=60, default='standard')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class Product(models.Model):
    name = models.CharField(max_length=140)
    sku = models.CharField(max_length=40, unique=True)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    active = models.BooleanField(default=True)

    def __str__(self):
        return self.name


class Sale(models.Model):
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='sales')
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='sales')
    quantity = models.PositiveIntegerField(default=1)
    total = models.DecimalField(max_digits=12, decimal_places=2)
    sold_at = models.DateTimeField()

    class Meta:
        ordering = ['-sold_at']


class OperationalEvent(models.Model):
    class Level(models.TextChoices):
        INFO = 'info', ui_text('Info')
        WARNING = 'warning', ui_text('Warning')
        ERROR = 'error', ui_text('Error')

    level = models.CharField(max_length=20, choices=Level.choices, default=Level.INFO)
    title = models.CharField(max_length=160)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class Task(models.Model):
    class Priority(models.TextChoices):
        LOW = 'low', ui_text('Low')
        NORMAL = 'normal', ui_text('Normal')
        HIGH = 'high', ui_text('High')

    class Status(models.TextChoices):
        OPEN = 'open', ui_text('Open')
        IN_PROGRESS = 'in_progress', ui_text('In progress')
        DONE = 'done', ui_text('Done')

    practice = models.ForeignKey(Practice, on_delete=models.CASCADE, related_name='tasks')
    title = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    due_date = models.DateField(null=True, blank=True)
    priority = models.CharField(max_length=12, choices=Priority.choices, default=Priority.NORMAL)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    assignee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='assigned_nuvia_tasks')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='created_nuvia_tasks')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['status', 'due_date', '-created_at']
        indexes = [models.Index(fields=['practice', 'status', 'due_date'])]

    def __str__(self):
        return self.title


class WebsiteMetric(models.Model):
    """No visitor IDs, IP addresses, URLs, user agents or personal records."""
    day = models.DateField()
    source = models.CharField(max_length=20)
    event = models.CharField(max_length=20)
    count = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['day', 'source', 'event'], name='unique_daily_website_metric')]


class FirstSessionJourney(models.Model):
    """Personal workflow pointers, never copies of clinical content."""
    practice = models.ForeignKey(Practice, on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    client = models.ForeignKey('clients.Client', null=True, blank=True, on_delete=models.SET_NULL)
    appointment = models.ForeignKey('appointments.Appointment', null=True, blank=True, on_delete=models.SET_NULL)
    setup_confirmed = models.BooleanField(default=False)
    skipped = models.JSONField(default=list, blank=True)
    hidden = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['practice', 'user'], name='unique_first_session_journey')]


class JourneyMetric(models.Model):
    """Daily action totals only: no user/client IDs, URLs or content."""
    day = models.DateField()
    event = models.CharField(max_length=24)
    count = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['day', 'event'], name='unique_daily_journey_metric')]


class BlogMetric(models.Model):
    """Aggregate public resource actions; never identities or clinical content."""
    day = models.DateField()
    article = models.CharField(max_length=100)
    source = models.CharField(max_length=20)
    event = models.CharField(max_length=20)
    count = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['day', 'article', 'source', 'event'], name='unique_daily_blog_metric')]
