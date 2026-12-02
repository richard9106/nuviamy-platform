from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.utils import timezone
from apps.accounts.access import (
    get_practice_for_user,
    has_practice_permission,
    is_client_user,
)
from apps.accounts.models import UserProfile
from apps.billing.access import subscription_access

TOOLS = {
    "appointments": ("Schedule sessions", "appointments", "create"),
    "form": ("Prepare a form template", "intake", "create"),
    "invoice": ("Prepare a draft invoice", "billing", "create"),
    "task": ("Create a task", "tasks", "create"),
    "availability": ("Add available hours", "appointments", "edit"),
}


def enabled(user):
    if not settings.PRACTICE_AI_ENABLED:
        return False
    practice = get_practice_for_user(user)
    profile = getattr(user, "nuvia_profile", None)
    return bool(
        settings.PRACTICE_AI_ENABLED
        and user.is_active
        and practice
        and profile
        and profile.role
        in {UserProfile.Role.OWNER, UserProfile.Role.ADMIN, UserProfile.Role.THERAPIST}
        and not is_client_user(user)
        and (
            settings.PRACTICE_AI_GENERAL_AVAILABLE
            or practice.pk in settings.PRACTICE_AI_PRACTICE_IDS
        )
    )


def require_access(user, tool=None, write=False):
    if not enabled(user):
        raise Http404
    practice = get_practice_for_user(user)
    if write and subscription_access(practice)["mode"] != "full":
        raise PermissionDenied("An active workspace is required.")
    if tool:
        if tool not in TOOLS:
            raise PermissionDenied
        _, resource, action = TOOLS[tool]
        if not (
            has_practice_permission(user, resource, "view")
            and has_practice_permission(user, resource, action)
        ):
            raise PermissionDenied
        if tool == "availability" and user.nuvia_profile.role not in {"owner", "admin"}:
            raise PermissionDenied
    return practice


def allowance(practice):
    addon = getattr(practice, "ai_addon", None)
    paid = bool(
        addon
        and addon.status in {"active", "trialing"}
        and addon.access_until
        and addon.access_until > timezone.now()
    )
    return 1000 if paid else 100


def context(request):
    user = getattr(request, "user", None)
    return {
        "practice_ai_available": bool(user and user.is_authenticated and enabled(user))
    }
