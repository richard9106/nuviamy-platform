from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.db import OperationalError
from django.http import HttpResponse
from django.test import RequestFactory, TestCase, override_settings

from .models import WebsiteMetric
from .website_metrics import PublicWebsiteMetricsMiddleware, acquisition_source, record_metric


@override_settings(PUBLIC_WEBSITE_METRICS_ENABLED=True)
class WebsiteMetricTests(TestCase):
    def request(self, path='/', **headers):
        request = RequestFactory().get(path, **headers)
        request.user = AnonymousUser()
        return request

    def test_only_successful_anonymous_public_gets_are_counted(self):
        middleware = PublicWebsiteMetricsMiddleware(lambda request: HttpResponse('ok'))
        for path in ('/', '/?email=private@example.test', '/clients/1/', '/portal/', '/robots.txt', '/does-not-exist/'):
            middleware(self.request(path))
        self.assertEqual(list(WebsiteMetric.objects.values_list('source', 'event', 'count')),
                         [('direct_other', 'pageview', 2)])
        middleware = PublicWebsiteMetricsMiddleware(lambda request: HttpResponse(status=404))
        middleware(self.request('/'))
        request = self.request('/')
        request.user = type('User', (), {'is_authenticated': True})()
        PublicWebsiteMetricsMiddleware(lambda request: HttpResponse('ok'))(request)
        self.assertEqual(WebsiteMetric.objects.get().count, 2)

    def test_clinical_requests_do_not_inspect_body_or_referrer(self):
        request = self.request('/clients/1/')
        with patch('apps.dashboard.website_metrics.acquisition_source', side_effect=AssertionError('must not inspect')):
            self.assertEqual(PublicWebsiteMetricsMiddleware(lambda request: HttpResponse('ok'))(request).status_code, 200)

    def test_allowlisted_sources_and_referral_hosts_only(self):
        self.assertEqual(acquisition_source(self.request('/?utm_source=aws_showcase')), 'aws_showcase')
        self.assertEqual(acquisition_source(self.request('/', HTTP_REFERER='https://startups.aws.com/private?email=x')), 'aws_showcase')
        self.assertEqual(acquisition_source(self.request('/?utm_source=private@example.test', HTTP_REFERER='https://startups.aws.com.evil.test/')), 'direct_other')
        request = RequestFactory().post('/accounts/signup/', {'marketing_source': 'linkedin'})
        record_metric(request, 'signup')
        self.assertEqual(WebsiteMetric.objects.get().source, 'linkedin')
        self.assertEqual(WebsiteMetric.objects.get().event, 'signup')

    def test_crawlers_and_disabled_metrics_are_excluded(self):
        record_metric(self.request(HTTP_USER_AGENT='Googlebot'), 'pageview')
        with override_settings(PUBLIC_WEBSITE_METRICS_ENABLED=False):
            record_metric(self.request(), 'pageview')
        self.assertFalse(WebsiteMetric.objects.exists())

    def test_database_failure_does_not_break_public_pages(self):
        middleware = PublicWebsiteMetricsMiddleware(lambda request: HttpResponse('ok'))
        with patch.object(WebsiteMetric.objects, 'get_or_create', side_effect=OperationalError('private database detail')):
            with self.assertLogs('apps.dashboard.website_metrics', level='WARNING') as logs:
                self.assertEqual(middleware(self.request()).status_code, 200)
        self.assertNotIn('private database detail', ''.join(logs.output))
