"""A permission-aware route from practice setup to the first documented session."""
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404
from django.urls import reverse
from django.views.generic import TemplateView
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from apps.accounts.access import ClientPortalRedirectMixin, get_practice_for_user, has_practice_permission
from apps.appointments.access import scope_sessions
from apps.clinical.models import SessionNote
from apps.portal.models import ClientIntakeAssignment


@method_decorator(never_cache, name='dispatch')
class GettingStartedView(LoginRequiredMixin, ClientPortalRedirectMixin, TemplateView):
    template_name = 'dashboard/getting_started.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        practice = get_practice_for_user(self.request.user)
        if not practice:
            raise Http404
        user = self.request.user
        steps = []
        def add(resource, action, title, copy, url, complete):
            if has_practice_permission(user, resource, action):
                steps.append(dict(title=title, copy=copy, url=url, complete=complete()))
        add('appointments', 'edit', 'Set your availability', 'Choose the hours your practice is available.',
            reverse('appointments:list') + '?view=week#availability-changes',
            lambda: practice.working_hours.exists() or practice.availability_overrides.exists())
        add('clients', 'create', 'Add your first client', 'Create a client record, or import your contact CSV below.',
            reverse('clients:create'), lambda: practice.clients.exists())
        add('intake', 'create', 'Assign an intake form', 'Send a form through the client portal after arranging access.',
            reverse('intake:list'), lambda: ClientIntakeAssignment.objects.filter(practice=practice).exists())
        add('appointments', 'create', 'Schedule your first session', 'Choose a client, clinician and time.',
            reverse('appointments:create'), lambda: scope_sessions(practice.appointments.all(), user).exists())
        add('clinical', 'create', 'Write your first session note', 'Document the session when it has taken place.',
            reverse('clinical:create'), lambda: scope_sessions(SessionNote.objects.filter(practice=practice), user).exists())
        review_urls = {reverse('clients:create'): reverse('clients:list'),
                       reverse('appointments:create'): reverse('appointments:list'),
                       reverse('clinical:create'): reverse('clinical:list')}
        for step in steps:
            if step['complete']:
                step['url'] = review_urls.get(step['url'], step['url'])
        context.update(steps=steps, completed=sum(step['complete'] for step in steps),
            can_import=has_practice_permission(user, 'clients', 'create'))
        return context
