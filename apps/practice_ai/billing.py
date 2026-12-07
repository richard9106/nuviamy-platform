"""Optional $9/month per-practice add-on, isolated from per-user subscriptions."""
from django.utils.translation import gettext_lazy as ui_text

from datetime import datetime, timezone as dt_timezone
import stripe
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from .models import AssistantAddon

PRODUCT = "nuviamy_practice_ai"


def configured():
    return bool(
        settings.PRACTICE_AI_BILLING_ENABLED
        and settings.STRIPE_AI_MONTHLY_PRICE_ID
        and settings.STRIPE_SECRET_KEY
    )


def validate_price(price):
    recurring = price.get("recurring") or {}
    if not (
        price.get("id") == settings.STRIPE_AI_MONTHLY_PRICE_ID
        and price.get("active")
        and price.get("currency") == "usd"
        and price.get("unit_amount") == 900
        and recurring.get("interval") == "month"
        and recurring.get("interval_count", 1) == 1
        and recurring.get("usage_type", "licensed") == "licensed"
    ):
        raise ValidationError(ui_text("The assistant price is not configured correctly."))


def checkout(request, practice):
    if not configured():
        raise ValidationError(ui_text("The optional add-on is not available for purchase yet."))
    base = getattr(practice, "subscription", None)
    if (
        not base
        or base.status != "active"
        or not base.stripe_subscription_id
        or not base.stripe_customer_id
    ):
        raise ValidationError(
            ui_text("Activate your main NuviaMy subscription before adding the assistant package.")
        )
    stripe.api_key = settings.STRIPE_SECRET_KEY
    validate_price(stripe.Price.retrieve(settings.STRIPE_AI_MONTHLY_PRICE_ID))
    from apps.practices.models import Practice

    with transaction.atomic():
        Practice.objects.select_for_update().get(pk=practice.pk)
        addon, _ = AssistantAddon.objects.get_or_create(practice=practice)
        if addon.status in {"active", "trialing", "past_due", "unpaid"}:
            raise ValidationError(
                ui_text("Manage your existing add-on before starting another subscription.")
            )
        if addon.stripe_checkout_id and addon.status == "pending":
            pending = stripe.checkout.Session.retrieve(addon.stripe_checkout_id)
            if pending.get("status") == "open":
                return pending.url
            if pending.get("status") == "complete":
                raise ValidationError(
                    ui_text("Payment is being confirmed. Do not start another purchase.")
                )
        # A canceled package may be purchased again. Only the new exact Checkout ID can bind it.
        addon.stripe_subscription_id = ""
        session = stripe.checkout.Session.create(
            mode="subscription",
            customer=base.stripe_customer_id,
            line_items=[{"price": settings.STRIPE_AI_MONTHLY_PRICE_ID, "quantity": 1}],
            billing_address_collection="required",
            automatic_tax={"enabled": True},
            client_reference_id=str(practice.pk),
            metadata={"product": PRODUCT, "practice_id": str(practice.pk)},
            subscription_data={
                "metadata": {"product": PRODUCT, "practice_id": str(practice.pk)}
            },
            success_url=request.build_absolute_uri(
                "/practice-assistant/?checkout=complete"
            ),
            cancel_url=request.build_absolute_uri("/practice-assistant/"),
            idempotency_key=f"ai-addon-{practice.pk}-{addon.updated_at.isoformat()}",
        )
        addon.stripe_checkout_id, addon.status = session.id, "pending"
        addon.save(
            update_fields=[
                "stripe_checkout_id",
                "stripe_subscription_id",
                "status",
                "updated_at",
            ]
        )
        from apps.audit.models import AuditLog
        from apps.audit.utils import log_audit_event
        from apps.accounts.legal import BILLING_TERMS_VERSION

        log_audit_event(
            request,
            AuditLog.Action.CREATE,
            "practice_ai.AssistantAddon",
            addon.pk,
            practice=practice,
            metadata={
                "event": "addon_checkout_requested",
                "billing_terms_version": BILLING_TERMS_VERSION,
                "offer": "9 USD per practice/month plus taxes; 1000 total proposal requests/calendar month UTC; failed attempts count; no rollover or automatic overage; separate monthly subscription; cancel renewal at paid period end.",
            },
        )
        return session.url


def sync_subscription(subscription, addon):
    """Grant only a known, exact-price, quantity-one subscription for the base customer."""
    base = getattr(addon.practice, "subscription", None)
    if (subscription.get("metadata") or {}).get("product") != PRODUCT or not base:
        return False
    if str((subscription.get("metadata") or {}).get("practice_id")) != str(
        addon.practice_id
    ):
        return False
    if subscription.get("customer") != base.stripe_customer_id:
        return False
    items = subscription.get("items", {}).get("data", [])
    if len(items) != 1 or items[0].get("quantity") != 1:
        return False
    validate_price(items[0].get("price") or {})
    if (
        addon.stripe_subscription_id
        and addon.stripe_subscription_id != subscription.get("id")
    ):
        return False
    end = subscription.get("current_period_end") or items[0].get("current_period_end")
    addon.stripe_subscription_id = subscription["id"]
    addon.status = subscription.get("status", "inactive")
    addon.access_until = (
        datetime.fromtimestamp(end, tz=dt_timezone.utc) if end else None
    )
    addon.cancel_at_period_end = bool(
        subscription.get("cancel_at_period_end") or subscription.get("cancel_at")
    )
    addon.save(
        update_fields=[
            "stripe_subscription_id",
            "status",
            "access_until",
            "cancel_at_period_end",
            "updated_at",
        ]
    )
    return True


def handle_event(event):
    """Called only AFTER the existing Stripe signature verification. Returns handled."""
    obj = event.get("data", {}).get("object", {})
    kind = event.get("type", "")
    tagged = (obj.get("metadata") or {}).get("product") == PRODUCT
    subscription_id = (
        obj.get("id")
        if kind.startswith("customer.subscription.")
        else (
            obj.get("subscription")
            or (obj.get("parent") or {})
            .get("subscription_details", {})
            .get("subscription")
        )
    )
    addon = (
        AssistantAddon.objects.filter(stripe_subscription_id=subscription_id)
        .exclude(stripe_subscription_id="")
        .first()
        if subscription_id
        else None
    )
    if not tagged and not addon:
        return False
    # Never let AI add-on events fall through to the base subscription synchronizer.
    if not settings.STRIPE_SECRET_KEY or bool(
        event.get("livemode")
    ) != settings.STRIPE_SECRET_KEY.startswith(("sk_live_", "rk_live_")):
        return True
    stripe.api_key = settings.STRIPE_SECRET_KEY
    if kind.startswith("checkout.session."):
        addon = AssistantAddon.objects.filter(stripe_checkout_id=obj.get("id")).first()
        if not addon or not subscription_id:
            return True
    if not addon:
        # A subscription event may arrive before checkout completion; Stripe will retry
        # checkout delivery and bind it using the exact session ID created locally.
        return True
    if kind in {
        "checkout.session.completed",
        "checkout.session.async_payment_succeeded",
        "customer.subscription.updated",
        "customer.subscription.deleted",
        "invoice.paid",
        "invoice.payment_succeeded",
        "invoice.payment_failed",
    }:
        current = stripe.Subscription.retrieve(subscription_id)
        with transaction.atomic():
            addon = AssistantAddon.objects.select_for_update().get(pk=addon.pk)
            sync_subscription(current, addon)
    return True


def cancel(addon):
    if not addon or not addon.stripe_subscription_id:
        raise ValidationError(ui_text("No assistant subscription to cancel."))
    stripe.api_key = settings.STRIPE_SECRET_KEY
    subscription = stripe.Subscription.modify(
        addon.stripe_subscription_id,
        cancel_at_period_end=True,
        idempotency_key=f"ai-addon-cancel-{addon.pk}-{addon.stripe_subscription_id}",
    )
    sync_subscription(subscription, addon)


def follow_base_cancellation(subscription):
    """The add-on cannot continue billing beyond the main subscription's end."""
    from apps.billing.models import PracticeSubscription

    base = PracticeSubscription.objects.filter(
        stripe_subscription_id=subscription.get("id")
    ).first()
    if not base:
        return
    addon = (
        AssistantAddon.objects.filter(practice=base.practice)
        .exclude(stripe_subscription_id="")
        .first()
    )
    if not addon or addon.status not in {"active", "trialing", "past_due", "unpaid"}:
        return
    stripe.api_key = settings.STRIPE_SECRET_KEY
    if subscription.get("status") == "canceled":
        current = stripe.Subscription.cancel(
            addon.stripe_subscription_id,
            idempotency_key=f"ai-base-ended-{addon.pk}-{subscription['id']}",
        )
        sync_subscription(current, addon)
    elif subscription.get("cancel_at_period_end") or subscription.get("cancel_at"):
        items = subscription.get("items", {}).get("data", [])
        end = (
            subscription.get("cancel_at")
            or subscription.get("current_period_end")
            or (items[0].get("current_period_end") if items else None)
        )
        if end and end > timezone.now().timestamp():
            current = stripe.Subscription.modify(
                addon.stripe_subscription_id,
                cancel_at=end,
                idempotency_key=f"ai-base-end-{addon.pk}-{end}",
            )
            sync_subscription(current, addon)
