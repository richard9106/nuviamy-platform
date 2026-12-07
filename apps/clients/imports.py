"""Two-step contact import. No files, contact payloads or previews are persisted."""
from django.utils.translation import gettext_lazy as ui_text
from apps.accounts.localized_forms import InterfaceFormMixin
import csv
import io
import json

from cryptography.fernet import InvalidToken
from django import forms
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import redirect
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.generic import TemplateView

from apps.accounts.access import ClientPortalRedirectMixin, PracticePermissionMixin, get_practice_for_user
from apps.audit.models import AuditLog
from apps.audit.utils import log_audit_event
from apps.practices.fields import get_fernet
from apps.practices.models import Practice
from .models import Client

COLUMNS = ('first_name', 'last_name', 'email', 'phone')


class ContactUploadForm(InterfaceFormMixin, forms.Form):
    file = forms.FileField(label='Contact CSV', widget=forms.FileInput(attrs={'accept': '.csv,text/csv'}))

    def clean_file(self):
        upload = self.cleaned_data['file']
        if upload.size > 512 * 1024:
            raise forms.ValidationError(ui_text('Use a CSV smaller than 512 KB, with up to 500 contacts.'))
        return upload


def read_contacts(upload, practice):
    try:
        reader = csv.DictReader(io.StringIO(upload.read().decode('utf-8-sig'), newline=''), strict=True)
        if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValidationError(ui_text('Use unique column names from the sample CSV.'))
        if not {'first_name', 'last_name'}.issubset(reader.fieldnames) or set(reader.fieldnames) - set(COLUMNS):
            raise ValidationError(ui_text('Use first_name, last_name and optionally email and phone. Do not include clinical records.'))
        rows = []
        for number, row in enumerate(reader, 2):
            if len(rows) >= 500:
                raise ValidationError(ui_text('Import up to 500 contacts at a time.'))
            if None in row or any(value is None for value in row.values()):
                raise ValidationError(f'Row {number}: check the number of columns.')
            data = {field: row.get(field, '').strip() for field in COLUMNS}
            if not any(data.values()):
                continue
            record = Client(practice=practice, email_reminders_allowed=False, **data)
            try:
                record.full_clean()
            except ValidationError:
                raise ValidationError(f'Row {number}: first and last names are required; check field lengths and email format.')
            rows.append(data)
    except (UnicodeError, csv.Error):
        raise ValidationError(ui_text('Upload a valid UTF-8 CSV using the sample column names.'))
    if not rows:
        raise ValidationError(ui_text('The CSV has no contacts to import.'))
    return rows


def classify_contacts(practice, rows):
    """Conservatively skip matching emails OR names; never update an existing record."""
    known = Client.objects.filter(practice=practice).values_list('first_name', 'last_name', 'email')
    names, emails = set(), set()
    for first, last, email in known:
        names.add((first.strip().casefold(), last.strip().casefold()))
        if email:
            emails.add(email.strip().casefold())
    result = []
    for data in rows:
        name = (data['first_name'].casefold(), data['last_name'].casefold())
        email = data['email'].casefold()
        duplicate = name in names or bool(email and email in emails)
        result.append({'data': data, 'duplicate': duplicate})
        names.add(name)
        if email:
            emails.add(email)
    return result


@method_decorator(never_cache, name='dispatch')
class ContactImportView(LoginRequiredMixin, PracticePermissionMixin, ClientPortalRedirectMixin, TemplateView):
    permission_resource = 'clients'
    permission_action = 'create'
    template_name = 'clients/import.html'

    def get_practice(self):
        practice = get_practice_for_user(self.request.user)
        if not practice:
            raise Http404
        return practice

    def get(self, request, *args, **kwargs):
        self.get_practice()
        if request.GET.get('sample') == '1':
            response = HttpResponse('first_name,last_name,email,phone\nAlex,Morgan,alex@example.test,\n', content_type='text/csv')
            response['Content-Disposition'] = 'attachment; filename="nuviamy-contacts-sample.csv"'
            return response
        return self.render_to_response(self.get_context_data(form=ContactUploadForm()))

    def post(self, request, *args, **kwargs):
        practice = self.get_practice()
        form = ContactUploadForm(request.POST, request.FILES)
        if request.POST.get('action') == 'confirm':
            try:
                payload = json.loads(get_fernet().decrypt(request.POST.get('preview_token', '').encode(), ttl=900))
                if payload['user'] != request.user.pk or payload['practice'] != practice.pk:
                    raise ValueError
                with transaction.atomic():
                    Practice.objects.select_for_update().get(pk=practice.pk)
                    rows = classify_contacts(practice, payload['rows'])
                    created = 0
                    for row in rows:
                        if not row['duplicate']:
                            record = Client(practice=practice, email_reminders_allowed=False, **row['data'])
                            record.full_clean()
                            record.save()
                            log_audit_event(request, AuditLog.Action.CREATE, 'clients.Client', record.pk,
                                            practice=practice, metadata={'event': 'contact_csv_import'})
                            created += 1
                messages.success(request, f'{created} contacts imported; {len(rows) - created} duplicates skipped. No invitations or reminders were sent.')
                return redirect('clients:list')
            except (InvalidToken, ValueError, KeyError, TypeError, ValidationError, ImproperlyConfigured):
                form.add_error(None, ui_text('This preview is invalid or expired. Upload your CSV again; no contacts were imported.'))
        elif form.is_valid():
            try:
                rows = read_contacts(form.cleaned_data['file'], practice)
                preview = classify_contacts(practice, rows)
                token = get_fernet().encrypt(json.dumps({'user': request.user.pk, 'practice': practice.pk, 'rows': rows}).encode()).decode()
                return self.render_to_response(self.get_context_data(form=form, preview=preview,
                    preview_token=token, new_count=sum(not row['duplicate'] for row in preview),
                    duplicate_count=sum(row['duplicate'] for row in preview)))
            except ValidationError as exc:
                form.add_error('file', exc)
            except (ImproperlyConfigured, ValueError):
                form.add_error(None, ui_text('Contact import is temporarily unavailable. Please try again later.'))
        return self.render_to_response(self.get_context_data(form=form))
