"""Public guides for therapists who run a private practice."""

import json
from datetime import date
from urllib.parse import urlencode
from django.http import Http404, FileResponse, HttpResponseRedirect
from django.urls import reverse
from django.views.decorators.http import require_safe
from django.contrib.staticfiles import finders
from django.contrib.staticfiles.storage import staticfiles_storage
from .blog_resources import RESOURCES

from django.shortcuts import render


ARTICLES = {
    "soap-vs-dap-vs-birp-notes": {
        "title": "SOAP vs. DAP vs. BIRP Notes: Examples for Therapists",
        "description": "Compare three progress note formats, see a fictional session organized each way, and download a blank worksheet for your own documentation workflow.",
        "category": "Clinical documentation",
        "product_url": "clinical_notes_software",
        "product_label": "Explore the NuviaMy clinical note workflow",
        "trial_label": "Try your note workflow in NuviaMy",
        "body": "marketing/blog/note_formats.html",
        "published": "2026-12-07",
        "updated": "2026-12-07",
    },
    "private-practice-startup-costs": {
        "title": "Private Practice Startup Costs: A Budget Worksheet for Therapists",
        "description": "Separate one-time and monthly practice costs, try a private browser-only budget calculator, and download a printable planning worksheet.",
        "category": "Starting a practice",
        "product_url": "pricing",
        "product_label": "Check NuviaMy pricing and what is included",
        "trial_label": "Explore NuviaMy with a free trial",
        "body": "marketing/blog/startup_budget.html",
        "published": "2026-12-07",
        "updated": "2026-12-07",
    },
    "how-to-choose-ehr-solo-therapy-practice": {
        "title": "How to Choose an EHR for a Solo Therapy Practice",
        "description": "Use a practical EHR evaluation checklist to compare scheduling, notes, forms, client access, costs and exports against your real first-session workflow.",
        "category": "Choosing practice software",
        "product_url": "therapy_practice_management",
        "product_label": "See the practice workflows NuviaMy supports",
        "trial_label": "Test your first-session workflow",
        "body": "marketing/blog/choose_ehr.html",
        "published": "2026-12-07",
        "updated": "2026-12-07",
    },
    "private-practice-checklist-for-therapists": {
        "title": "Private Practice Checklist for Therapists",
        "description": "Set up your scheduling, intake, notes, and billing workflows, then test the first-client experience with a fictional appointment.",
        "category": "Starting a practice",
        "product_url": "therapy_practice_management",
        "product_label": "Explore NuviaMy for private practice",
        "body": "marketing/blog/private_practice_checklist.html",
    },
    "therapy-progress-note-template": {
        "title": "Therapy Progress Note Template and Example",
        "description": "Use this copyable documentation outline and a fictional example to set up a consistent progress note workflow for your practice.",
        "category": "Clinical documentation",
        "product_url": "clinical_notes_software",
        "product_label": "See how to write and find notes in NuviaMy",
        "body": "marketing/blog/progress_note_template.html",
    },
    "therapy-intake-checklist": {
        "title": "Therapy Intake Checklist for a First Appointment",
        "description": "Prepare a clear intake process, from sending forms to checking what has been returned before a client's first appointment.",
        "category": "Client onboarding",
        "product_url": "client_portal_software",
        "product_label": "Explore the NuviaMy client portal and forms",
        "body": "marketing/blog/therapy_intake_checklist.html",
    },
    "therapy-appointment-cancellation-email-templates": {
        "title": "Therapy Appointment Cancellation Email Templates",
        "description": "Copy practical cancellation and rescheduling messages, then check the calendar, recipient and practice policy before sending.",
        "category": "Scheduling and communication",
        "product_url": "therapy_scheduling_software",
        "product_label": "Explore the NuviaMy appointment workflow",
        "body": "marketing/blog/cancellation_templates.html",
    },
    "administrative-assistant-calendar-access-for-therapists": {
        "title": "Give Your Assistant Calendar Access Without Sharing Clinical Notes",
        "description": "Delegate scheduling, contacts and portal invitations with a separate administrative role. Use this checklist to review access and hand-offs.",
        "category": "Practice team",
        "product_url": "features",
        "product_label": "Explore administrative assistant access",
        "body": "marketing/blog/assistant_access.html",
    },
}


ARTICLE_DEMOS = {
    "soap-vs-dap-vs-birp-notes": (
        "marketing/clinical-notes/create.webp",
        "NuviaMy clinical note editor with fictional demonstration data",
    ),
    "private-practice-startup-costs": (
        "marketing/product-overview.webp",
        "NuviaMy practice dashboard with fictional demonstration data",
    ),
    "how-to-choose-ehr-solo-therapy-practice": (
        "marketing/product-overview.webp",
        "NuviaMy workspace used for a fictional first-session rehearsal",
    ),
    "private-practice-checklist-for-therapists": (
        "marketing/product-overview.webp",
        "NuviaMy practice workspace with fictional demonstration data",
    ),
    "therapy-progress-note-template": (
        "marketing/clinical-notes/create.webp",
        "NuviaMy note editor with fictional demonstration data",
    ),
    "therapy-intake-checklist": (
        "marketing/product-forms.webp",
        "NuviaMy client forms workspace with fictional demonstration data",
    ),
    "therapy-appointment-cancellation-email-templates": (
        "marketing/product-scheduling.webp",
        "NuviaMy calendar with fictional demonstration appointments",
    ),
    "administrative-assistant-calendar-access-for-therapists": (
        "marketing/blog/assistant-workspace.webp",
        "NuviaMy administrative workspace with fictional demonstration data",
    ),
}


def get_article(slug):
    if slug not in ARTICLES:
        raise Http404
    return ARTICLES[slug]


def attributed_url(request, path, slug):
    from .website_metrics import acquisition_source, SOURCES

    params = {"blog_article": slug}
    source = acquisition_source(request)
    if source in SOURCES:
        params["utm_source"] = source
    return path + "?" + urlencode(params)


@require_safe
def blog_index(request):
    return render(request, "marketing/blog/index.html", {"articles": ARTICLES})


@require_safe
def blog_article(request, slug):
    article = get_article(slug)
    request.blog_article = slug
    schema = {
        "@context": "https://schema.org",
        "@type": "Article",
        "headline": article["title"],
        "description": article["description"],
        "datePublished": article.get("published", "2026-12-05"),
        "dateModified": article.get("updated", "2026-12-05"),
        "mainEntityOfPage": "https://nuviamy.com"
        + reverse("blog_article", args=[slug]),
        "author": {
            "@type": "Organization",
            "name": "NuviaMy",
            "url": "https://nuviamy.com/",
        },
        "publisher": {
            "@type": "Organization",
            "name": "NuviaMy",
            "url": "https://nuviamy.com/",
        },
    }
    return render(
        request,
        "marketing/blog/article.html",
        {
            "article": article,
            "article_updated": date.fromisoformat(article.get("updated", "2026-12-05")),
            "article_slug": slug,
            "resource": RESOURCES[slug],
            "demo": ARTICLE_DEMOS[slug],
            "article_schema": json.dumps(schema).replace("<", r"\u003c"),
            "trial_url": attributed_url(
                request, reverse("blog_start", args=[slug]), slug
            ),
            "product_url": attributed_url(
                request, reverse("blog_explore", args=[slug]), slug
            ),
            "download_url": attributed_url(
                request, reverse("blog_download", args=[slug]), slug
            ),
            "seo_title": f"{article['title']} | NuviaMy",
            "related_articles": {
                key: value for key, value in ARTICLES.items() if key != slug
            },
        },
    )


@require_safe
def blog_download(request, slug):
    get_article(slug)
    from .website_metrics import record_blog_metric

    filename = f"marketing/resources/{slug}.pdf"
    local = finders.find(filename)
    resource = open(local, "rb") if local else staticfiles_storage.open(filename, "rb")
    if request.method == "GET":
        record_blog_metric(request, slug, "download")
    response = FileResponse(
        resource,
        as_attachment=True,
        filename=f"nuviamy-{slug}.pdf",
        content_type="application/pdf",
    )
    response["X-Robots-Tag"] = "noindex"
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    return response


@require_safe
def blog_start(request, slug):
    get_article(slug)
    from .website_metrics import record_blog_metric

    if request.method == "GET":
        record_blog_metric(request, slug, "trial_click")
    response = HttpResponseRedirect(attributed_url(request, reverse("signup"), slug))
    response["Cache-Control"] = "private, no-store"
    response["X-Robots-Tag"] = "noindex"
    return response


@require_safe
def blog_explore(request, slug):
    article = get_article(slug)
    from .website_metrics import record_blog_metric

    if request.method == "GET":
        record_blog_metric(request, slug, "product_click")
    response = HttpResponseRedirect(
        attributed_url(request, reverse(article["product_url"]), slug)
    )
    response["Cache-Control"] = "private, no-store"
    response["X-Robots-Tag"] = "noindex"
    return response
