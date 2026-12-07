from django.utils.translation import gettext_lazy as ui_text
import secrets
import logging

import stripe
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.views import View
from django.views.generic import TemplateView

from apps.accounts.access import ClientPortalRedirectMixin, get_practice_for_user, permission_redirect
from apps.accounts.models import UserProfile
from apps.audit.models import AuditLog
from apps.audit.utils import log_audit_event
from .forms import DropboxIntegrationForm, GoogleOAuthSelectionForm
from .google_oauth import (
    build_google_authorization_url,
    exchange_google_code,
    fetch_google_account_email,
    list_calendar_events,
    token_expiry_from_response,
)
from .google_policy import CALENDAR_SCOPE, grants_are_approved, require_approved_capabilities
from .models import ExternalIntegration

logger = logging.getLogger(__name__)


def _finance_practice_for_user(request):
    practice = get_practice_for_user(request.user)
    profile = getattr(request.user, 'nuvia_profile', None)
    if not practice or not profile or profile.role not in {UserProfile.Role.OWNER, UserProfile.Role.ADMIN}:
        return permission_redirect(request, 'Client payment settings are available to practice owners and admins.')
    return practice


def _sync_connect_account(practice, account):
    practice.stripe_connect_details_submitted = bool(account.get('details_submitted'))
    practice.stripe_connect_charges_enabled = bool(account.get('charges_enabled'))
    practice.stripe_connect_payouts_enabled = bool(account.get('payouts_enabled'))
    practice.save(update_fields=[
        'stripe_connect_details_submitted',
        'stripe_connect_charges_enabled',
        'stripe_connect_payouts_enabled',
        'updated_at',
    ])


class PracticeContextMixin(LoginRequiredMixin, ClientPortalRedirectMixin):
    def get_practice(self):
        return get_practice_for_user(self.request.user)


class StripeConnectOnboardingView(PracticeContextMixin, View):
    def get(self, request):
        practice = _finance_practice_for_user(request)
        if hasattr(practice, 'status_code'):
            return practice
        if not settings.STRIPE_SECRET_KEY:
            messages.error(request, ui_text('Stripe client payments are not configured yet.'))
            return redirect('profile_settings')

        stripe.api_key = settings.STRIPE_SECRET_KEY
        try:
            if not practice.stripe_connect_account_id:
                account = stripe.Account.create(
                    type='express',
                    capabilities={'card_payments': {'requested': True}, 'transfers': {'requested': True}},
                    business_profile={'name': practice.name},
                    metadata={'practice_id': str(practice.pk)},
                )
                practice.stripe_connect_account_id = account.get('id', '')
                practice.save(update_fields=['stripe_connect_account_id', 'updated_at'])
            account_link = stripe.AccountLink.create(
                account=practice.stripe_connect_account_id,
                refresh_url=request.build_absolute_uri(reverse('practice_settings:stripe_connect')),
                return_url=request.build_absolute_uri(reverse('practice_settings:stripe_connect_return')),
                type='account_onboarding',
            )
        except stripe.error.StripeError as error:
            logger.exception('Stripe Connect onboarding failed for practice %s', practice.pk)
            detail = getattr(error, 'user_message', None) or 'Stripe Connect is not enabled for this platform or account.'
            messages.error(request, f'Client payment setup: {detail}')
            return redirect('profile_settings')
        return redirect(account_link.url)


class StripeConnectReturnView(PracticeContextMixin, View):
    def get(self, request):
        practice = _finance_practice_for_user(request)
        if hasattr(practice, 'status_code'):
            return practice
        if settings.STRIPE_SECRET_KEY and practice.stripe_connect_account_id:
            stripe.api_key = settings.STRIPE_SECRET_KEY
            try:
                account = stripe.Account.retrieve(practice.stripe_connect_account_id)
                _sync_connect_account(practice, account)
            except stripe.error.StripeError:
                messages.error(request, ui_text('Stripe account status could not be refreshed.'))
                return redirect('profile_settings')
        if practice.can_receive_client_payments:
            messages.success(request, ui_text('Client payment account connected. Practices can now receive invoice payments.'))
        else:
            messages.warning(request, ui_text('Stripe setup is not complete yet. Finish the remaining account requirements to receive payments.'))
        return redirect('profile_settings')


class IntegrationSettingsView(PracticeContextMixin, TemplateView):
    template_name = 'settings/integrations.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        practice = self.get_practice()
        integrations = {
            integration.provider: integration
            for integration in ExternalIntegration.objects.filter(practice=practice)
        } if practice else {}
        context['practice'] = practice
        from apps.telehealth.activation import available
        from apps.telehealth.access import enabled_for
        context['video_available'] = bool(practice and available(practice.pk))
        context['video_enabled'] = bool(practice and enabled_for(practice.pk))
        context['google_integration'] = integrations.get(ExternalIntegration.Provider.GOOGLE)
        context['dropbox_integration'] = integrations.get(ExternalIntegration.Provider.DROPBOX)
        context['google_form'] = GoogleOAuthSelectionForm(instance=context['google_integration'], practice=practice)
        context['dropbox_form'] = DropboxIntegrationForm(instance=context['dropbox_integration'], practice=practice)
        context['google_oauth_configured'] = bool(settings.GOOGLE_OAUTH_CLIENT_ID and settings.GOOGLE_OAUTH_CLIENT_SECRET)
        return context


class GoogleOAuthConnectView(PracticeContextMixin, View):
    def post(self, request):
        if not settings.GOOGLE_OAUTH_CLIENT_ID or not settings.GOOGLE_OAUTH_CLIENT_SECRET:
            raise PermissionDenied('Google OAuth is not configured.')

        practice = self.get_practice()
        integration = ExternalIntegration.objects.filter(practice=practice, provider=ExternalIntegration.Provider.GOOGLE).first()
        form = GoogleOAuthSelectionForm(request.POST, instance=integration, practice=practice)
        if not form.is_valid():
            return redirect('practice_settings:integrations')

        integration = form.save(commit=False)
        integration.practice = practice
        integration.provider = ExternalIntegration.Provider.GOOGLE
        integration.enabled_scopes = form.get_enabled_scopes()
        integration.oauth_state = secrets.token_urlsafe(32)
        integration.status = ExternalIntegration.Status.DISCONNECTED
        integration.full_clean()
        integration.save()
        request.session['google_oauth_state'] = integration.oauth_state
        request.session['google_oauth_integration_id'] = integration.pk
        log_audit_event(
            request,
            AuditLog.Action.UPDATE,
            'practices.ExternalIntegration',
            integration.pk,
            practice=practice,
            metadata={'provider': 'google', 'connect_started': True, 'enabled_scopes': integration.enabled_scopes},
        )
        return redirect(build_google_authorization_url(request, integration.enabled_scopes, integration.oauth_state))


class GoogleOAuthCallbackView(PracticeContextMixin, View):
    def get(self, request):
        state = request.GET.get('state')
        code = request.GET.get('code')
        expected_state = request.session.get('google_oauth_state')
        integration_id = request.session.get('google_oauth_integration_id')
        if not state or not code or state != expected_state or not integration_id:
            raise PermissionDenied('Invalid Google OAuth state.')

        practice = self.get_practice()
        integration = ExternalIntegration.objects.get(pk=integration_id, practice=practice, provider=ExternalIntegration.Provider.GOOGLE)
        if integration.oauth_state != state:
            raise PermissionDenied('Invalid Google OAuth state.')

        require_approved_capabilities(integration.enabled_scopes)
        token_response = exchange_google_code(request, code)
        grants = token_response.get('scope', '').split()
        missing_scopes = not grants_are_approved(grants) or not token_response.get('access_token')
        if missing_scopes:
            integration.disconnect()
            integration.status = ExternalIntegration.Status.NEEDS_REAUTH
            integration.calendar_enabled = True
            integration.enabled_scopes = [CALENDAR_SCOPE]
            messages.warning(request, ui_text('Google did not grant the approved Calendar permissions. Reconnect Google Calendar to continue.'))
        else:
            access_token = token_response.get('access_token', '')
            integration.access_token = access_token
            integration.refresh_token = token_response.get('refresh_token', integration.refresh_token if grants_are_approved(integration.granted_scopes) else '')
            integration.granted_scopes = grants
            integration.token_expires_at = token_expiry_from_response(token_response)
            integration.account_email = fetch_google_account_email(access_token) if access_token else ''
            integration.status = ExternalIntegration.Status.CONNECTED
            integration.connected_at = timezone.now()
        integration.send_email_enabled = False
        integration.read_email_enabled = False
        integration.file_storage_enabled = False
        integration.oauth_state = ''
        integration.full_clean()
        integration.save()
        request.session.pop('google_oauth_state', None)
        request.session.pop('google_oauth_integration_id', None)
        log_audit_event(
            request,
            AuditLog.Action.UPDATE,
            'practices.ExternalIntegration',
            integration.pk,
            practice=practice,
            metadata={'provider': 'google', 'connected': not missing_scopes, 'granted_scopes': integration.granted_scopes},
        )
        return redirect('practice_settings:integrations')


class GoogleOAuthDisconnectView(PracticeContextMixin, View):
    def post(self, request):
        practice = self.get_practice()
        integration = ExternalIntegration.objects.filter(practice=practice, provider=ExternalIntegration.Provider.GOOGLE).first()
        if integration:
            integration.disconnect()
            integration.send_email_enabled = False
            integration.read_email_enabled = False
            integration.calendar_enabled = False
            integration.file_storage_enabled = False
            integration.save()
            log_audit_event(
                request,
                AuditLog.Action.UPDATE,
                'practices.ExternalIntegration',
                integration.pk,
                practice=practice,
                metadata={'provider': 'google', 'disconnected': True},
            )
        return redirect('practice_settings:integrations')


class DropboxIntegrationUpdateView(PracticeContextMixin, View):
    def post(self, request):
        practice = self.get_practice()
        integration = ExternalIntegration.objects.filter(practice=practice, provider=ExternalIntegration.Provider.DROPBOX).first()
        form = DropboxIntegrationForm(request.POST, instance=integration, practice=practice)
        if form.is_valid():
            integration = form.save()
            log_audit_event(
                request,
                AuditLog.Action.UPDATE,
                'practices.ExternalIntegration',
                integration.pk,
                practice=practice,
                metadata={'provider': 'dropbox', 'file_storage_enabled': integration.file_storage_enabled},
            )
        return redirect('practice_settings:integrations')


class GoogleWorkspaceView(PracticeContextMixin, TemplateView):
    template_name = 'settings/google_workspace.html'

    def get_integration(self):
        practice = self.get_practice()
        return ExternalIntegration.objects.filter(
            practice=practice,
            provider=ExternalIntegration.Provider.GOOGLE,
            status=ExternalIntegration.Status.CONNECTED,
        ).first()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        integration = self.get_integration()
        context['google_integration'] = integration
        context['gmail_messages'] = []
        context['calendar_events'] = []
        context['google_error'] = ''
        if not integration:
            context['google_error'] = 'Connect Google first.'
            return context
        try:
            if integration.calendar_enabled:
                context['calendar_events'] = list_calendar_events(integration)
        except Exception:
            # Provider exceptions may contain request URLs, tokens or calendar data.
            context['google_error'] = 'Calendar could not be loaded. Try again or reconnect Google in integrations.'
        return context


class GmailSendView(PracticeContextMixin, View):
    def post(self, request):
        raise PermissionDenied('Gmail sending is not available. Connect Google Calendar in integrations.')
