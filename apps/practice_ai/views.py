import stripe
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.cache import never_cache
from . import billing
from .access import TOOLS, require_access
from .forms import ActionRequestForm
from .models import ActionPlan
from .service import apply, generate, usage_for
from .tools import destination, objects_for


@method_decorator(never_cache, name="dispatch")
class WorkspaceView(LoginRequiredMixin, View):
    def get(self, request):
        practice = require_access(request.user)
        available = []
        for key, (title, _, _) in TOOLS.items():
            try:
                require_access(request.user, key)
                available.append((key, title))
            except PermissionDenied:
                pass
        tool = request.GET.get("tool") or (available[0][0] if available else None)
        if tool and tool not in dict(available):
            raise Http404
        return self.page(request, practice, available, tool)

    def page(self, request, practice, available, tool, form=None):
        return render(
            request,
            "practice_ai/workspace.html",
            {
                "tools": available,
                "selected_tool": tool,
                "tool_title": TOOLS[tool][0] if tool else "",
                "form": form
                or (
                    ActionRequestForm(tool=tool, practice=practice, user=request.user)
                    if tool
                    else None
                ),
                "usage": usage_for(practice),
                "zone": practice.time_zone,
                "can_buy": request.user.nuvia_profile.role in {"owner", "admin"},
                "billing_ready": billing.configured(),
                "addon": getattr(practice, "ai_addon", None),
            },
        )

    def post(self, request):
        tool = request.POST.get("tool")
        practice = require_access(request.user, tool, write=True)
        if tool not in TOOLS:
            raise Http404
        form = ActionRequestForm(
            request.POST, tool=tool, practice=practice, user=request.user
        )
        if form.is_valid():
            try:
                plan = generate(request, tool, form)
                return redirect("practice_ai:review", pk=plan.pk)
            except ValidationError as error:
                form.add_error(None, error)
        available = []
        for key, (title, _, _) in TOOLS.items():
            try:
                require_access(request.user, key)
                available.append((key, title))
            except PermissionDenied:
                pass
        return self.page(request, practice, available, tool, form)


@method_decorator(never_cache, name="dispatch")
class ReviewView(LoginRequiredMixin, View):
    def get(self, request, pk):
        practice = require_access(request.user)
        plan = get_object_or_404(
            ActionPlan, pk=pk, practice=practice, user=request.user
        )
        require_access(request.user, plan.tool)
        objects, error = [], ""
        if plan.status == "ready" and plan.expires_at > timezone.now():
            try:
                objects = objects_for(plan, request.user)
            except ValidationError:
                error = "The selected details changed or conflict with existing records. Prepare a new request."
        elif plan.status != "applied":
            error = "This proposal is unavailable or expired. Prepare a new request."
        return render(
            request,
            "practice_ai/review.html",
            {
                "plan": plan,
                "objects": objects,
                "error": error,
                "tool_title": TOOLS[plan.tool][0],
                "destination": destination(plan.tool),
                "zone": practice.time_zone,
            },
        )

    def post(self, request, pk):
        require_access(request.user, write=True)
        if request.POST.get("confirm") != "yes":
            raise PermissionDenied("Review and confirm this proposal first.")
        try:
            plan = apply(request, pk)
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            messages.success(
                request,
                f"Saved {plan.result_count} record(s). No messages, calendar sync, signatures or payments were triggered.",
            )
        return redirect("practice_ai:review", pk=pk)


class AddonView(LoginRequiredMixin, View):
    def post(self, request, action):
        from apps.accounts.access import get_practice_for_user, is_client_user

        practice = get_practice_for_user(request.user)
        if (
            not practice
            or is_client_user(request.user)
            or getattr(getattr(request.user, "nuvia_profile", None), "role", None)
            not in {"owner", "admin"}
        ):
            raise PermissionDenied
        try:
            if action == "checkout":
                require_access(request.user, write=True)
                if request.POST.get("accept_price") != "yes":
                    raise ValidationError("Review the monthly price before continuing.")
                return redirect(billing.checkout(request, practice))
            if action == "cancel":
                billing.cancel(getattr(practice, "ai_addon", None))
                messages.success(
                    request, "Cancellation requested for the end of the paid period."
                )
            else:
                raise Http404
        except (ValidationError, stripe.error.StripeError):
            messages.error(
                request,
                "The assistant subscription could not be updated. Check your subscription status before trying again, or contact support.",
            )
        from .access import enabled

        return redirect(
            "practice_ai:workspace" if enabled(request.user) else "profile_settings"
        )


@method_decorator(never_cache, name="dispatch")
class ClientQuestionView(LoginRequiredMixin, View):
    def handle(self, request):
        from .queries import ClientQuestionForm, answer

        practice = require_access(request.user)
        from apps.accounts.access import has_practice_permission

        if not has_practice_permission(request.user, "clients", "view"):
            raise PermissionDenied
        form = ClientQuestionForm(
            request.POST if request.method == "POST" else None,
            practice=practice,
            user=request.user,
        )
        result = None
        if request.method == "POST" and form.is_valid():
            result = answer(
                practice,
                request.user,
                form.cleaned_data["client"],
                form.cleaned_data["question"],
            )
            from apps.audit.models import AuditLog
            from apps.audit.utils import log_audit_event

            log_audit_event(
                request,
                AuditLog.Action.VIEW,
                "clients.Client",
                form.cleaned_data["client"].pk,
                practice=practice,
                metadata={
                    "source": "practice_ai_local_query",
                    "question": form.cleaned_data["question"],
                },
            )
        return render(
            request,
            "practice_ai/client_question.html",
            {"form": form, "answer": result},
        )

    get = post = handle
