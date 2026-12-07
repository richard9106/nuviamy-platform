from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch
from django.contrib.auth.models import AnonymousUser
from django.db import OperationalError
from django.test import SimpleTestCase, TestCase, RequestFactory, override_settings
from django.urls import reverse
from .blog import ARTICLES, ARTICLE_DEMOS
from .blog_resources import RESOURCES
from .models import BlogMetric
from .website_metrics import (
    PublicWebsiteMetricsMiddleware,
    blog_attribution,
    record_blog_metric,
)
from .test_marketing_seo import MetadataParser


@override_settings(
    PUBLIC_WEBSITE_METRICS_ENABLED=False,
    STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {
            "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        },
    },
)
class BlogResourcePagesTests(SimpleTestCase):
    def test_all_articles_have_resources_demonstrations_and_task_ctas(self):
        self.assertEqual(len(ARTICLES), 8)
        self.assertEqual(set(ARTICLES), set(RESOURCES))
        self.assertEqual(set(ARTICLES), set(ARTICLE_DEMOS))
        for slug, article in ARTICLES.items():
            with self.subTest(slug=slug):
                path = reverse("blog_article", args=[slug])
                response = self.client.get(
                    path + "?utm_source=search&blog_article=private@example.invalid"
                )
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "Download free PDF")
                self.assertContains(response, article.get("trial_label", "Start your free trial"))
                self.assertContains(response, "No email or account required")
                self.assertContains(response, "Fictional demonstration data")
                self.assertNotContains(response, "By the NuviaMy team")
                self.assertNotContains(response, "private@example.invalid")
                parser = MetadataParser()
                parser.feed(response.content.decode())
                self.assertEqual(parser.canonicals, ["https://nuviamy.com" + path])
                self.assertEqual(parser.h1_count, 1)
                self.assertEqual(parser.schemas[0]["@type"], "Article")
                self.assertEqual(parser.schemas[0]["headline"], article["title"])
                self.assertEqual(parser.schemas[0]["dateModified"], article.get("updated", "2026-12-05"))
                self.assertEqual(parser.schemas[0]["datePublished"], article.get("published", "2026-12-05"))
                self.assertNotIn("aggregateRating", parser.schemas[0])

    def test_budget_is_a_local_calculator_and_new_articles_keep_distinct_task_links(self):
        response = self.client.get(reverse("blog_article", args=["private-practice-startup-costs"]))
        self.assertContains(response, "data-practice-budget")
        self.assertContains(response, "marketing/practice-budget.js")
        self.assertContains(response, "not sent to NuviaMy")
        self.assertContains(response, "Illustrative monthly operating contribution")
        for slug in ("soap-vs-dap-vs-birp-notes", "private-practice-startup-costs", "how-to-choose-ehr-solo-therapy-practice"):
            with self.subTest(slug=slug):
                response = self.client.get(reverse("blog_explore", args=[slug]))
                self.assertEqual(urlsplit(response["Location"]).path, reverse(ARTICLES[slug]["product_url"]))
                response = self.client.get(reverse("blog_start", args=[slug]))
                self.assertEqual(parse_qs(urlsplit(response["Location"]).query)["blog_article"], [slug])

    def test_downloads_are_valid_public_pdf_attachments_without_indexing(self):
        for slug in ARTICLES:
            response = self.client.get(reverse("blog_download", args=[slug]))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Content-Type"], "application/pdf")
            self.assertIn("attachment;", response["Content-Disposition"])
            self.assertIn(slug, response["Content-Disposition"])
            self.assertEqual(response["X-Robots-Tag"], "noindex")
            data = b"".join(response.streaming_content)
            self.assertTrue(data.startswith(b"%PDF-"))
            self.assertGreater(len(data), 1500)
            response.close()

    def test_unknown_resources_and_post_attempts_are_rejected(self):
        for name in ("blog_article", "blog_download", "blog_start", "blog_explore"):
            self.assertEqual(
                self.client.get(reverse(name, args=["unknown-guide"])).status_code, 404
            )
            self.assertEqual(
                self.client.post(
                    reverse(name, args=[next(iter(ARTICLES))])
                ).status_code,
                405,
            )

    def test_ctas_preserve_only_allowlisted_attribution_and_cannot_redirect_offsite(
        self,
    ):
        slug = next(iter(ARTICLES))
        for name, target in [
            ("blog_start", "signup"),
            ("blog_explore", ARTICLES[slug]["product_url"]),
        ]:
            response = self.client.get(
                reverse(name, args=[slug])
                + "?utm_source=search&next=https://evil.example/&email=private@example.invalid"
            )
            location = urlsplit(response["Location"])
            self.assertEqual(location.path, reverse(target))
            self.assertFalse(location.netloc)
            self.assertEqual(
                parse_qs(location.query),
                {"blog_article": [slug], "utm_source": ["search"]},
            )
            self.assertEqual(response["X-Robots-Tag"], "noindex")
        response = self.client.get(
            reverse("blog_start", args=[slug]) + "?utm_source=private@example.invalid"
        )
        self.assertNotIn("private@example.invalid", response["Location"])

    def test_index_and_sitemap_link_only_canonical_editorial_pages(self):
        index = self.client.get(reverse("blog"))
        sitemap = self.client.get(reverse("sitemap_xml"))
        for slug in ARTICLES:
            path = reverse("blog_article", args=[slug])
            self.assertContains(index, path)
            self.assertContains(sitemap, "https://nuviamy.com" + path)
        self.assertNotContains(sitemap, "/download/")
        self.assertNotContains(sitemap, "/explore/")


@override_settings(PUBLIC_WEBSITE_METRICS_ENABLED=True)
class BlogResourceMetricsTests(TestCase):
    def request(self, path, method="get", data=None):
        request = getattr(RequestFactory(), method)(
            path, data=data or {}, HTTP_USER_AGENT="Fictional browser"
        )
        request.user = AnonymousUser()
        return request

    def test_views_are_counted_separately_and_only_for_successful_public_requests(self):
        from django.http import HttpResponse

        slug = next(iter(ARTICLES))
        middleware = PublicWebsiteMetricsMiddleware(lambda request: HttpResponse())
        middleware(self.request(f"/blog/{slug}/?utm_source=search"))
        row = BlogMetric.objects.get()
        self.assertEqual(
            (row.article, row.event, row.source, row.count), (slug, "view", "search", 1)
        )
        bad = PublicWebsiteMetricsMiddleware(lambda request: HttpResponse(status=404))
        bad(self.request(f"/blog/{slug}/"))
        self.assertEqual(BlogMetric.objects.get().count, 1)
        with patch(
            "apps.dashboard.website_metrics.blog_attribution",
            side_effect=AssertionError("must not inspect"),
        ):
            middleware(self.request("/clients/1/?blog_article=" + slug))

    def test_invalid_identifiers_crawlers_and_signed_in_users_are_not_recorded(self):
        slug = next(iter(ARTICLES))
        request = self.request(f"/blog/{slug}/")
        record_blog_metric(request, "private@example.invalid", "view")
        record_blog_metric(request, slug, "patient_record")
        request.META["HTTP_USER_AGENT"] = "Googlebot"
        record_blog_metric(request, slug, "view")
        request.META["HTTP_USER_AGENT"] = "Browser"
        request.user = type("User", (), {"is_authenticated": True})()
        record_blog_metric(request, slug, "view")
        self.assertFalse(BlogMetric.objects.exists())
        self.assertEqual(
            blog_attribution(
                self.request("/accounts/signup/?blog_article=private@example.invalid")
            ),
            "",
        )

    def test_posted_attribution_is_allowlisted_and_counter_stores_no_identity(self):
        slug = next(iter(ARTICLES))
        request = self.request(
            "/accounts/signup/",
            "post",
            {
                "marketing_article": slug,
                "marketing_source": "tiktok",
                "email": "private@example.invalid",
            },
        )
        record_blog_metric(request, blog_attribution(request), "signup")
        row = BlogMetric.objects.get()
        self.assertEqual(
            (row.article, row.source, row.event), (slug, "tiktok", "signup")
        )
        self.assertEqual(
            {field.name for field in BlogMetric._meta.fields},
            {"id", "day", "article", "source", "event", "count"},
        )

    def test_metrics_failure_does_not_break_resource_delivery(self):
        slug = next(iter(ARTICLES))
        request = self.request(f"/blog/{slug}/download/")
        with patch.object(
            BlogMetric.objects,
            "get_or_create",
            side_effect=OperationalError("private database detail"),
        ):
            with self.assertLogs(
                "apps.dashboard.website_metrics", level="WARNING"
            ) as logs:
                record_blog_metric(request, slug, "download")
        self.assertNotIn("private database detail", "".join(logs.output))

    def test_completed_signup_keeps_article_attribution_without_a_visitor_identifier(
        self,
    ):
        from apps.accounts.standard_agreements import offer_digest

        slug = "therapy-intake-checklist"
        data = {
            "accept_terms": True,
            "legal_name": "Fictional practice",
            "registered_address": "Fictional address, US",
            "representative_title": "Owner",
            "agreement_digest": offer_digest(),
            "practice_name": "Blog demo",
            "practice_type": "solo",
            "first_name": "Demo",
            "last_name": "Owner",
            "email": "blog-signup@example.invalid",
            "password1": "FictionalWelcome2026!",
            "password2": "FictionalWelcome2026!",
            "license_number": "fictional-blog",
            "license_state": "CA",
            "country_code": "US",
            "billing_currency": "USD",
            "time_zone": "America/Los_Angeles",
            "marketing_article": slug,
            "marketing_source": "search",
        }
        response = self.client.post(reverse("signup"), data)
        self.assertEqual(response.status_code, 302)
        row = BlogMetric.objects.get(article=slug, event="signup")
        self.assertEqual((row.source, row.count), ("search", 1))
        self.assertEqual(BlogMetric.objects.count(), 1)

    def test_unsuccessful_signup_does_not_count_as_registration(self):
        slug = next(iter(ARTICLES))
        self.client.post(
            reverse("signup"), {"marketing_article": slug, "marketing_source": "search"}
        )
        self.assertFalse(BlogMetric.objects.filter(event="signup").exists())
