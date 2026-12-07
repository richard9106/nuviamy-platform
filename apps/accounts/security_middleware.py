from .review_access import requires_email_verification, is_review_identity, review_access_valid
import time
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import logout
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.cache import patch_cache_control
from django.utils.deprecation import MiddlewareMixin

from apps.rate_limit import PostRateLimitMixin
from .access import must_change_password
from .security import requires_mfa, security_state, verified


class SecuritySessionMiddleware(MiddlewareMixin):
    def process_view(self, request, view_func, view_args, view_kwargs):
        if request.resolver_match.view_name in {'set_language', 'javascript_catalog'}:
            return None
        if request.method == 'POST' and request.resolver_match.view_name == 'admin:login':
            limiter = PostRateLimitMixin()
            limiter.request = request
            limiter.rate_limit_scope = 'login'
            limiter.rate_limit_count = 10
            limiter.rate_limit_seconds = 900
            if limiter.is_rate_limited():
                request._audit_denied_reason = 'rate_limited'
                response = HttpResponse('Too many requests. Please try again later.', status=429)
                response['Retry-After'] = '900'
                return response
        if not request.user.is_authenticated:
            return None
        if is_review_identity(request.user) and not review_access_valid(request.user):
            logout(request)
            return HttpResponse('Review access is unavailable or has expired.', status=403)
        request._security_authenticated = True
        now = time.time()
        session = request.session
        state = security_state(request.user)
        request.account_security = state
        started = session.get('security_started_at', 0)
        last = session.get('security_last_activity', 0)
        if (session.get('security_version') != str(state.session_version)
                or now - started >= settings.SECURITY_ABSOLUTE_TIMEOUT
                or now - last >= settings.SECURITY_IDLE_TIMEOUT):
            request._audit_denied_reason = 'session_expired_or_revoked'
            logout(request)
            if request.resolver_match.view_name == 'security_session':
                return JsonResponse({'authenticated': False}, status=401)
            return redirect(reverse('login') + '?session_expired=1')
        session['security_last_activity'] = now
        name = request.resolver_match.view_name
        if name in {'login', 'logout', 'admin:login', 'admin:logout'}:
            return None
        pending_mfa = requires_mfa(request.user) and not verified(request, state)
        if pending_mfa and now - session.get('security_password_at', 0) >= settings.SECURITY_CHALLENGE_TIMEOUT:
            request._audit_denied_reason = 'session_expired_or_revoked'
            logout(request)
            return redirect(reverse('login') + '?session_expired=1')
        from .email_security import email_verified
        if requires_email_verification(request.user) and not email_verified(request):
            if now - session.get('security_password_at', 0) >= settings.SECURITY_CHALLENGE_TIMEOUT:
                logout(request)
                return redirect(reverse('login') + '?session_expired=1')
            if name != 'email_security_challenge':
                if name == 'security_session':
                    return JsonResponse({'authenticated': False}, status=401)
                if not request.path.startswith('/accounts/security/'):
                    session['security_next'] = request.get_full_path()
                return redirect('email_security_challenge')
            return None
        if must_change_password(request.user):
            if name == 'force_password_change' or (name == 'security_session' and not requires_mfa(request.user)):
                return None
            request._audit_denied_reason = 'password_change_required'
            return redirect('force_password_change')
        if pending_mfa:
            target = 'mfa_challenge' if state.confirmed else 'mfa_setup'
            if name != target:
                request._audit_denied_reason = 'mfa_required'
                if not request.path.startswith('/accounts/security/'):
                    session['security_next'] = request.path
                if name == 'security_session':
                    return JsonResponse({'authenticated': False}, status=401)
                return redirect(target)
            return None
        sensitive = name == 'practice_data_export' or (
            request.method == 'POST' and name in {'team_management', 'team_member_action', 'profile_settings'})
        contract_signing = name == 'clinical_contract_sign' and request.method == 'POST'
        standard_signing = name == 'clinical_contracts' and request.method == 'POST' and 'hipaa_role' not in request.POST
        video_signing = name == 'telehealth:settings' and request.method == 'POST' and request.POST.get('action') == 'enable'
        provider_signing = (name == 'admin:accounts_clinicalcontractbundle_add' and request.method == 'POST'
                            and bool(request.POST.get('execute_as_provider')))
        fresh_export = name == 'practice_data_export'
        platform_action = name.startswith('staff_') and request.method == 'POST'
        if (fresh_export or platform_action or (settings.MFA_REQUIRED and sensitive) or contract_signing or standard_signing or provider_signing or video_signing) and now - session.get('security_auth_at', 0) >= settings.SECURITY_REAUTH_TIMEOUT:
            request._audit_denied_reason = 'fresh_authentication_required'
            target = reverse('clinical_contract_review', kwargs={'pk': view_kwargs['pk']}) if contract_signing else request.path
            if fresh_export:
                # Return to the form: replaying a POST-only download as GET gives 405.
                target = reverse('profile_settings') + '#practice-data-export'
            if name == 'staff_user_action':
                target = reverse('staff_users')
            return redirect(reverse('security_reauthenticate') + '?' + urlencode({'next': target}))
        return None

    def process_response(self, request, response):
        if getattr(request, '_security_authenticated', False):
            patch_cache_control(response, no_store=True, no_cache=True, private=True, max_age=0)
            # Same-origin referrers are required for HTTPS CSRF checks when Origin is absent.
            response['Referrer-Policy'] = 'same-origin'
        if request.path.startswith('/accounts/invitations/') or request.path.startswith('/password-reset/'):
            patch_cache_control(response, no_store=True, no_cache=True, private=True, max_age=0)
            # Hide the one-time token on the initial redirect. The form URL has
            # already replaced it with a non-secret sentinel; same-origin lets
            # HTTPS CSRF checks work in browsers/webviews that omit Origin.
            match = getattr(request, 'resolver_match', None)
            tokenless_form = bool(match and match.kwargs.get('token') == 'set-password')
            response['Referrer-Policy'] = 'same-origin' if tokenless_form else 'no-referrer'
        if request.path.startswith('/accounts/security/'):
            response['Content-Security-Policy'] = "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'self'"
        return response
