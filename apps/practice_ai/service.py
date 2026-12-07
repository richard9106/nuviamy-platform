from django.utils.translation import gettext_lazy as ui_text
import json
from datetime import timedelta, timezone as dt_timezone
from decimal import Decimal
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from apps.audit.models import AuditLog
from apps.audit.utils import log_audit_event
from apps.practices.models import Practice
from . import provider
from .access import allowance, require_access
from .models import ActionPlan, MonthlyBudget, MonthlyUsage
from .tools import objects_for

RESERVATION = Decimal(
    "0.0010"
)  # upper bound at fixed Micro model + bounded prompt and 1,000 output tokens


def month_start():
    return timezone.now().astimezone(dt_timezone.utc).date().replace(day=1)


def usage_for(practice):
    usage = MonthlyUsage.objects.filter(practice=practice, month=month_start()).first()
    return {"used": usage.requests if usage else 0, "limit": allowance(practice)}


def generate(request, tool, form):
    practice = require_access(request.user, tool, write=True)
    with transaction.atomic():
        Practice.objects.select_for_update().get(pk=practice.pk)
        old = ActionPlan.objects.filter(pk=form.cleaned_data["request_id"]).first()
        if old:
            if old.practice_id != practice.pk or old.user_id != request.user.pk:
                raise ValidationError(ui_text("Invalid request identifier."))
            return old
        usage, _ = MonthlyUsage.objects.get_or_create(
            practice=practice, month=month_start()
        )
        if usage.requests >= allowance(practice):
            raise ValidationError(
                ui_text("Your practice has reached its monthly allowance. No overage is charged.")
            )
        budget, _ = MonthlyBudget.objects.get_or_create(month=month_start())
        budget = MonthlyBudget.objects.select_for_update().get(pk=budget.pk)
        if budget.reserved_usd + RESERVATION > Decimal(
            str(settings.PRACTICE_AI_BUDGET_USD)
        ):
            raise ValidationError(
                ui_text("The assistant has reached its service budget. Try again next month.")
            )
        budget.reserved_usd += RESERVATION
        budget.save(update_fields=["reserved_usd"])
        usage.requests += 1
        usage.save(update_fields=["requests"])
        plan = ActionPlan.objects.create(
            id=form.cleaned_data["request_id"],
            practice=practice,
            user=request.user,
            tool=tool,
            local_payload=json.dumps(form.payload()),
            expires_at=timezone.now() + timedelta(minutes=15),
        )
    # No database lock is held during the provider request. No record is created yet.
    try:
        proposal, inputs, outputs = provider.prepare(
            tool, form.cleaned_data.get("topic", "welcome")
        )
    except Exception:
        # SDK exceptions can contain request/response data. Do not log them or render them.
        ActionPlan.objects.filter(pk=plan.pk).update(status="failed")
        raise ValidationError(
            ui_text("The assistant is unavailable. No practice records were created. This attempt counts toward your allowance.")
        ) from None
    with transaction.atomic():
        plan = ActionPlan.objects.select_for_update().get(pk=plan.pk)
        plan.proposal, plan.status = proposal, "ready"
        plan.save(update_fields=["proposal", "status"])
        MonthlyUsage.objects.filter(pk=usage.pk).update(
            input_tokens=F("input_tokens") + inputs,
            output_tokens=F("output_tokens") + outputs,
        )
        log_audit_event(
            request,
            AuditLog.Action.CREATE,
            "practice_ai.ActionPlan",
            plan.pk,
            practice=practice,
            metadata={"tool": tool, "event": "proposal_prepared"},
        )
    return plan


def apply(request, plan_id):
    practice = require_access(request.user, write=True)
    with transaction.atomic():
        Practice.objects.select_for_update().get(pk=practice.pk)
        from django.shortcuts import get_object_or_404

        plan = get_object_or_404(
            ActionPlan.objects.select_for_update(),
            pk=plan_id,
            user=request.user,
            practice=practice,
        )
        require_access(request.user, plan.tool, write=True)
        if plan.status == "applied":
            return plan
        if plan.status != "ready" or plan.expires_at <= timezone.now():
            raise ValidationError(ui_text("This proposal expired. Prepare a new request."))
        objects = objects_for(plan, request.user)
        for obj in objects:
            obj.full_clean()
            obj.save()
            log_audit_event(
                request,
                AuditLog.Action.CREATE,
                obj._meta.label,
                obj.pk,
                practice=practice,
                metadata={"source": "practice_ai", "tool": plan.tool},
            )
        plan.status, plan.applied_at, plan.result_count = (
            "applied",
            timezone.now(),
            len(objects),
        )
        plan.local_payload = (
            ""  # local selection is no longer needed; audit stays intact
        )
        plan.save(
            update_fields=["status", "applied_at", "result_count", "local_payload"]
        )
        return plan
