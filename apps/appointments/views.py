from django.utils.translation import gettext_lazy as ui_text
from apps.dashboard.first_session import FirstSessionCaptureMixin
import calendar
import uuid
from urllib.parse import urlsplit
from datetime import date, datetime, time, timedelta, timezone as datetime_timezone

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.db.models import Q, Exists, OuterRef, Prefetch
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.http import JsonResponse
from django.utils.dateparse import parse_datetime
from django.urls import reverse, reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils import timezone
from django.views import View
from django.views.generic import CreateView, DeleteView, ListView, UpdateView

from apps.accounts.access import ClientPortalRedirectMixin, PracticePermissionMixin, get_practice_for_user
from apps.practices.models import ExternalIntegration
from apps.clients.models import Client
from apps.audit.models import AuditLog
from apps.audit.utils import log_audit_event
from .google_calendar import delete_google_event_for_appointment, sync_appointment_to_google
from .calendar_display import calendar_phase
from .models import Appointment, PracticeAvailabilityOverride, PracticeWorkingHour
from .access import scope_sessions, manages_sessions
from .forms import AppointmentForm, CalendarAvailabilityEditForm, PracticeAvailabilityOverrideForm, PracticeWorkingHourForm


def add_months(value, months):
    month = value.month - 1 + months
    year = value.year + month // 12
    month = month % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


class PracticeContextMixin(ClientPortalRedirectMixin):
    def get_practice(self):
        return get_practice_for_user(self.request.user)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        practice = self.get_practice()
        context['practice'] = practice
        context['client_therapists'] = practice.therapists.select_related('user') if practice else []
        context['google_calendar_connected'] = bool(practice and ExternalIntegration.objects.filter(
            practice=practice, provider=ExternalIntegration.Provider.GOOGLE,
            status=ExternalIntegration.Status.CONNECTED, calendar_enabled=True,
        ).exists())
        return context


class AppointmentListView(LoginRequiredMixin, PracticePermissionMixin, PracticeContextMixin, ListView):
    permission_resource = 'appointments'
    model = Appointment
    template_name = 'appointments/list.html'
    context_object_name = 'appointments'
    calendar_views = {'day', 'week', 'month', 'agenda', 'list'}
    calendar_start_hour = 7
    calendar_end_hour = 20
    calendar_hour_height = 72

    def get_paginate_by(self, queryset):
        return 25 if self.get_calendar_view() == 'list' else None

    def get_queryset(self):
        practice = self.get_practice()
        if not practice:
            return Appointment.objects.none()

        appointments = (
            scope_sessions(Appointment.objects.filter(practice=practice), self.request.user)
            .select_related('client', 'therapist__user')
            .order_by('starts_at')
        )
        filters = self.get_calendar_filters()
        if filters['q']:
            appointments = appointments.filter(
                Q(client__first_name__icontains=filters['q'])
                | Q(client__last_name__icontains=filters['q'])
                | Q(client__email__icontains=filters['q'])
            )
        if filters['therapist'].isdigit():
            appointments = appointments.filter(therapist_id=filters['therapist'])
        if filters['status'] in dict(Appointment.Status.choices):
            appointments = appointments.filter(status=filters['status'])
        if filters['session_kind'] in Appointment.SessionKind.values:
            appointments = appointments.filter(session_kind=filters['session_kind'])
        if filters['appointment_type'] in dict(Appointment.AppointmentType.choices):
            appointments = appointments.filter(appointment_type=filters['appointment_type'])
        if filters['sync_status'] in dict(Appointment.SyncStatus.choices):
            appointments = appointments.filter(sync_status=filters['sync_status'])
        if self.get_calendar_view() in {'list', 'agenda'}:
            from apps.clinical.models import SessionNote
            notes = SessionNote.objects.filter(appointment_id=OuterRef('pk')).exclude(note_type='treatment_plan')
            appointments = appointments.annotate(has_session_note=Exists(notes), has_signed_note=Exists(notes.filter(signature__isnull=False)))
        if self.get_calendar_view() == 'list':
            ended = Q(ends_at__lte=timezone.now())
            documentation = self.request.GET.get('documentation', '')
            if documentation == 'needs_attention':
                appointments = appointments.filter(ended, has_signed_note=False)
            elif documentation == 'signed':
                appointments = appointments.filter(has_signed_note=True)
            from django.utils.dateparse import parse_date
            for key, lookup in [('from', 'starts_at__date__gte'), ('to', 'starts_at__date__lte')]:
                value = self.request.GET.get(key, '')
                try:
                    parsed = parse_date(value)
                except ValueError:
                    parsed = None
                if parsed:
                    appointments = appointments.filter(**{lookup: parsed})
            appointments = appointments.prefetch_related(Prefetch('session_notes', queryset=SessionNote.objects.exclude(note_type='treatment_plan').select_related('signature').only('id', 'appointment_id', 'is_locked', 'signature__id', 'signature__note_id', 'signature__signed_at', 'signature__signed_by_id', 'signature__signer_name', 'signature__digest').order_by('-created_at'), to_attr='documentation_notes')).order_by('-starts_at', '-pk')
        return appointments

    def get_calendar_filters(self):
        return {
            'q': self.request.GET.get('q', '').strip(),
            'therapist': self.request.GET.get('therapist', ''),
            'status': self.request.GET.get('status', ''),
            'session_kind': self.request.GET.get('session_kind', ''),
            'appointment_type': self.request.GET.get('appointment_type', ''),
            'sync_status': self.request.GET.get('sync_status', ''),
        }

    def calendar_url(self, **updates):
        params = self.request.GET.copy()
        for key, value in updates.items():
            if value is None:
                params.pop(key, None)
            else:
                params[key] = value
        return '?' + params.urlencode()

    def get_calendar_month(self):
        month_value = self.request.GET.get('month')
        if month_value:
            try:
                return datetime.strptime(month_value, '%Y-%m').date().replace(day=1)
            except ValueError:
                pass
        return timezone.localdate().replace(day=1)

    def get_calendar_view(self):
        view = self.request.GET.get('view', 'week')
        return view if view in self.calendar_views else 'week'

    def get_anchor_date(self):
        date_value = self.request.GET.get('date') or timezone.localdate().isoformat()
        if date_value:
            try:
                return date.fromisoformat(date_value)
            except ValueError:
                pass
        return timezone.localdate()

    def get_period_navigation(self, view, anchor):
        if view == 'day':
            previous_value = (anchor - timedelta(days=1)).isoformat()
            next_value = (anchor + timedelta(days=1)).isoformat()
            return self.calendar_url(view='day', date=previous_value), self.calendar_url(view='day', date=next_value)
        if view in {'week', 'agenda'}:
            week_start = anchor - timedelta(days=anchor.weekday())
            return self.calendar_url(view=view, date=(week_start - timedelta(days=7)).isoformat()), self.calendar_url(view=view, date=(week_start + timedelta(days=7)).isoformat())
        month_start = anchor.replace(day=1)
        previous_month = (month_start - timedelta(days=1)).replace(day=1)
        next_month = (month_start.replace(day=28) + timedelta(days=4)).replace(day=1)
        return self.calendar_url(view='month', month=f'{previous_month:%Y-%m}', date=None), self.calendar_url(view='month', month=f'{next_month:%Y-%m}', date=None)

    def get_timed_event(self, appointment):
        local_start = timezone.localtime(appointment.starts_at)
        local_end = timezone.localtime(appointment.ends_at)
        start_minutes = max(0, (local_start.hour - self.calendar_start_hour) * 60 + local_start.minute)
        duration_minutes = max(1, int((local_end - local_start).total_seconds() // 60))
        top = int(start_minutes * (self.calendar_hour_height / 60))
        height = int(duration_minutes * (self.calendar_hour_height / 60))
        max_height = (self.calendar_end_hour - self.calendar_start_hour + 1) * self.calendar_hour_height
        if top > max_height:
            top = max_height - 28
        return {
            'appointment': appointment,
            'compact': duration_minutes <= 20,
            'style': (f'top: {top}px; height: {max(12, height)}px; min-height: {max(12, height)}px;' if duration_minutes <= 20 else f'top: {top}px; min-height: {max(34, height)}px;'),
        }

    def get_day_timed_entries(self, appointments, calendar_events):
        # Allocate side-by-side lanes so an event never hides a patient session.
        tagged = sorted([(item, False) for item in appointments] + [(item, True) for item in calendar_events], key=lambda pair: (pair[0].starts_at, pair[0].ends_at))
        groups = []
        for item, nonclinical in tagged:
            if not groups or item.starts_at >= max(entry[0].ends_at for entry in groups[-1]):
                groups.append([])
            groups[-1].append((item, nonclinical))
        result = {'appointments': [], 'events': []}
        for group in groups:
            lanes, placed = [], []
            for item, nonclinical in group:
                lane = next((index for index, end in enumerate(lanes) if end <= item.starts_at), len(lanes))
                if lane == len(lanes):
                    lanes.append(item.ends_at)
                else:
                    lanes[lane] = item.ends_at
                placed.append((item, nonclinical, lane))
            for item, nonclinical, lane in placed:
                rendered = self.get_timed_event(item)
                if len(lanes) > 1:
                    rendered['style'] += f' left: calc(8px + (100% - 16px) * {lane} / {len(lanes)}); width: calc((100% - 16px) / {len(lanes)} - 3px); right: auto;'
                result['events' if nonclinical else 'appointments'].append(rendered)
        return result

    def get_calendar_context(self, appointments):
        selected_view = self.get_calendar_view()
        anchor = self.get_anchor_date()
        month_start = self.get_calendar_month() if selected_view == 'month' else anchor.replace(day=1)
        month_dates = calendar.Calendar(firstweekday=0).monthdatescalendar(month_start.year, month_start.month)
        today = timezone.localdate()
        practice = self.get_practice()
        configured_hours = list(practice.working_hours.filter(active=True)) if practice else []
        period_start = month_dates[0][0] if selected_view == 'month' else (anchor - timedelta(days=anchor.weekday()) if selected_view in {'week', 'agenda'} else anchor)
        period_end = month_dates[-1][-1] if selected_view == 'month' else (period_start + timedelta(days=6) if selected_view in {'week', 'agenda'} else anchor)
        availability_overrides = list(practice.availability_overrides.filter(date__gte=period_start, date__lte=period_end)) if practice else []
        overrides_by_date = {}
        for override in availability_overrides:
            overrides_by_date.setdefault(override.date, []).append(override)
        hours_by_weekday = {}
        for working_hour in configured_hours:
            hours_by_weekday.setdefault(working_hour.weekday, []).append(working_hour)

        def subtract_interval(intervals, blocked_start, blocked_end):
            updated = []
            for start, end in intervals:
                if blocked_end <= start or blocked_start >= end:
                    updated.append((start, end))
                    continue
                if blocked_start > start:
                    updated.append((start, blocked_start))
                if blocked_end < end:
                    updated.append((blocked_end, end))
            return updated

        def availability_for_day(current_day):
            day_overrides = overrides_by_date.get(current_day, [])
            if any(override.is_full_day_unavailable for override in day_overrides):
                available_intervals = []
                configured = True
            else:
                available_overrides = [override for override in day_overrides if override.is_available]
                if available_overrides:
                    available_intervals = [(override.starts_at.hour * 60 + override.starts_at.minute, override.ends_at.hour * 60 + override.ends_at.minute) for override in available_overrides]
                    configured = True
                else:
                    day_hours = hours_by_weekday.get(current_day.weekday(), [])
                    available_intervals = [(hour.starts_at.hour * 60 + hour.starts_at.minute, hour.ends_at.hour * 60 + hour.ends_at.minute) for hour in day_hours]
                    configured = bool(configured_hours)
                for override in [item for item in day_overrides if not item.is_available and item.starts_at and item.ends_at]:
                    available_intervals = subtract_interval(
                        available_intervals,
                        override.starts_at.hour * 60 + override.starts_at.minute,
                        override.ends_at.hour * 60 + override.ends_at.minute,
                    )
                    configured = True
            if not configured:
                return {'configured': False, 'blocks': [], 'ranges': ''}
            cursor = self.calendar_start_hour * 60
            end_of_grid = self.calendar_end_hour * 60
            blocks = []
            for start, end in sorted(available_intervals):
                start_minutes = max(cursor, start)
                end_minutes = min(end_of_grid, end)
                if start_minutes > cursor:
                    blocks.append({
                        'style': f'top: {64 + (cursor - self.calendar_start_hour * 60) * (self.calendar_hour_height / 60)}px; height: {(start_minutes - cursor) * (self.calendar_hour_height / 60)}px;',
                    })
                cursor = max(cursor, end_minutes)
            if cursor < end_of_grid:
                blocks.append({
                    'style': f'top: {64 + (cursor - self.calendar_start_hour * 60) * (self.calendar_hour_height / 60)}px; height: {(end_of_grid - cursor) * (self.calendar_hour_height / 60)}px;',
                })
            ranges = ';'.join(f'{start}-{end}' for start, end in sorted(available_intervals))
            return {'configured': True, 'blocks': blocks, 'ranges': ranges}

        def has_availability(current_day):
            return bool(availability_for_day(current_day)['configured'])

        from .models import CalendarEvent
        nonclinical_events = scope_sessions(CalendarEvent.objects.select_related('therapist__user'), self.request.user).filter(
            starts_at__date__gte=period_start, starts_at__date__lte=period_end)
        filters = self.get_calendar_filters()
        if filters['therapist'].isascii() and filters['therapist'].isdigit() and len(filters['therapist']) <= 18:
            nonclinical_events = nonclinical_events.filter(therapist_id=filters['therapist'])
        if filters['q'] or filters['status'] or filters['appointment_type'] or filters['sync_status'] or filters['session_kind']:
            nonclinical_events = nonclinical_events.none()
        events_by_date = {}
        for event in nonclinical_events:
            event.calendar_phase = calendar_phase(event, timezone.now())
            events_by_date.setdefault(timezone.localdate(event.starts_at), []).append(event)
        appointments_by_date = {}
        calendar_now = timezone.now()
        for appointment in appointments:
            appointment.calendar_phase = calendar_phase(appointment, calendar_now)
            local_date = timezone.localtime(appointment.starts_at).date()
            appointments_by_date.setdefault(local_date, []).append(appointment)

        timed_by_date = {day: self.get_day_timed_entries(appointments_by_date.get(day, []), events_by_date.get(day, [])) for day in set(appointments_by_date) | set(events_by_date)}
        weeks = []
        for week in month_dates:
            weeks.append([
                {
                    'date': day,
                    'in_month': day.month == month_start.month,
                    'is_today': day == today,
                    'appointments': appointments_by_date.get(day, []),
                    'calendar_events': events_by_date.get(day, []),
                    'outside_availability': has_availability(day) and not availability_for_day(day)['blocks'],
                    'availability_overrides': overrides_by_date.get(day, []),
                }
                for day in week
            ])

        week_start = anchor - timedelta(days=anchor.weekday())
        week_days = []
        for index in range(7):
            current_day = week_start + timedelta(days=index)
            week_days.append({
                'date': current_day,
                'is_today': current_day == today,
                'appointments': appointments_by_date.get(current_day, []),
                'calendar_events': events_by_date.get(current_day, []),
                'nonclinical_timed_events': timed_by_date.get(current_day, {}).get('events', []),
                'timed_events': timed_by_date.get(current_day, {}).get('appointments', []),
                'availability_blocks': availability_for_day(current_day)['blocks'],
                'availability_configured': availability_for_day(current_day)['configured'],
                'availability_ranges': availability_for_day(current_day)['ranges'],
                'availability_overrides': overrides_by_date.get(current_day, []),
            })

        day_timed_events = timed_by_date.get(anchor, {}).get('appointments', [])
        day_availability = availability_for_day(anchor)

        year_months = []
        for month_number in range(1, 13):
            current_month = date(anchor.year, month_number, 1)
            month_count = sum(1 for appointment in appointments if timezone.localtime(appointment.starts_at).date().replace(day=1) == current_month)
            year_months.append({
                'date': current_month,
                'label': current_month.strftime('%B'),
                'count': month_count,
                'href': f'?view=month&month={current_month:%Y-%m}',
            })

        previous_period, next_period = self.get_period_navigation(selected_view, anchor)
        period_labels = {
            'day': anchor.strftime('%A, %B %-d'),
            'week': f"{week_start.strftime('%b %-d')} - {(week_start + timedelta(days=6)).strftime('%b %-d, %Y')}",
            'month': month_start.strftime('%B %Y'),
            'agenda': f"{week_start.strftime('%b %-d')} - {(week_start + timedelta(days=6)).strftime('%b %-d, %Y')}",
            'year': str(anchor.year),
        }
        now = timezone.localtime()
        current_minutes = (now.hour - self.calendar_start_hour) * 60 + now.minute
        current_time_top = int(current_minutes * (self.calendar_hour_height / 60))
        show_current_time = self.calendar_start_hour <= now.hour <= self.calendar_end_hour
        view_switch_date = today if selected_view == 'month' and month_start.year == today.year and month_start.month == today.month else anchor

        return {
            'calendar_view': selected_view,
            'calendar_availability_overrides': availability_overrides,
            'calendar_weeks': weeks,
            'calendar_period_label': period_labels[selected_view],
            'calendar_anchor_date': anchor,
            'calendar_week_days': week_days,
            'calendar_agenda_days': week_days,
            'calendar_day_appointments': appointments_by_date.get(anchor, []),
            'calendar_day_timed_events': day_timed_events,
            'calendar_day_nonclinical_events': timed_by_date.get(anchor, {}).get('events', []),
            'calendar_day_availability_blocks': day_availability['blocks'],
            'calendar_day_availability_ranges': day_availability['ranges'],
            'calendar_availability_configured': bool(configured_hours),
            'calendar_day_availability_configured': day_availability['configured'],
            'calendar_year_months': year_months,
            'calendar_hours': [time(hour=hour) for hour in range(self.calendar_start_hour, self.calendar_end_hour + 1)],
            'calendar_grid_height': (self.calendar_end_hour - self.calendar_start_hour + 1) * self.calendar_hour_height,
            'calendar_grid_config': {
                'startHour': self.calendar_start_hour,
                'endHour': self.calendar_end_hour,
                'hourHeight': self.calendar_hour_height,
                'defaultDurationMinutes': 50,
            },
            'calendar_current_time_top': current_time_top,
            'calendar_show_current_time': show_current_time,
            'calendar_today': today,
            'previous_period_url': previous_period,
            'next_period_url': next_period,
            'today_period_url': self.calendar_url(view='day', date=today.isoformat()),
            'month_view_url': self.calendar_url(view='month', month=f'{month_start:%Y-%m}', date=None),
            'week_view_url': self.calendar_url(view='week', date=view_switch_date.isoformat(), month=None),
            'agenda_view_url': self.calendar_url(view='agenda', date=view_switch_date.isoformat(), month=None),
            'day_view_url': self.calendar_url(view='day', date=view_switch_date.isoformat(), month=None),
            'calendar_filters': self.get_calendar_filters(),
            'appointment_status_choices': Appointment.Status.choices,
            'appointment_type_choices': Appointment.AppointmentType.choices,
            'sync_status_choices': Appointment.SyncStatus.choices,
            'weekday_labels': ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'],
        }

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['session_kind_choices'] = Appointment.SessionKind.choices
        context['can_manage_sessions'] = manages_sessions(self.request.user)
        context['agenda_view_url'] = self.calendar_url(view='agenda', date=self.get_anchor_date().isoformat(), month=None, page=None)
        context['session_list_url'] = self.calendar_url(view='list', page=None)
        context['session_calendar_url'] = self.calendar_url(view='week', page=None)
        context['documentation_filter'] = self.request.GET.get('documentation', '')
        if self.get_calendar_view() in {'list', 'agenda'}:
            now = timezone.now()
            for appointment in context['appointments']:
                appointment.documentation_due = appointment.ends_at <= now
                appointment.documentation_pending = appointment.documentation_due and not appointment.has_signed_note
        if self.get_calendar_view() == 'list':
            context['calendar_view'] = 'list'
            context['calendar_grid_config'] = {'startHour': self.calendar_start_hour, 'endHour': self.calendar_end_hour, 'hourHeight': self.calendar_hour_height, 'defaultDurationMinutes': 50}
            context['calendar_anchor_date'] = self.get_anchor_date()
            context['calendar_filters'] = self.get_calendar_filters()
            context['appointment_status_choices'] = Appointment.Status.choices
            for appointment in context['appointments']:
                notes = appointment.documentation_notes
                appointment.documentation_note = next((n for n in notes if n.signed_at), notes[0] if notes else None)
            if context.get('page_obj'):
                page = context['page_obj']
                if page.has_previous(): context['previous_list_url'] = self.calendar_url(page=page.previous_page_number())
                if page.has_next(): context['next_list_url'] = self.calendar_url(page=page.next_page_number())
        else:
            context.update(self.get_calendar_context(context['appointments']))
        practice = self.get_practice()
        context['appointment_clients'] = practice.clients.all() if practice else []
        context['appointment_therapists'] = practice.therapists.select_related('user') if practice else []
        if practice and not manages_sessions(self.request.user):
            context['appointment_therapists'] = context['appointment_therapists'].filter(user=self.request.user)
        from .session_summary import prepare_session_summaries
        prepare_session_summaries(context['appointments'], self.request.user)
        from .forms import RecurrenceForm
        context['recurrence_form'] = RecurrenceForm(auto_id='appointment-create-%s')
        context['availability_form'] = PracticeAvailabilityOverrideForm(practice=practice)
        return context


class CalendarReturnMixin:
    """Keep scheduling actions in the selected calendar, without arbitrary redirects."""

    def get_success_url(self):
        from .navigation import session_origin
        return session_origin(self.request) or reverse('appointments:list')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['calendar_return_url'] = self.get_success_url()
        return context


class AppointmentCreateView(FirstSessionCaptureMixin, CalendarReturnMixin, LoginRequiredMixin, PracticePermissionMixin, PracticeContextMixin, CreateView):
    permission_resource = 'appointments'
    permission_action = 'create'
    model = Appointment
    form_class = AppointmentForm
    template_name = 'appointments/form.html'
    success_url = reverse_lazy('appointments:list')

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['practice'] = self.get_practice()
        kwargs['user'] = self.request.user
        return kwargs

    def get_initial(self):
        initial = super().get_initial()
        client_value = self.request.GET.get('client', '')
        if client_value.isascii() and client_value.isdigit() and len(client_value) <= 18:
            client = Client.objects.filter(pk=client_value, practice=self.get_practice()).first()
            if client:
                initial['client'] = client.pk
                if client.primary_therapist_id:
                    initial['therapist'] = client.primary_therapist_id
        session_kind = self.request.GET.get('session_kind')
        if session_kind in Appointment.SessionKind.values:
            initial['session_kind'] = session_kind
        date_value = self.request.GET.get('date')
        if date_value:
            try:
                selected_date = date.fromisoformat(date_value)
            except ValueError:
                return initial
            starts_at = timezone.make_aware(datetime.combine(selected_date, time(hour=9)))
            initial['starts_at'] = starts_at
            initial['ends_at'] = starts_at + timedelta(minutes=15 if initial.get('session_kind') == Appointment.SessionKind.INITIAL_CONSULTATION else 50)
        return initial

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        from .forms import RECURRENCE_FIELDS
        context['recurrence_field_names'] = RECURRENCE_FIELDS
        context['form_title'] = 'New Appointment'
        context['form_heading'] = 'Schedule a session'
        context['submit_label'] = 'Create appointment'
        return context

    def form_valid(self, form):
        starts = form.planned_starts
        repeat_count = len(starts)
        series_id = uuid.uuid4() if repeat_count > 1 else None
        first = form.save(commit=False)
        first.series_id = series_id
        duration = first.ends_at.astimezone(datetime_timezone.utc) - first.starts_at.astimezone(datetime_timezone.utc)
        occurrences = [first]
        fields = ('practice', 'client', 'therapist', 'status', 'session_kind', 'appointment_type',
                  'location', 'meeting_url', 'notes', 'series_id')
        for occurrence_start in starts[1:]:
            occurrences.append(Appointment(
                **{field: getattr(first, field) for field in fields},
                starts_at=occurrence_start,
                ends_at=occurrence_start.astimezone(datetime_timezone.utc) + duration,
            ))
        try:
            with transaction.atomic():
                for occurrence in occurrences:
                    occurrence.full_clean()
                    occurrence.save()
        except ValidationError as exc:
            # A later conflict rolls back every occurrence and never syncs a partial series.
            first.pk = None
            first._state.adding = True
            label = timezone.localtime(occurrence.starts_at).strftime('%b %d, %Y at %H:%M')
            form.add_error(None, f'Session on {label} could not be scheduled. '
                                + ' '.join(exc.messages))
            return self.form_invalid(form)
        self.object = first
        for occurrence in occurrences:
            sync_appointment_to_google(occurrence)
        from apps.dashboard.first_session import capture
        if capture(self.request, first):
            return redirect('getting_started')
        messages.success(self.request, f'Scheduled {repeat_count} session(s).')
        return redirect(self.get_success_url())


class AppointmentUpdateView(CalendarReturnMixin, LoginRequiredMixin, PracticePermissionMixin, PracticeContextMixin, UpdateView):
    permission_resource = 'appointments'
    permission_action = 'edit'
    model = Appointment
    form_class = AppointmentForm
    template_name = 'appointments/form.html'
    success_url = reverse_lazy('appointments:list')

    def get_queryset(self):
        practice = self.get_practice()
        if not practice:
            return Appointment.objects.none()

        return scope_sessions(Appointment.objects.filter(practice=practice), self.request.user)

    def get_object(self, queryset=None):
        return get_object_or_404(self.get_queryset(), pk=self.kwargs['pk'])

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['practice'] = self.get_practice()
        kwargs['user'] = self.request.user
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['form_title'] = 'Edit Appointment'
        context['form_heading'] = 'Edit session details'
        context['submit_label'] = 'Save changes'
        from .session_summary import prepare_session_summaries
        prepare_session_summaries([self.object], self.request.user)
        context['show_delete_action'] = True
        return context

    def form_valid(self, form):
        response = super().form_valid(form)
        sync_appointment_to_google(self.object)
        return response


class AppointmentDeleteView(CalendarReturnMixin, LoginRequiredMixin, PracticePermissionMixin, PracticeContextMixin, DeleteView):
    permission_resource = 'appointments'
    permission_action = 'delete'
    model = Appointment
    success_url = reverse_lazy('appointments:list')

    def get_queryset(self):
        practice = self.get_practice()
        if not practice:
            return Appointment.objects.none()

        return scope_sessions(Appointment.objects.filter(practice=practice), self.request.user)

    def form_valid(self, form):
        try:
            delete_google_event_for_appointment(self.object)
        except Exception:
            pass
        return super().form_valid(form)


class AppointmentCancelView(CalendarReturnMixin, LoginRequiredMixin, PracticePermissionMixin, PracticeContextMixin, View):
    permission_resource = 'appointments'
    permission_action = 'edit'

    def post(self, request, pk):
        appointment = get_object_or_404(scope_sessions(Appointment.objects.filter(practice=self.get_practice()), self.request.user), pk=pk)
        if appointment.status != Appointment.Status.SCHEDULED:
            messages.info(request, ui_text('Only scheduled sessions can be cancelled.'))
            return redirect(self.get_success_url())
        appointment.status = Appointment.Status.CANCELLED
        appointment.save(update_fields=['status', 'updated_at'])
        try:
            delete_google_event_for_appointment(appointment)
        except Exception:
            messages.warning(request, ui_text('Session cancelled. Its external calendar event could not be removed.'))
        messages.success(request, ui_text('Session cancelled. Its record and linked notes or invoices are retained.'))
        return redirect(self.get_success_url())


class AppointmentSeriesUpdateView(CalendarReturnMixin, LoginRequiredMixin, PracticePermissionMixin, PracticeContextMixin, View):
    permission_resource = 'appointments'
    permission_action = 'edit'

    def post(self, request, pk):
        practice = self.get_practice()
        appointment = get_object_or_404(scope_sessions(Appointment.objects.filter(practice=practice), self.request.user), pk=pk)
        if not appointment.series_id:
            messages.error(request, ui_text('This appointment is not part of a recurring series.'))
            return redirect('appointments:edit', pk=appointment.pk)
        original_start = appointment.starts_at
        form = AppointmentForm(request.POST, instance=appointment, practice=practice, user=request.user)
        if not form.is_valid():
            messages.error(request, ui_text('Review the appointment details before updating the series.'))
            return redirect('appointments:edit', pk=appointment.pk)
        updated = form.save(commit=False)
        start_delta = updated.starts_at - original_start
        duration = updated.ends_at - updated.starts_at
        future = list(scope_sessions(Appointment.objects.filter(
            practice=practice, series_id=appointment.series_id,
            starts_at__gte=original_start, status=Appointment.Status.SCHEDULED,
        ), self.request.user))
        try:
            with transaction.atomic():
                for occurrence in future:
                    occurrence.client = updated.client
                    occurrence.therapist = updated.therapist
                    occurrence.starts_at = occurrence.starts_at + start_delta
                    occurrence.ends_at = occurrence.starts_at + duration
                    occurrence.session_kind = updated.session_kind
                    occurrence.appointment_type = updated.appointment_type
                    occurrence.status = updated.status
                    occurrence.location = updated.location
                    occurrence.meeting_url = updated.meeting_url
                    occurrence.notes = updated.notes
                    occurrence.full_clean()
                    occurrence.save()
        except ValidationError as exc:
            messages.error(request, 'Series could not be updated: ' + ' '.join(exc.messages))
            return redirect('appointments:edit', pk=appointment.pk)
        for occurrence in future:
            sync_appointment_to_google(occurrence)
        messages.success(request, f'Updated {len(future)} upcoming appointments in this series.')
        return redirect(self.get_success_url())


class AppointmentSeriesCancelView(CalendarReturnMixin, LoginRequiredMixin, PracticePermissionMixin, PracticeContextMixin, View):
    permission_resource = 'appointments'
    permission_action = 'edit'

    def post(self, request, pk):
        appointment = get_object_or_404(scope_sessions(Appointment.objects.filter(practice=self.get_practice()), self.request.user), pk=pk)
        if not appointment.series_id:
            messages.error(request, ui_text('This appointment is not part of a recurring series.'))
            return redirect('appointments:edit', pk=appointment.pk)
        future = list(scope_sessions(Appointment.objects.filter(
            practice=appointment.practice, series_id=appointment.series_id,
            starts_at__gte=appointment.starts_at, status=Appointment.Status.SCHEDULED,
        ), self.request.user))
        for occurrence in future:
            occurrence.status = Appointment.Status.CANCELLED
            occurrence.save(update_fields=['status', 'updated_at'])
            try:
                delete_google_event_for_appointment(occurrence)
            except Exception:
                pass
        messages.success(request, f'Cancelled {len(future)} upcoming appointments in this series.')
        return redirect(self.get_success_url())


class AppointmentGoogleSyncView(LoginRequiredMixin, PracticePermissionMixin, PracticeContextMixin, View):
    permission_resource = 'appointments'
    permission_action = 'edit'
    def post(self, request, pk):
        appointment = get_object_or_404(scope_sessions(Appointment.objects.filter(practice=self.get_practice()), self.request.user), pk=pk)
        sync_appointment_to_google(appointment)
        log_audit_event(
            request,
            AuditLog.Action.UPDATE,
            'appointments.Appointment',
            appointment.pk,
            practice=appointment.practice,
            metadata={'calendar_sync_retry': True},
        )
        if appointment.sync_status == Appointment.SyncStatus.SYNCED:
            messages.success(request, ui_text('Appointment synced to Google Calendar.'))
        else:
            messages.error(request, ui_text('Google Calendar could not sync this appointment. Try again or reconnect Google.'))
        next_url = request.POST.get('next')
        if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
            return redirect(next_url)
        return redirect('appointments:list')


class CalendarSyncIssuesView(LoginRequiredMixin, PracticePermissionMixin, PracticeContextMixin, ListView):
    permission_resource = 'appointments'
    model = Appointment
    template_name = 'appointments/sync_issues.html'
    context_object_name = 'sync_issues'

    def get_queryset(self):
        practice = self.get_practice()
        if not practice:
            return Appointment.objects.none()
        return (
            scope_sessions(Appointment.objects.filter(
                practice=practice,
                sync_status=Appointment.SyncStatus.FAILED,
            ), self.request.user)
            .select_related('client', 'therapist__user')
            .order_by('-updated_at')
        )


class AppointmentRescheduleView(CalendarReturnMixin, LoginRequiredMixin, PracticePermissionMixin, PracticeContextMixin, View):
    permission_resource = 'appointments'
    permission_action = 'edit'
    def post(self, request, pk):
        inline = request.headers.get('X-Requested-With') == 'XMLHttpRequest'

        def failure(message, status=400):
            if inline:
                return JsonResponse({'ok': False, 'message': message}, status=status)
            messages.error(request, message)
            return redirect(self.get_success_url())

        with transaction.atomic():
            appointment = get_object_or_404(scope_sessions(Appointment.objects.select_for_update().filter(practice=self.get_practice()), request.user), pk=pk)
            try:
                selected_date = date.fromisoformat(request.POST.get('date', ''))
                selected_time = datetime.strptime(request.POST.get('time', ''), '%H:%M').time()
            except ValueError:
                return failure('Choose a valid date and time to move the appointment.')
            if inline:
                try:
                    expected_start = parse_datetime(request.POST.get('expected_starts_at', ''))
                    expected_end = parse_datetime(request.POST.get('expected_ends_at', ''))
                except ValueError:
                    expected_start = expected_end = None
                if expected_start != appointment.starts_at or expected_end != appointment.ends_at:
                    return failure('This appointment changed since the calendar opened. Refresh before moving it.', status=409)
            duration = appointment.ends_at - appointment.starts_at
            appointment.starts_at = timezone.make_aware(datetime.combine(selected_date, selected_time))
            appointment.ends_at = appointment.starts_at + duration
            try:
                appointment.full_clean()
            except ValidationError as exc:
                return failure('Appointment could not be moved: ' + ' '.join(exc.messages))
            appointment.save()
            if inline:
                log_audit_event(request, AuditLog.Action.UPDATE, 'appointments.Appointment', appointment.pk,
                    practice=appointment.practice, metadata={'calendar_drag': True})
        sync_appointment_to_google(appointment)
        if inline:
            return JsonResponse({'ok': True, 'message': ui_text('Appointment moved successfully.'),
                'starts_at': timezone.localtime(appointment.starts_at).isoformat(),
                'ends_at': timezone.localtime(appointment.ends_at).isoformat(),
                'sync_failed': appointment.sync_status == Appointment.SyncStatus.FAILED})
        messages.success(request, ui_text('Appointment moved successfully.'))
        return redirect(self.get_success_url())


class CalendarAvailabilityCreateView(LoginRequiredMixin, PracticePermissionMixin, PracticeContextMixin, View):
    permission_resource = 'appointments'
    permission_action = 'edit'

    def get_success_url(self):
        next_url = self.request.POST.get('next')
        if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={self.request.get_host()}):
            return next_url
        return reverse_lazy('appointments:list')

    def post(self, request, *args, **kwargs):
        practice = self.get_practice()
        form = PracticeAvailabilityOverrideForm(request.POST, practice=practice)
        if not form.is_valid():
            messages.error(request, ui_text('Review the availability details before saving.'))
            return redirect(self.get_success_url())

        base = form.save(commit=False)
        repeat = form.cleaned_data.get('repeat') or PracticeAvailabilityOverrideForm.REPEAT_NONE
        repeat_count = form.cleaned_data.get('repeat_count') or 1
        end_date = form.cleaned_data.get('end_date')
        created = []
        try:
            with transaction.atomic():
                target_dates = []
                if end_date:
                    current_date = base.date
                    while current_date <= end_date:
                        target_dates.append(current_date)
                        current_date += timedelta(days=1)
                else:
                    for index in range(repeat_count):
                        if repeat == PracticeAvailabilityOverrideForm.REPEAT_WEEKLY:
                            override_date = base.date + timedelta(weeks=index)
                        elif repeat == PracticeAvailabilityOverrideForm.REPEAT_MONTHLY:
                            override_date = add_months(base.date, index)
                        else:
                            override_date = base.date
                        target_dates.append(override_date)
                existing = PracticeAvailabilityOverride.objects.filter(practice=practice, date__in=target_dates)
                mode = request.POST.get('calendar_entry_mode')
                if mode == 'availability':
                    existing.filter(is_available=True).delete()
                elif mode != 'out-of-office':
                    existing.delete()
                for override_date in target_dates:
                    override = PracticeAvailabilityOverride(
                        practice=practice,
                        date=override_date,
                        starts_at=base.starts_at,
                        ends_at=base.ends_at,
                        is_available=base.is_available,
                        note=base.note,
                    )
                    override.full_clean()
                    override.save()
                    created.append(override)
        except ValidationError as exc:
            messages.error(request, f'Availability could not be saved: {exc}')
            return redirect(self.get_success_url())

        log_audit_event(
            request,
            AuditLog.Action.CREATE,
            'appointments.PracticeAvailabilityOverride',
            created[0].pk if created else None,
            practice=practice,
            metadata={'count': len(created), 'repeat': repeat, 'date': base.date.isoformat(), 'end_date': end_date.isoformat() if end_date else ''},
        )
        date_label = 'date' if len(created) == 1 else 'dates'
        messages.success(request, f'Saved availability for {len(created)} {date_label}.')
        return redirect(self.get_success_url())


class CalendarAvailabilityUpdateView(LoginRequiredMixin, PracticePermissionMixin, PracticeContextMixin, UpdateView):
    permission_resource = 'appointments'
    permission_action = 'edit'
    model = PracticeAvailabilityOverride
    form_class = CalendarAvailabilityEditForm
    template_name = 'appointments/availability_edit.html'

    def get_queryset(self):
        return PracticeAvailabilityOverride.objects.filter(practice=self.get_practice())

    def get_success_url(self):
        next_url = self.request.POST.get('next') or self.request.GET.get('next')
        if next_url and url_has_allowed_host_and_scheme(
            next_url, allowed_hosts={self.request.get_host()}, require_https=self.request.is_secure(),
        ):
            return next_url
        return reverse_lazy('appointments:list')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['calendar_return_url'] = self.get_success_url()
        return context

    def form_valid(self, form):
        response = super().form_valid(form)
        log_audit_event(
            self.request, AuditLog.Action.UPDATE, 'appointments.PracticeAvailabilityOverride',
            self.object.pk, practice=self.object.practice,
            metadata={'date': self.object.date.isoformat(), 'is_available': self.object.is_available},
        )
        messages.success(self.request, ui_text('Availability updated for this date. Existing appointments were not changed.'))
        return response


class CalendarAvailabilityDeleteView(LoginRequiredMixin, PracticePermissionMixin, PracticeContextMixin, View):
    permission_resource = 'appointments'
    permission_action = 'delete'
    http_method_names = ['post']

    def get_success_url(self):
        next_url = self.request.POST.get('next')
        if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={self.request.get_host()}):
            return next_url
        return reverse_lazy('appointments:list')

    def post(self, request, pk, *args, **kwargs):
        practice = self.get_practice()
        override = get_object_or_404(PracticeAvailabilityOverride.objects.filter(practice=practice), pk=pk)
        metadata = {
            'date': override.date.isoformat(),
            'is_available': override.is_available,
            'starts_at': override.starts_at.isoformat() if override.starts_at else '',
            'ends_at': override.ends_at.isoformat() if override.ends_at else '',
        }
        override_id = override.pk
        override.delete()
        log_audit_event(
            request,
            AuditLog.Action.DELETE,
            'appointments.PracticeAvailabilityOverride',
            override_id,
            practice=practice,
            metadata=metadata,
        )
        messages.success(request, ui_text('Availability change removed. Scheduling uses the remaining date changes or weekly hours; existing appointments were not changed.'))
        return redirect(self.get_success_url())


class AvailabilitySettingsView(LoginRequiredMixin, PracticePermissionMixin, PracticeContextMixin, ListView):
    permission_resource = 'appointments'
    model = PracticeWorkingHour
    template_name = 'settings/availability.html'
    context_object_name = 'working_hours'

    def get_queryset(self):
        practice = self.get_practice()
        return PracticeWorkingHour.objects.filter(practice=practice) if practice else PracticeWorkingHour.objects.none()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['working_hour_form'] = PracticeWorkingHourForm(practice=self.get_practice())
        hours = list(context['working_hours'])
        context['working_hours_by_day'] = [
            {
                'value': weekday,
                'label': label,
                'hours': [hour for hour in hours if hour.weekday == weekday],
            }
            for weekday, label in PracticeWorkingHour.Weekday.choices
        ]
        return context


class WorkingHourCreateView(LoginRequiredMixin, PracticePermissionMixin, PracticeContextMixin, CreateView):
    permission_resource = 'appointments'
    permission_action = 'edit'
    model = PracticeWorkingHour
    form_class = PracticeWorkingHourForm
    template_name = 'settings/availability_form.html'
    success_url = reverse_lazy('practice_settings:availability')

    def get_success_url(self):
        from apps.dashboard.first_session import in_guide
        if in_guide(self.request):
            return reverse('first_session_setup')
        return super().get_success_url()

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['practice'] = self.get_practice()
        return kwargs


class WorkingHourDeleteView(LoginRequiredMixin, PracticePermissionMixin, PracticeContextMixin, DeleteView):
    permission_resource = 'appointments'
    permission_action = 'delete'
    model = PracticeWorkingHour
    success_url = reverse_lazy('practice_settings:availability')

    def get_queryset(self):
        practice = self.get_practice()
        return PracticeWorkingHour.objects.filter(practice=practice) if practice else PracticeWorkingHour.objects.none()


class CalendarEventFormMixin(CalendarReturnMixin, PracticeContextMixin):
    permission_resource = 'appointments'
    permission_action = 'create'
    template_name = 'appointments/calendar_event_form.html'

    def get_form_class(self):
        from .forms import CalendarEventForm
        return CalendarEventForm

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), 'practice': self.get_practice(), 'user': self.request.user}

    def form_valid(self, form):
        with transaction.atomic():
            self.object = form.save()
            log_audit_event(self.request, AuditLog.Action.UPDATE if self.object_was_existing else AuditLog.Action.CREATE,
                'CalendarEvent', self.object.pk, practice=self.get_practice())
        messages.success(self.request, ui_text('Calendar event saved. It does not block appointment availability.'))
        return redirect(self.get_success_url())

    @property
    def object_was_existing(self):
        return 'pk' in self.kwargs


class CalendarEventCreateView(LoginRequiredMixin, PracticePermissionMixin, CalendarEventFormMixin, CreateView):
    permission_resource = 'appointments'
    permission_action = 'create'


class CalendarEventUpdateView(LoginRequiredMixin, PracticePermissionMixin, CalendarEventFormMixin, UpdateView):
    permission_resource = 'appointments'
    permission_action = 'edit'

    def get_queryset(self):
        from .models import CalendarEvent
        return scope_sessions(CalendarEvent.objects.all(), self.request.user)


class CalendarEventDeleteView(CalendarReturnMixin, LoginRequiredMixin, PracticePermissionMixin, PracticeContextMixin, View):
    permission_resource = 'appointments'
    permission_action = 'delete'

    def post(self, request, pk):
        from .models import CalendarEvent
        event = get_object_or_404(scope_sessions(CalendarEvent.objects.all(), request.user), pk=pk)
        with transaction.atomic():
            log_audit_event(request, AuditLog.Action.DELETE, 'CalendarEvent', event.pk, practice=self.get_practice())
            event.delete()
        messages.success(request, ui_text('Calendar event deleted.'))
        return redirect(self.get_success_url())
