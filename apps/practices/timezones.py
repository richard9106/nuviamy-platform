"""Activate the practice's display/input time zone only for this request."""
from django.utils.translation import gettext_lazy as ui_text

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from django.utils import timezone


class PracticeTimezoneMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        zone = "UTC"
        if request.user.is_authenticated:
            profile = getattr(request.user, "nuvia_profile", None)
            access = getattr(request.user, "client_portal_access", None)
            practice = access.practice if access else getattr(profile, "practice", None)
            if practice:
                zone = practice.time_zone
        try:
            selected = ZoneInfo(zone)
        except (ZoneInfoNotFoundError, ValueError):
            selected = ZoneInfo("UTC")
        with timezone.override(selected):
            return self.get_response(request)


def validate_time_zone(value):
    from django.core.exceptions import ValidationError

    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError, TypeError) as error:
        raise ValidationError(ui_text("Choose a valid IANA time zone.")) from error
