"""Anonymous daily counters for public marketing pages, never clinical routes."""
import logging
from urllib.parse import urlsplit

from django.conf import settings
from django.db import DatabaseError, transaction
from django.db.models import F
from django.utils import timezone

from .marketing import BLOG_PATHS, PUBLIC_WEBSITE_PATHS
from .models import WebsiteMetric

logger = logging.getLogger(__name__)
SOURCES = {'aws_showcase', 'linkedin', 'tiktok', 'instagram', 'youtube', 'search'}
REFERRERS = {'startups.aws.com': 'aws_showcase', 'linkedin.com': 'linkedin',
             'www.linkedin.com': 'linkedin', 'www.google.com': 'search',
             'www.bing.com': 'search', 'www.tiktok.com': 'tiktok',
             'www.instagram.com': 'instagram', 'www.youtube.com': 'youtube'}
TRACKED_PATHS = (PUBLIC_WEBSITE_PATHS | BLOG_PATHS) - {'/robots.txt', '/sitemap.xml'}


def acquisition_source(request):
    value = request.POST.get('marketing_source') if request.method == 'POST' else request.GET.get('utm_source')
    if value in SOURCES:
        return value
    try:
        return REFERRERS.get(urlsplit(request.META.get('HTTP_REFERER', '')).hostname, 'direct_other')
    except ValueError:
        return 'direct_other'


def record_metric(request, event):
    if not settings.PUBLIC_WEBSITE_METRICS_ENABLED:
        return
    if any(bot in request.META.get('HTTP_USER_AGENT', '').lower()
           for bot in ('bot', 'crawler', 'spider', 'headless', 'curl', 'wget')):
        return
    source = acquisition_source(request)
    try:
        # Fail independently of registration/support transactions.
        with transaction.atomic():
            row, _ = WebsiteMetric.objects.get_or_create(day=timezone.localdate(), source=source, event=event)
            WebsiteMetric.objects.filter(pk=row.pk).update(count=F('count') + 1)
    except DatabaseError:
        logger.warning('Public website counter unavailable')


class PublicWebsiteMetricsMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path not in TRACKED_PATHS and request.path != '/accounts/signup/':
            return self.get_response(request)
        request.marketing_source = acquisition_source(request)
        response = self.get_response(request)
        if (request.method == 'GET' and response.status_code == 200
                and request.path in TRACKED_PATHS
                and not request.user.is_authenticated):
            record_metric(request, 'pageview')
        return response
