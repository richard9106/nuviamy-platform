"""Fail-closed boundary for non-clinical staff, including mixed clinical pages.

Assistants use purpose-built projections, never the existing chart/intake views.
JSON permissions cannot extend this ceiling, even for an old therapist account.
"""
from django.http import HttpResponseForbidden
from django.shortcuts import redirect
from django.utils.deprecation import MiddlewareMixin

from .models import UserProfile

ASSISTANT_CEILING = {
    'clients': {'view': True, 'create': True, 'edit': True, 'delete': False},
    'appointments': {'view': True, 'create': True, 'edit': True, 'delete': False},
    'intake': {'view': True, 'create': True, 'edit': False, 'delete': False},
    'billing': {'view': True, 'create': True, 'edit': False, 'delete': False},
}
DEFAULT_ASSISTANT_PERMISSIONS = {
    **{key: dict(value) for key, value in ASSISTANT_CEILING.items() if key != 'billing'},
    'billing': {action: False for action in ('view', 'create', 'edit', 'delete')},
}


def assistant_permission(user, resource, action):
    profile = getattr(user, 'nuvia_profile', None)
    if not user.is_active or not profile or profile.role != UserProfile.Role.ASSISTANT:
        return False
    permissions = profile.permissions or DEFAULT_ASSISTANT_PERMISSIONS
    # Creating/editing also requires read access to that administrative area.
    grants = permissions.get(resource, {})
    return bool(ASSISTANT_CEILING.get(resource, {}).get(action) and grants.get('view') and grants.get(action))


class AssistantBoundaryMiddleware(MiddlewareMixin):
    security_routes = {
        'login', 'logout', 'force_password_change', 'email_security_challenge',
        'security_settings', 'security_session', 'security_reauthenticate',
        'mfa_setup', 'mfa_challenge', 'mfa_recovery_codes',
        'password_reset', 'password_reset_done', 'password_reset_confirm', 'password_reset_complete',
        'appearance_preferences',
    }
    workspace_routes = {
        'assistant_workspace', 'assistant_contact', 'assistant_contact_create',
        'assistant_appointment', 'assistant_appointment_create', 'assistant_cancel',
        'assistant_portal_invite', 'assistant_payment',
    }

    def process_view(self, request, view_func, view_args, view_kwargs):
        profile = getattr(request.user, 'nuvia_profile', None) if request.user.is_authenticated else None
        if not profile or profile.role != UserProfile.Role.ASSISTANT:
            return None
        name = request.resolver_match.view_name
        if name == 'dashboard':
            return redirect('assistant_workspace')
        if name in self.security_routes | self.workspace_routes:
            return None
        request._audit_denied_reason = 'assistant_nonclinical_boundary'
        return HttpResponseForbidden('This account has administrative access only. Use your administrative workspace.')
