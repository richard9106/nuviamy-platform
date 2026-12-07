"""Administrative projections: never render clinical objects or unrestricted forms."""
from django.utils.translation import gettext_lazy as ui_text
from apps.accounts.localized_forms import InterfaceFormMixin
from django import forms
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect
from django.views import View

from apps.appointments.forms import AppointmentForm
from apps.appointments.models import Appointment
from apps.appointments.google_calendar import sync_appointment_to_google, delete_google_event_for_appointment
from apps.audit.models import AuditLog
from apps.audit.utils import log_audit_event
from apps.billing.forms import PaymentForm
from apps.billing.models import Invoice
from apps.clients.models import Client
from apps.portal.forms import ClientPortalAccessForm, suggest_portal_username
from apps.portal.models import ClientIntakeAssignment, ClientPortalAccess
from .access import get_practice_for_user
from .assistant_access import assistant_permission
from .invitations import send_account_access_email


class ContactForm(InterfaceFormMixin, forms.ModelForm):
    class Meta:
        model = Client
        fields = ['first_name', 'last_name', 'email', 'phone', 'primary_therapist']

    def __init__(self, *args, practice, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.practice = practice
        self.fields['primary_therapist'].queryset = practice.therapists.filter(user__is_active=True)


class SchedulingForm(AppointmentForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Never accept or render appointment notes, status overrides or room links.
        allowed = {'client', 'therapist', 'starts_at', 'ends_at', 'session_kind', 'appointment_type', 'location'}
        for field in list(self.fields):
            if field not in allowed:
                self.fields.pop(field)
        self.fields['therapist'].queryset = self.fields['therapist'].queryset.filter(user__is_active=True)

    def clean(self):
        # Assistants schedule a single session. No hidden recurring payloads.
        return forms.ModelForm.clean(self)


class AssistantView(LoginRequiredMixin, View):
    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            if getattr(getattr(request.user, 'nuvia_profile', None), 'role', None) != 'assistant':
                raise PermissionDenied
            self.practice = get_practice_for_user(request.user)
        return super().dispatch(request, *args, **kwargs)

    def require(self, resource, action):
        if not assistant_permission(self.request.user, resource, action):
            raise PermissionDenied

    def page(self, form=None, title='Administrative workspace', **context):
        readonly = getattr(self.request, 'subscription_access', {}).get('mode') == 'readonly'
        permissions = {key: {action: (not readonly or action == 'view') and assistant_permission(self.request.user, key, action)
            for action in ('view', 'create', 'edit')} for key in ('clients', 'appointments', 'intake', 'billing')}
        from django.template.response import TemplateResponse
        return TemplateResponse(self.request, 'accounts/assistant.html', {
            'practice': self.practice, 'assistant_permissions': permissions,
            'form': form, 'page_title': title, 'administrative_readonly': readonly, **context})

    def audit(self, obj, created=False):
        log_audit_event(self.request, AuditLog.Action.CREATE if created else AuditLog.Action.UPDATE,
            obj._meta.label, obj.pk, practice=self.practice,
            metadata={'event': 'assistant_administrative_update'})


class AssistantWorkspaceView(AssistantView):
    def get(self, request):
        query = request.GET.get('q', '').strip()[:100]
        context = {'query': query}
        if assistant_permission(request.user, 'clients', 'view'):
            contacts = Client.objects.filter(practice=self.practice)
            if query:
                contacts = contacts.filter(Q(first_name__icontains=query) | Q(last_name__icontains=query))
            context['contacts'] = contacts.values('id', 'first_name', 'last_name', 'email', 'phone').order_by('last_name')[:100]
        if assistant_permission(request.user, 'appointments', 'view'):
            from django.utils import timezone
            context['sessions'] = Appointment.objects.filter(practice=self.practice, ends_at__gte=timezone.now()).values(
                'id', 'client__first_name', 'client__last_name', 'therapist__user__first_name', 'starts_at', 'status').order_by('starts_at')[:100]
        if assistant_permission(request.user, 'intake', 'view'):
            context['assignments'] = ClientIntakeAssignment.objects.filter(practice=self.practice).values(
                'client__first_name', 'client__last_name', 'status', 'created_at').order_by('-created_at')[:100]
        if assistant_permission(request.user, 'billing', 'view'):
            context['invoices'] = Invoice.objects.filter(practice=self.practice).values(
                'invoice_number', 'client__first_name', 'client__last_name', 'amount', 'status').order_by('-created_at')[:100]
        return self.page(**context)


class AssistantContactView(AssistantView):
    def handle(self, request, pk=None):
        self.require('clients', 'edit' if pk else 'create')
        obj = get_object_or_404(Client, pk=pk, practice=self.practice) if pk else None
        form = ContactForm(request.POST if request.method == 'POST' else None, instance=obj, practice=self.practice)
        if request.method == 'POST' and form.is_valid():
            with transaction.atomic():
                obj = form.save(commit=False)
                if pk:
                    obj.save(update_fields=[*ContactForm.Meta.fields, 'updated_at'])
                else:
                    obj.save()
                self.audit(obj, created=pk is None)
            messages.success(request, ui_text('Contact saved.'))
            return redirect('assistant_workspace')
        return self.page(form, 'Edit contact' if pk else 'Create contact')
    get = post = handle


class AssistantAppointmentView(AssistantView):
    def handle(self, request, pk=None):
        self.require('appointments', 'edit' if pk else 'create')
        obj = get_object_or_404(Appointment, pk=pk, practice=self.practice) if pk else None
        if obj and obj.status != Appointment.Status.SCHEDULED:
            raise PermissionDenied('Only scheduled sessions can be rescheduled.')
        form = SchedulingForm(request.POST if request.method == 'POST' else None,
            instance=obj, practice=self.practice)
        if request.method == 'POST' and form.is_valid():
            try:
                with transaction.atomic():
                    obj = form.save(commit=False)
                    obj.full_clean()
                    if pk:
                        obj.save(update_fields=[*form.fields, 'updated_at'])
                    else:
                        obj.save()
                    self.audit(obj, created=pk is None)
            except ValidationError as error:
                form.add_error(None, ' '.join(error.messages))
            else:
                sync_appointment_to_google(obj)
                messages.success(request, ui_text('Session saved.'))
                return redirect('assistant_workspace')
        return self.page(form, 'Reschedule session' if pk else 'Schedule session')
    get = post = handle


class AssistantCancelView(AssistantView):
    def post(self, request, pk):
        self.require('appointments', 'edit')
        with transaction.atomic():
            obj = get_object_or_404(Appointment.objects.select_for_update(), pk=pk, practice=self.practice)
            if obj.status != Appointment.Status.SCHEDULED:
                raise PermissionDenied
            obj.status = Appointment.Status.CANCELLED
            obj.save(update_fields=['status', 'updated_at'])
            self.audit(obj)
        try:
            delete_google_event_for_appointment(obj)
        except Exception:
            messages.warning(request, ui_text('Cancelled. External calendar removal needs follow-up.'))
        messages.success(request, ui_text('Session cancelled; its records are retained.'))
        return redirect('assistant_workspace')


class AssistantPortalInviteView(AssistantView):
    def post(self, request, pk):
        self.require('intake', 'create')
        self.require('clients', 'view')
        client = get_object_or_404(Client, pk=pk, practice=self.practice)
        if ClientPortalAccess.objects.filter(client=client, practice=self.practice).exists():
            messages.info(request, ui_text('Portal access already exists. Ask the owner to manage account recovery.'))
            return redirect('assistant_workspace')
        form = ClientPortalAccessForm({'client': client.pk, 'username': suggest_portal_username(client),
            'email': client.email, 'is_active': True}, practice=self.practice)
        if not form.is_valid():
            messages.error(request, ui_text('Invitation unavailable. Check the email address with the practice owner.'))
            return redirect('assistant_workspace')
        with transaction.atomic():
            access = form.save()
            self.audit(access, created=True)
        try:
            sent = send_account_access_email(request, access.user)
        except Exception:
            sent = False
        messages.success(request, ui_text('Portal invitation sent.')) if sent else messages.warning(request,
            ui_text('Portal account created, but email delivery failed. Ask the owner to resend the invitation.'))
        return redirect('assistant_workspace')


class AssistantPaymentView(AssistantView):
    def handle(self, request):
        self.require('billing', 'create')
        form = PaymentForm(request.POST if request.method == 'POST' else None, practice=self.practice)
        if request.method == 'POST' and form.is_valid():
            with transaction.atomic():
                invoice = Invoice.objects.select_for_update().get(pk=form.cleaned_data['invoice'].pk, practice=self.practice)
                cap = invoice.balance_due
                if invoice.billing_type == 'insurance':
                    cap = invoice.insurance_balance_due if form.cleaned_data['method'] == 'insurance' else invoice.client_balance_due
                if form.cleaned_data['amount'] > cap:
                    form.add_error('amount', ui_text('The available balance changed. Review the payment allocation.'))
                else:
                    payment = form.save()
                    if invoice.balance_due <= 0:
                        invoice.status = Invoice.Status.PAID
                        invoice.paid_at = payment.paid_at
                        invoice.save(update_fields=['status', 'paid_at', 'updated_at'])
                    self.audit(payment, created=True)
                    messages.success(request, ui_text('Payment recorded.'))
                    return redirect('assistant_workspace')
        return self.page(form, 'Record payment')
    get = post = handle
