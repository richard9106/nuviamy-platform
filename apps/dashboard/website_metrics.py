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
        request.blog_article = blog_attribution(request)
        response = self.get_response(request)
        if (request.method == 'GET' and response.status_code == 200
                and request.path in TRACKED_PATHS
                and not request.user.is_authenticated):
            record_metric(request, 'pageview')
            from .blog import ARTICLES
            slug = next((slug for slug in ARTICLES if request.path == f'/blog/{slug}/'), '')
            if slug:
                record_blog_metric(request, slug, 'view')
        return response


def blog_attribution(request):
    """Accept only known public article identifiers; no arbitrary URLs or storage."""
    from .blog import ARTICLES
    value = request.POST.get('marketing_article') if request.method == 'POST' else request.GET.get('blog_article')
    return value if value in ARTICLES else ''


def record_blog_metric(request, article, event):
    from .models import BlogMetric
    from .blog import ARTICLES
    allowed_paths = {f'/blog/{article}/', f'/blog/{article}/download/', f'/blog/{article}/start/', f'/blog/{article}/explore/', '/accounts/signup/'}
    if request.path not in allowed_paths:
        return
    if not settings.PUBLIC_WEBSITE_METRICS_ENABLED or article not in ARTICLES or event not in {
            'view', 'download', 'product_click', 'trial_click', 'signup'}:
        return
    if getattr(getattr(request, 'user', None), 'is_authenticated', False):
        return
    if any(bot in request.META.get('HTTP_USER_AGENT', '').lower()
           for bot in ('bot', 'crawler', 'spider', 'headless', 'curl', 'wget')):
        return
    try:
        with transaction.atomic():
            row, _ = BlogMetric.objects.get_or_create(day=timezone.localdate(), article=article,
                source=acquisition_source(request), event=event)
            BlogMetric.objects.filter(pk=row.pk).update(count=F('count') + 1)
    except DatabaseError:
        logger.warning('Public resource counter unavailable')
