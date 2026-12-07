from django.utils.translation import gettext_lazy as ui_text
from apps.dashboard.first_session import FirstSessionCaptureMixin
from urllib.parse import urlsplit, urlencode
from collections import OrderedDict
from datetime import date, timedelta

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models.deletion import ProtectedError
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import JsonResponse, Http404
from django.urls import reverse
from apps.clients.models import Client
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views import View
from django.views.generic import CreateView, DeleteView, ListView, UpdateView

from apps.accounts.access import ClientPortalRedirectMixin, PracticePermissionMixin, get_practice_for_user, has_practice_permission
from apps.audit.models import AuditLog
from apps.audit.utils import log_audit_event
from apps.appointments.workflow import SessionWorkflowMixin
from apps.appointments.access import scope_sessions
from .forms import DiagnosisForm, SessionNoteForm, TreatmentPlanForm
from .models import Diagnosis, SessionNote, TreatmentPlan


def session_origin_url(request):
    from apps.appointments.navigation import session_origin
    return session_origin(request)


def session_return_url(request):
    return session_origin_url(request) or reverse('appointments:list') + '?view=list'


def note_review_url(request, pk):
    origin = session_origin_url(request)
    params = {'next': origin} if origin else {}
    if request.GET.get('via') == 'notes':
        params.update(via='notes', appointment=request.GET.get('appointment', ''))
    return reverse('clinical:sign', args=[pk]) + ('?' + urlencode(params) if params else '')


class PracticeContextMixin(ClientPortalRedirectMixin):
    def get_practice(self):
        return get_practice_for_user(self.request.user)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        practice = self.get_practice()
        context['practice'] = practice
        if practice:
            context['note_clients'] = practice.clients.all()
            context['note_therapists'] = practice.therapists.select_related('user')
            from apps.appointments.access import manages_sessions
            if not manages_sessions(self.request.user):
                context['note_therapists'] = context['note_therapists'].filter(user=self.request.user)
            context['note_appointments'] = scope_sessions(practice.appointments.select_related('client', 'therapist__user'), self.request.user)
            context['note_treatment_plans'] = practice.treatment_plans.select_related('client')
        else:
            context['note_clients'] = []
            context['note_therapists'] = []
            context['note_appointments'] = []
            context['note_treatment_plans'] = []
        return context


class TreatmentPlanContextMixin(PracticeContextMixin):
    success_url = reverse_lazy('clinical:treatment_plans')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        practice = self.get_practice()
        if practice:
            context['plan_clients'] = practice.clients.all()
            context['plan_therapists'] = practice.therapists.select_related('user')
            context['diagnosis_options'] = practice.diagnoses.select_related('client').filter(active=True)
        else:
            context['plan_clients'] = []
            context['plan_therapists'] = []
            context['diagnosis_options'] = []
        context['today'] = timezone.localdate()
        return context


class SessionNoteListView(LoginRequiredMixin, PracticePermissionMixin, PracticeContextMixin, ListView):
    permission_resource = 'clinical'
    model = SessionNote
    template_name = 'clinical/list.html'
    context_object_name = 'notes'

    def get_note_filters(self):
        return {
            'q': self.request.GET.get('q', '').strip(),
            'client': self.request.GET.get('client', ''),
            'therapist': self.request.GET.get('therapist', ''),
            'appointment': self.request.GET.get('appointment', ''),
            'note_type': self.request.GET.get('note_type', ''),
            'status': self.request.GET.get('status', ''),
            'date_from': self.request.GET.get('date_from', ''),
            'date_to': self.request.GET.get('date_to', ''),
        }

    def get_queryset(self):
        practice = self.get_practice()
        if not practice:
            return SessionNote.objects.none()

        notes = (
            scope_sessions(SessionNote.objects.filter(practice=practice), self.request.user)
            .select_related('client', 'therapist__user', 'appointment', 'treatment_plan', 'signature')
            .order_by('client__last_name', 'client__first_name', '-updated_at', '-pk')
        )
        filters = self.get_note_filters()

        if filters['q']:
            notes = notes.filter(
                Q(content__icontains=filters['q'])
                | Q(treatment_progress__icontains=filters['q'])
                | Q(client__first_name__icontains=filters['q'])
                | Q(client__last_name__icontains=filters['q'])
                | Q(treatment_plan__title__icontains=filters['q'])
            )
        if filters['client'].isdigit():
            notes = notes.filter(client_id=filters['client'])
        if filters['therapist'].isdigit():
            notes = notes.filter(therapist_id=filters['therapist'])
        if filters['appointment'].isdigit():
            notes = notes.filter(appointment_id=filters['appointment'])
        valid_note_types = {choice for choice, _label in SessionNote.NoteType.choices}
        if filters['note_type'] in valid_note_types:
            notes = notes.filter(note_type=filters['note_type'])
        if filters['status'] == 'locked':
            notes = notes.filter(is_locked=True, signature__isnull=True)
        elif filters['status'] == 'signed':
            notes = notes.filter(signature__isnull=False)
        elif filters['status'] == 'draft':
            notes = notes.filter(is_locked=False)
        try:
            if filters['date_from']:
                notes = notes.filter(updated_at__date__gte=date.fromisoformat(filters['date_from']))
            if filters['date_to']:
                notes = notes.filter(updated_at__date__lte=date.fromisoformat(filters['date_to']))
        except ValueError:
            pass
        return notes

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        notes = list(context['notes'])
        groups = OrderedDict()
        for note in notes:
            group = groups.setdefault(note.client_id, {'client': note.client, 'notes': []})
            group['notes'].append(note)
        context['notes'] = notes
        context['note_groups'] = list(groups.values())
        context['note_filters'] = self.get_note_filters()
        context['note_type_choices'] = SessionNote.NoteType.choices
        return context


class SessionNoteCreateView(FirstSessionCaptureMixin, LoginRequiredMixin, PracticePermissionMixin, SessionWorkflowMixin, PracticeContextMixin, CreateView):
    permission_resource = 'clinical'
    permission_action = 'create'
    model = SessionNote
    form_class = SessionNoteForm
    template_name = 'clinical/form.html'
    success_url = reverse_lazy('clinical:list')

    def get_template_names(self):
        if self.request.headers.get('X-Requested-With') == 'XMLHttpRequest' and self.get_workflow_appointment():
            return ['clinical/partials/session_note_popup.html']
        return super().get_template_names()

    def form_invalid(self, form):
        response = super().form_invalid(form)
        if self.request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            response.status_code = 422
        return response

    def get_initial(self):
        initial = super().get_initial()
        appointment_id = self.request.GET.get('appointment', '')
        if appointment_id.isdigit() and len(appointment_id) < 19:
            from apps.appointments.models import Appointment
            appointment = scope_sessions(Appointment.objects.filter(practice=self.get_practice()), self.request.user).filter(pk=appointment_id).first()
            if appointment:
                initial.update(appointment=appointment.pk, client=appointment.client_id,
                               therapist=appointment.therapist_id, note_type='progress_note')
        return initial

    def get_success_url(self):
        if self.request.GET.get('session_list') == '1':
            return note_review_url(self.request, self.object.pk)
        return super().get_success_url()

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['practice'] = self.get_practice()
        kwargs['user'] = self.request.user
        kwargs['appointment'] = self.get_workflow_appointment()
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['form_title'] = 'New Clinical Note'
        context['form_heading'] = 'Document a client session'
        context['submit_label'] = 'Create note'
        return context

    def form_valid(self, form):
        response = super().form_valid(form)
        log_audit_event(
            self.request,
            AuditLog.Action.CREATE,
            'clinical.SessionNote',
            self.object.pk,
            practice=self.object.practice,
            metadata={
                'client_id': self.object.client_id,
                'appointment_id': self.object.appointment_id,
                'treatment_plan_id': self.object.treatment_plan_id,
            },
        )
        if self.request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({'redirect': self.get_success_url()})
        if self.request.GET.get('review') != '1':
            self.request._workspace_drawer_result = 'complete'
        return response


class SessionNoteUpdateView(LoginRequiredMixin, PracticePermissionMixin, PracticeContextMixin, UpdateView):
    permission_resource = 'clinical'
    permission_action = 'edit'
    model = SessionNote
    form_class = SessionNoteForm
    template_name = 'clinical/form.html'
    success_url = reverse_lazy('clinical:list')

    def get_queryset(self):
        practice = self.get_practice()
        if not practice:
            return SessionNote.objects.none()

        # Locked notes are finalized records. Excluding them here prevents direct
        # URL access and protects both GET and POST update attempts.
        return scope_sessions(SessionNote.objects.filter(practice=practice, is_locked=False), self.request.user)

    def get_success_url(self):
        if self.request.GET.get('review') == '1':
            return note_review_url(self.request, self.object.pk)
        return super().get_success_url()

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['practice'] = self.get_practice()
        kwargs['user'] = self.request.user
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['form_title'] = 'Edit Clinical Note'
        context['form_heading'] = 'Edit note details'
        context['submit_label'] = 'Save changes'
        context['show_delete_action'] = True
        return context

    def form_valid(self, form):
        try:
            response = super().form_valid(form)
        except ValidationError:
            self.request._audit_denied_reason = 'finalized_note_immutable'
            form.add_error(None, ui_text('This note has been finalized and can no longer be edited.'))
            return self.form_invalid(form)
        log_audit_event(
            self.request,
            AuditLog.Action.UPDATE,
            'clinical.SessionNote',
            self.object.pk,
            practice=self.object.practice,
            metadata={
                'client_id': self.object.client_id,
                'appointment_id': self.object.appointment_id,
                'treatment_plan_id': self.object.treatment_plan_id,
                'is_locked': self.object.is_locked,
            },
        )
        if self.request.GET.get('review') != '1':
            self.request._workspace_drawer_result = 'complete'
        return response


class SessionNoteDeleteView(LoginRequiredMixin, PracticePermissionMixin, PracticeContextMixin, DeleteView):
    permission_resource = 'clinical'
    permission_action = 'delete'
    model = SessionNote
    success_url = reverse_lazy('clinical:list')

    def get_queryset(self):
        practice = self.get_practice()
        if not practice:
            return SessionNote.objects.none()

        return scope_sessions(SessionNote.objects.filter(practice=practice, is_locked=False), self.request.user)

    def form_valid(self, form):
        note_id = self.object.pk
        practice = self.object.practice
        metadata = {
            'client_id': self.object.client_id,
            'appointment_id': self.object.appointment_id,
            'treatment_plan_id': self.object.treatment_plan_id,
        }
        try:
            response = super().form_valid(form)
        except ValidationError:
            self.request._audit_denied_reason = 'clinical_note_finalized'
            messages.error(self.request, ui_text('This note was finalized and cannot be deleted.'))
            return redirect('clinical:list')
        log_audit_event(
            self.request,
            AuditLog.Action.DELETE,
            'clinical.SessionNote',
            note_id,
            practice=practice,
            metadata=metadata,
        )
        return response


class TreatmentPlanListView(LoginRequiredMixin, PracticePermissionMixin, TreatmentPlanContextMixin, ListView):
    permission_resource = 'clinical'
    model = TreatmentPlan
    template_name = 'clinical/treatment_plans.html'
    context_object_name = 'plans'

    def get_plan_filters(self):
        return {
            'q': self.request.GET.get('q', '').strip(),
            'client': self.request.GET.get('client', ''),
            'therapist': self.request.GET.get('therapist', ''),
            'diagnosis': self.request.GET.get('diagnosis', ''),
            'status': self.request.GET.get('status', ''),
            'review_from': self.request.GET.get('review_from', ''),
            'review_to': self.request.GET.get('review_to', ''),
        }

    def get_queryset(self):
        practice = self.get_practice()
        if not practice:
            return TreatmentPlan.objects.none()
        plans = (
            TreatmentPlan.objects.filter(practice=practice)
            .select_related('client', 'therapist__user')
            .prefetch_related('diagnoses')
            .order_by('client__last_name', 'client__first_name', 'review_date', '-updated_at', '-pk')
        )
        filters = self.get_plan_filters()

        if filters['q']:
            plans = plans.filter(
                Q(title__icontains=filters['q'])
                | Q(goals__icontains=filters['q'])
                | Q(objectives__icontains=filters['q'])
                | Q(interventions__icontains=filters['q'])
                | Q(client__first_name__icontains=filters['q'])
                | Q(client__last_name__icontains=filters['q'])
                | Q(diagnoses__code__icontains=filters['q'])
                | Q(diagnoses__label__icontains=filters['q'])
            )
        if filters['client'].isdigit():
            plans = plans.filter(client_id=filters['client'])
        if filters['therapist'].isdigit():
            plans = plans.filter(therapist_id=filters['therapist'])
        if filters['diagnosis'].isdigit():
            plans = plans.filter(diagnoses__id=filters['diagnosis'])
        valid_statuses = {choice for choice, _label in TreatmentPlan.Status.choices}
        if filters['status'] in valid_statuses:
            plans = plans.filter(status=filters['status'])
        try:
            if filters['review_from']:
                plans = plans.filter(review_date__gte=date.fromisoformat(filters['review_from']))
            if filters['review_to']:
                plans = plans.filter(review_date__lte=date.fromisoformat(filters['review_to']))
        except ValueError:
            pass
        return plans.distinct()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        practice = self.get_practice()
        plans = list(context['plans'])
        groups = OrderedDict()
        for plan in plans:
            group = groups.setdefault(plan.client_id, {'client': plan.client, 'plans': []})
            group['plans'].append(plan)
        context['plans'] = plans
        context['plan_groups'] = list(groups.values())
        context['plan_filters'] = self.get_plan_filters()
        client_filter = context['plan_filters']['client']
        if practice and client_filter.isascii() and client_filter.isdigit() and len(client_filter) <= 18:
            context['diagnosis_options'] = context['diagnosis_options'].filter(client_id=client_filter)
        context['plan_status_choices'] = TreatmentPlan.Status.choices
        context['default_next_review_date'] = timezone.localdate() + timedelta(days=90)
        return context


class TreatmentPlanCreateView(LoginRequiredMixin, PracticePermissionMixin, TreatmentPlanContextMixin, CreateView):
    permission_resource = 'clinical'
    permission_action = 'create'
    model = TreatmentPlan
    form_class = TreatmentPlanForm
    template_name = 'clinical/form.html'

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['practice'] = self.get_practice()
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['form_title'] = 'New Treatment Plan'
        context['form_heading'] = 'Create a care plan'
        context['submit_label'] = 'Create plan'
        return context

    def form_valid(self, form):
        response = super().form_valid(form)
        log_audit_event(
            self.request,
            AuditLog.Action.CREATE,
            'clinical.TreatmentPlan',
            self.object.pk,
            practice=self.object.practice,
            metadata={'client_id': self.object.client_id, 'status': self.object.status},
        )
        return response


class TreatmentPlanUpdateView(LoginRequiredMixin, PracticePermissionMixin, TreatmentPlanContextMixin, UpdateView):
    permission_resource = 'clinical'
    permission_action = 'edit'
    model = TreatmentPlan
    form_class = TreatmentPlanForm
    template_name = 'clinical/form.html'

    def get_queryset(self):
        practice = self.get_practice()
        if not practice:
            return TreatmentPlan.objects.none()
        return TreatmentPlan.objects.filter(practice=practice)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['practice'] = self.get_practice()
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['form_title'] = 'Edit Treatment Plan'
        context['form_heading'] = 'Edit care plan details'
        context['submit_label'] = 'Save changes'
        return context

    def form_valid(self, form):
        response = super().form_valid(form)
        log_audit_event(
            self.request,
            AuditLog.Action.UPDATE,
            'clinical.TreatmentPlan',
            self.object.pk,
            practice=self.object.practice,
            metadata={'client_id': self.object.client_id, 'status': self.object.status},
        )
        return response


class TreatmentPlanDeleteView(LoginRequiredMixin, PracticePermissionMixin, TreatmentPlanContextMixin, DeleteView):
    permission_resource = 'clinical'
    permission_action = 'delete'
    model = TreatmentPlan

    def get_queryset(self):
        practice = self.get_practice()
        if not practice:
            return TreatmentPlan.objects.none()
        return TreatmentPlan.objects.filter(practice=practice)

    def form_valid(self, form):
        plan_id = self.object.pk
        practice = self.object.practice
        metadata = {'client_id': self.object.client_id, 'status': self.object.status}
        try:
            response = super().form_valid(form)
        except ProtectedError:
            self.request._audit_denied_reason = 'clinical_record_retained'
            messages.error(self.request, ui_text('This plan is referenced by clinical notes and must be retained. Update its status instead.'))
            return redirect('clinical:treatment_plans')
        log_audit_event(
            self.request,
            AuditLog.Action.DELETE,
            'clinical.TreatmentPlan',
            plan_id,
            practice=practice,
            metadata=metadata,
        )
        return response


class TreatmentPlanCompleteReviewView(LoginRequiredMixin, PracticePermissionMixin, TreatmentPlanContextMixin, View):
    permission_resource = 'clinical'
    permission_action = 'edit'
    def post(self, request, *args, **kwargs):
        practice = self.get_practice()
        if not practice:
            return redirect('clinical:treatment_plans')

        plan = get_object_or_404(TreatmentPlan, pk=kwargs['pk'], practice=practice)
        next_review_date = request.POST.get('next_review_date')
        plan.status = TreatmentPlan.Status.ACTIVE
        if next_review_date:
            parsed_review_date = parse_date(next_review_date)
            if not parsed_review_date:
                return redirect('clinical:treatment_plans')
            plan.review_date = parsed_review_date
        else:
            plan.review_date = timezone.localdate() + timedelta(days=90)
        plan.full_clean()
        plan.save(update_fields=['status', 'review_date', 'updated_at'])
        log_audit_event(
            request,
            AuditLog.Action.UPDATE,
            'clinical.TreatmentPlan',
            plan.pk,
            practice=plan.practice,
            metadata={'client_id': plan.client_id, 'status': plan.status, 'review_date': plan.review_date.isoformat()},
        )
        return redirect('clinical:treatment_plans')


class SessionNoteAppointmentsView(LoginRequiredMixin, PracticePermissionMixin, PracticeContextMixin, View):
    permission_resource = 'clinical'
    permission_action = 'view'

    def get(self, request, client_pk):
        if not 0 < client_pk <= 9223372036854775807:
            raise Http404
        client = get_object_or_404(Client, pk=client_pk, practice=self.get_practice())
        from apps.appointments.models import Appointment
        from django.utils.formats import date_format
        appointments = scope_sessions(Appointment.objects.filter(client=client).select_related('therapist__user'), request.user).order_by('-starts_at', '-pk')
        return JsonResponse({'appointments': [
            {'id': appointment.pk, 'label': '{} · {} · {}'.format(
                date_format(timezone.localtime(appointment.starts_at), 'M j, Y · g:i A'),
                appointment.therapist.user.get_full_name() or appointment.therapist.user.username,
                appointment.get_status_display())}
            for appointment in appointments
        ]})


class DiagnosisOptionsView(LoginRequiredMixin, PracticePermissionMixin, PracticeContextMixin, View):
    permission_resource = 'clinical'

    def get(self, request, client_pk):
        if not 0 < client_pk <= 9223372036854775807:
            raise Http404
        client = get_object_or_404(Client, pk=client_pk, practice=self.get_practice())
        diagnoses = Diagnosis.objects.filter(client=client, practice=client.practice)
        return JsonResponse({'diagnoses': list(diagnoses.values('id', 'code', 'label', 'active'))})


class PatientDiagnosisMixin:
    def form_invalid(self, form):
        patient = self.get_patient()
        if (self.request.POST.get('return_to_patient') == '1' and patient
                and has_practice_permission(self.request.user, 'clients', 'view')
                and has_practice_permission(self.request.user, 'clinical', 'view')):
            from apps.clients.views import ClientDetailView
            view = ClientDetailView()
            view.setup(self.request, pk=patient.pk)
            view.object = view.get_object()
            context = view.get_context_data()
            if getattr(self, 'object', None):
                form.auto_id = f'diagnosis-edit-{self.object.pk}-%s'
                context['diagnosis_edit_forms'] = [
                    (diagnosis, form if diagnosis.pk == self.object.pk else existing)
                    for diagnosis, existing in context.get('diagnosis_edit_forms', [])
                ]
                context['diagnosis_modal_id'] = f'diagnosis-edit-{self.object.pk}'
            else:
                form.auto_id = 'diagnosis-create-%s'
                context['diagnosis_create_form'] = form
                context['diagnosis_modal_id'] = 'diagnosis-create-modal'
            return render(self.request, 'clients/detail.html', context)
        return super().form_invalid(form)

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, ui_text('Diagnosis saved to the patient record.'))
        return response

    def get_patient(self):
        if getattr(self, 'object', None):
            return self.object.client
        value = self.request.GET.get('client')
        if value:
            if not value.isascii() or not value.isdigit() or len(value) > 18:
                raise Http404
            return get_object_or_404(Client, pk=value, practice=self.get_practice())

    def get_initial(self):
        initial = super().get_initial()
        patient = self.get_patient()
        if patient:
            initial['client'] = patient.pk
        return initial

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['patient'] = self.get_patient()
        return kwargs

    def get_success_url(self):
        if has_practice_permission(self.request.user, 'clients', 'view'):
            return reverse('clients:detail', args=[self.object.client_id]) + '?tab=clinical'
        return super().get_success_url()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['diagnosis_patient'] = self.get_patient()
        context['is_diagnosis_form'] = True
        return context


class DiagnosisCreateView(LoginRequiredMixin, PracticePermissionMixin, PatientDiagnosisMixin, TreatmentPlanContextMixin, CreateView):
    permission_resource = 'clinical'
    permission_action = 'create'
    model = Diagnosis
    form_class = DiagnosisForm
    template_name = 'clinical/form.html'

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['practice'] = self.get_practice()
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['form_title'] = 'New Diagnosis'
        context['form_heading'] = 'Add client diagnosis'
        context['submit_label'] = 'Add diagnosis'
        return context

    def form_valid(self, form):
        response = super().form_valid(form)
        log_audit_event(
            self.request,
            AuditLog.Action.CREATE,
            'clinical.Diagnosis',
            self.object.pk,
            practice=self.object.practice,
            metadata={'client_id': self.object.client_id, 'code': self.object.code},
        )
        return response


class DiagnosisUpdateView(LoginRequiredMixin, PracticePermissionMixin, PatientDiagnosisMixin, TreatmentPlanContextMixin, UpdateView):
    permission_resource = 'clinical'
    permission_action = 'edit'
    model = Diagnosis
    form_class = DiagnosisForm
    template_name = 'clinical/form.html'

    def get_queryset(self):
        practice = self.get_practice()
        if not practice:
            return Diagnosis.objects.none()
        return Diagnosis.objects.filter(practice=practice)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['practice'] = self.get_practice()
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['form_title'] = 'Edit Diagnosis'
        context['form_heading'] = 'Edit diagnosis details'
        context['submit_label'] = 'Save changes'
        return context

    def form_valid(self, form):
        response = super().form_valid(form)
        log_audit_event(
            self.request,
            AuditLog.Action.UPDATE,
            'clinical.Diagnosis',
            self.object.pk,
            practice=self.object.practice,
            metadata={'client_id': self.object.client_id, 'code': self.object.code, 'active': self.object.active},
        )
        return response


class DiagnosisDeleteView(LoginRequiredMixin, PracticePermissionMixin, TreatmentPlanContextMixin, DeleteView):
    permission_resource = 'clinical'
    permission_action = 'delete'
    model = Diagnosis

    def get_queryset(self):
        practice = self.get_practice()
        if not practice:
            return Diagnosis.objects.none()
        return Diagnosis.objects.filter(practice=practice)

    def form_valid(self, form):
        diagnosis_id = self.object.pk
        practice = self.object.practice
        metadata = {'client_id': self.object.client_id, 'code': self.object.code}
        response = super().form_valid(form)
        log_audit_event(
            self.request,
            AuditLog.Action.DELETE,
            'clinical.Diagnosis',
            diagnosis_id,
            practice=practice,
            metadata=metadata,
        )
        return response


class SessionNoteSignView(LoginRequiredMixin, PracticePermissionMixin, PracticeContextMixin, View):
    permission_resource = 'clinical'
    permission_action = 'view'

    def get_note(self, request, pk):
        return get_object_or_404(scope_sessions(SessionNote.objects.filter(practice=self.get_practice()), request.user).select_related('client', 'therapist__user', 'appointment', 'signature'), pk=pk)

    def get(self, request, pk):
        note = self.get_note(request, pk)
        responsible = note.therapist.user_id == request.user.pk and has_practice_permission(request.user, 'clinical', 'edit')
        blocked_reason = ''
        if not note.content.strip():
            blocked_reason = 'Add note content before signing.'
        elif note.appointment and note.appointment.ends_at > timezone.now():
            blocked_reason = 'Signing becomes available after this session ends.'
        return render(request, 'clinical/sign.html', {'note': note, 'review_digest': note.review_digest(),
            'next_url': session_return_url(request), 'navigation_next': session_origin_url(request), 'can_sign': responsible and not note.signed_at and not blocked_reason,
            'signature_blocked_reason': blocked_reason if responsible else '',
            'can_add_addendum': responsible and bool(note.signed_at),
            'addenda': note.addenda.all(),
            'new_addendum_id': request.GET.get('addendum', ''),
            'can_edit_draft': not note.is_locked and has_practice_permission(request.user, 'clinical', 'edit')})

    def post(self, request, pk):
        note = self.get_note(request, pk)
        if not has_practice_permission(request.user, 'clinical', 'edit') or note.therapist.user_id != request.user.pk:
            from django.core.exceptions import PermissionDenied
            raise PermissionDenied('Only the responsible therapist can sign.')
        if request.POST.get('confirm_signature') != 'on':
            messages.error(request, ui_text('Confirm that you reviewed this note before signing.'))
            return redirect(note_review_url(request, pk))
        try:
            note = note.sign(request.user, request.POST.get('review_digest', ''))
        except ValidationError as error:
            messages.error(request, error.messages[0])
            return redirect(note_review_url(request, pk))
        log_audit_event(request, AuditLog.Action.UPDATE, 'clinical.SessionNote', note.pk,
                        practice=note.practice, metadata={'event': 'signed', 'signed_by': request.user.pk, 'digest': note.signature_digest})
        messages.success(request, ui_text('Note signed. Its content is now read-only.'))
        return redirect(note_review_url(request, pk))


class SessionNoteAddendumView(SessionNoteSignView):
    """Review a signed payload before creating an immutable addendum."""
    def render_form(self, request, note, form, **extra):
        return render(request, 'clinical/addendum.html', {'note': note, 'form': form, 'practice': self.get_practice(),
            'review_url': note_review_url(request, note.pk), 'navigation_next': session_origin_url(request), **extra})

    def authorized_note(self, request, pk):
        from django.core.exceptions import PermissionDenied
        note = self.get_note(request, pk)
        if not has_practice_permission(request.user, 'clinical', 'edit') or note.therapist.user_id != request.user.pk:
            raise PermissionDenied('Only the responsible therapist can add an addendum.')
        if not note.signed_at:
            raise PermissionDenied('Sign the original note before adding an addendum.')
        return note

    def get(self, request, pk):
        from .forms import SessionNoteAddendumForm
        return self.render_form(request, self.authorized_note(request, pk), SessionNoteAddendumForm())

    @transaction.atomic
    def post(self, request, pk):
        from uuid import uuid4
        from django.core import signing
        from .forms import SessionNoteAddendumForm
        from .models import SessionNoteAddendum
        note = self.authorized_note(request, pk)
        form = SessionNoteAddendumForm(request.POST)
        if request.POST.get('action') == 'edit':
            form.is_valid()
            return self.render_form(request, note, form)
        if request.POST.get('action') == 'sign':
            try:
                data = signing.loads(request.POST.get('review_token', ''), salt='clinical.addendum', max_age=1800)
                if data['note'] != note.pk or data['user'] != request.user.pk or data['original'] != note.signature_digest:
                    raise signing.BadSignature()
            except (signing.BadSignature, KeyError, TypeError, ValueError):
                form.add_error(None, ui_text('This review expired or changed. Review the addendum again.'))
                return self.render_form(request, note, form)
            form = SessionNoteAddendumForm(data)
            if not form.is_valid():
                return self.render_form(request, note, form)
            if request.POST.get('confirm_signature') != 'on':
                form.add_error(None, ui_text('Confirm that you reviewed this addendum before signing.'))
                return self.render_form(request, note, form, review=data, review_token=request.POST['review_token'])
            addendum = SessionNoteAddendum(note=note, signed_by=request.user,
                signer_name=request.user.get_full_name() or request.user.get_username(),
                reason=data['reason'], content=data['content'], original_digest=data['original'], review_id=data['review_id'])
            addendum.digest = addendum.review_digest()
            # Repeated submissions of the same review do not create duplicate entries.
            SessionNote.objects.select_for_update(of=('self',)).get(pk=note.pk)
            saved, created = SessionNoteAddendum.objects.get_or_create(review_id=data['review_id'], defaults={
                f.name: getattr(addendum, f.name) for f in addendum._meta.fields if f.name not in {'id', 'review_id'}})
            if created:
                log_audit_event(request, AuditLog.Action.CREATE, 'clinical.SessionNoteAddendum', saved.pk,
                    practice=note.practice, metadata={'note_id': note.pk, 'event': 'addendum_signed', 'digest': saved.digest})
            messages.success(request, ui_text('Addendum signed. The original note remains unchanged.'))
            return redirect(note_review_url(request, pk) + ('&' if '?' in note_review_url(request, pk) else '?') + 'addendum=' + str(saved.pk) + '#addenda')
        if not form.is_valid():
            return self.render_form(request, note, form)
        data = dict(form.cleaned_data, note=note.pk, user=request.user.pk, original=note.signature_digest, review_id=str(uuid4()))
        return self.render_form(request, note, form, review=data,
            review_token=signing.dumps(data, salt='clinical.addendum', compress=True))
