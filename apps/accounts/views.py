from django.utils.translation import gettext_lazy as ui_text
from .review_access import requires_email_verification
from datetime import datetime, timezone as dt_timezone

import stripe
from django.conf import settings
from django.db import transaction as db_transaction
from django.contrib import messages
from django.contrib.auth import login, update_session_auth_hash
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.views import LoginView, LogoutView, PasswordResetView
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponseBadRequest
from django.db import transaction
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.views.generic import FormView, TemplateView
from django.views import View

from .access import get_practice_for_user, is_client_user, must_change_password, permission_redirect
from .access import DEFAULT_THERAPIST_PERMISSIONS, PERMISSION_ACTIONS, PERMISSION_RESOURCES
from apps.audit.models import AuditLog
from apps.audit.utils import log_audit_event
from apps.billing.models import PracticeSubscription
from apps.appointments.reminders import get_gmail_integration
from apps.rate_limit import PostRateLimitMixin
from .forms import EmailAuthenticationForm, ForcePasswordChangeForm, PracticeSignupForm, ProfileDetailsForm, TeamMemberCreateForm, NotificationPreferencesForm, FoundingOfferForm
from .invitations import send_account_access_email
from .models import UserProfile
from .security import requires_mfa, security_state
from .export import build_practice_export, ExportFileUnavailable


def sync_subscription_user_quantity(practice):
    subscription = getattr(practice, 'subscription', None) if practice else None
    if not settings.STRIPE_SECRET_KEY or not subscription or not subscription.stripe_subscription_id:
        return True
    stripe.api_key = settings.STRIPE_SECRET_KEY
    quantity = subscription.billable_user_count()
    try:
        stripe_subscription = stripe.Subscription.retrieve(subscription.stripe_subscription_id)
        items = stripe_subscription.get('items', {}).get('data', [])
        if not items:
            return False
        stripe.Subscription.modify(
            subscription.stripe_subscription_id,
            items=[{'id': items[0]['id'], 'quantity': quantity}],
            proration_behavior='create_prorations',
            metadata={'practice_id': str(practice.pk), 'quantity': str(quantity)},
        )
    except stripe.error.StripeError:
        return False
    return True


class RoleAwareLoginView(PostRateLimitMixin, LoginView):
    template_name = "dashboard/login.html"
    authentication_form = EmailAuthenticationForm
    rate_limit_scope = "login"
    rate_limit_count = 10
    rate_limit_seconds = 900

    def get_success_url(self):
        if requires_email_verification(self.request.user):
            self.request.session['security_next'] = (
                str(reverse_lazy('portal:dashboard')) if is_client_user(self.request.user)
                else super().get_success_url())
            return reverse_lazy('email_security_challenge')
        if must_change_password(self.request.user):
            return reverse_lazy("force_password_change")
        if is_client_user(self.request.user):
            return reverse_lazy("portal:dashboard")
        destination = super().get_success_url()
        if requires_mfa(self.request.user):
            self.request.session['security_next'] = destination
            return reverse_lazy('mfa_challenge' if security_state(self.request.user).confirmed else 'mfa_setup')
        return destination


class ConfirmLogoutView(LogoutView):
    """GET displays a fresh CSRF-protected confirmation; only POST signs out."""
    http_method_names = ['get', 'post', 'options']

    def get(self, request, *args, **kwargs):
        return render(request, 'accounts/logout_confirm.html')


class RateLimitedPasswordResetView(PostRateLimitMixin, PasswordResetView):
    rate_limit_scope = "password-reset"
    rate_limit_count = 5
    rate_limit_seconds = 3600


class ForcePasswordChangeView(FormView):
    form_class = ForcePasswordChangeForm
    template_name = "accounts/force_password_change.html"

    def get_success_url(self):
        return reverse_lazy("portal:dashboard") if is_client_user(self.request.user) else reverse_lazy("dashboard")

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            from django.shortcuts import redirect

            return redirect("login")
        if not must_change_password(request.user):
            from django.shortcuts import redirect

            return redirect("portal:dashboard" if is_client_user(request.user) else "dashboard")
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def form_valid(self, form):
        form.save()
        profile = self.request.user.nuvia_profile
        profile.must_change_password = False
        profile.save(update_fields=["must_change_password", "updated_at"])
        update_session_auth_hash(self.request, self.request.user)
        log_audit_event(
            self.request,
            AuditLog.Action.UPDATE,
            "auth.User",
            self.request.user.pk,
            metadata={"password_changed_by_user": True},
        )
        return super().form_valid(form)


class ProfileSettingsView(LoginRequiredMixin, FormView):
    template_name = "accounts/profile_settings.html"
    form_class = ProfileDetailsForm
    success_url = reverse_lazy("profile_settings")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['user'] = self.request.user
        return kwargs

    def form_valid(self, form):
        form.save()
        messages.success(self.request, ui_text('Profile details updated. Gmail and Stripe connections were not changed.'))
        return super().form_valid(form)

    def get_subscription_invoices(self, subscription):
        if not subscription or not subscription.stripe_customer_id or not settings.STRIPE_SECRET_KEY:
            return [], False
        stripe.api_key = settings.STRIPE_SECRET_KEY
        try:
            invoices = stripe.Invoice.list(customer=subscription.stripe_customer_id, limit=10)
        except stripe.error.StripeError:
            return [], True
        return [
            {
                "number": invoice.get("number") or invoice.get("id", "Invoice"),
                "status": invoice.get("status", "unknown").title(),
                "amount": f"{invoice.get('currency', 'usd').upper()} {(invoice.get('amount_paid') or invoice.get('amount_due') or 0) / 100:,.2f}",
                "created_at": datetime.fromtimestamp(invoice.get("created", 0), tz=dt_timezone.utc) if invoice.get("created") else None,
                "hosted_invoice_url": invoice.get("hosted_invoice_url", ""),
                "invoice_pdf": invoice.get("invoice_pdf", ""),
            }
            for invoice in invoices.get("data", [])
        ], False

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and is_client_user(request.user):
            from django.shortcuts import redirect

            return redirect("portal:dashboard")
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        practice = get_practice_for_user(self.request.user)
        subscription = getattr(practice, "subscription", None) if practice else None
        google_integration = practice.external_integrations.filter(provider='google').first() if practice else None
        can_manage_account = bool(
            getattr(getattr(self.request.user, 'nuvia_profile', None), 'role', None) in {'owner', 'admin'}
        )
        subscription_invoices, subscription_invoice_error = self.get_subscription_invoices(subscription) if can_manage_account else ([], False)
        context.update({
            "practice": practice,
            "profile_form": context['form'],
            "founding_offer_form": FoundingOfferForm(),
            "notification_preferences_form": NotificationPreferencesForm(instance=getattr(self.request.user, "nuvia_profile", None)),
            "google_integration": google_integration,
            "can_manage_client_payments": can_manage_account,
            "subscription": subscription,
            "subscription_invoices": subscription_invoices,
            "subscription_invoice_error": subscription_invoice_error,
            "subscription_plan_options": [
                {
                    "plan": plan,
                    "period": period,
                    "label": PracticeSubscription.Plan(plan).label,
                    "period_label": PracticeSubscription.BillingPeriod(period).label,
                    "limit": None,
                    "is_current": bool(subscription and subscription.plan == plan and subscription.billing_period == period),
                }
                for plan in PracticeSubscription.Plan.values
                for period in PracticeSubscription.BillingPeriod.values
            ],
            "profile_role_label": self.request.user.nuvia_profile.get_role_display() if hasattr(self.request.user, "nuvia_profile") else "Not assigned",
        })
        return context


class PracticeDataExportView(LoginRequiredMixin, View):
    http_method_names = ['post']

    def post(self, request, *args, **kwargs):
        profile = getattr(request.user, 'nuvia_profile', None)
        if not profile or profile.role not in {UserProfile.Role.OWNER, UserProfile.Role.ADMIN}:
            raise PermissionDenied('Only practice owners and admins can export practice data.')
        scope = request.POST.get('scope', 'all')
        export_format = request.POST.get('format', 'zip')
        if scope not in {'all', 'clinical', 'billing'}:
            return HttpResponseBadRequest('Unknown export scope.')
        if export_format not in {'zip', 'xlsx', 'pdf', 'svg'}:
            return HttpResponseBadRequest('Unknown export format.')
        practice = get_practice_for_user(request.user)
        try:
            response = build_practice_export(practice, scope, export_format)
        except ExportFileUnavailable:
            log_audit_event(request, AuditLog.Action.DENIED, 'practices.Practice', practice.pk,
                practice=practice, metadata={'event': 'export_file_unavailable', 'export_scope': scope, 'format': export_format})
            messages.error(request, ui_text('A file could not be read, so no ZIP was delivered. Your records are unchanged. Please contact support for an export review, without sending clinical records.'))
            return redirect('profile_settings')
        log_audit_event(
            request,
            AuditLog.Action.EXPORT,
            'practices.Practice',
            practice.pk,
            practice=practice,
            metadata={'export_scope': scope, 'format': export_format},
        )
        return response


class TeamManagementView(LoginRequiredMixin, FormView):
    form_class = TeamMemberCreateForm
    template_name = "accounts/team.html"
    success_url = reverse_lazy("team_management")

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return super().dispatch(request, *args, **kwargs)
        if request.user.is_authenticated and is_client_user(request.user):
            from django.shortcuts import redirect

            return redirect("portal:dashboard")
        practice = get_practice_for_user(request.user)
        profile = getattr(request.user, "nuvia_profile", None)
        if not practice or not profile or profile.role not in {UserProfile.Role.OWNER, UserProfile.Role.ADMIN}:
            return permission_redirect(request, "Team management is reserved for practice owners and admins.")
        return super().dispatch(request, *args, **kwargs)

    def get_practice(self):
        return get_practice_for_user(self.request.user)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["practice"] = self.get_practice()
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        practice = self.get_practice()
        subscription = getattr(practice, "subscription", None) if practice else None
        context.update({
            "practice": practice,
            "subscription": subscription,
            "team_members": practice.user_profiles.exclude(role=UserProfile.Role.CLIENT).select_related("user", "user__therapist_profile") if practice else [],
            "can_add_team_member": True,
            "billable_user_count": subscription.billable_user_count() if subscription else 0,
            "gmail_connected": bool(practice and get_gmail_integration(practice)),
            "profile_role_label": self.request.user.nuvia_profile.get_role_display() if hasattr(self.request.user, "nuvia_profile") else "Not assigned",
        })
        for member in context['team_members']:
            from .assistant_access import DEFAULT_ASSISTANT_PERMISSIONS, ASSISTANT_CEILING
            assistant = member.role == UserProfile.Role.ASSISTANT
            permissions = member.permissions or (DEFAULT_ASSISTANT_PERMISSIONS if assistant else DEFAULT_THERAPIST_PERMISSIONS)
            member.permission_rows = [
                {
                    'key': resource_key,
                    'label': resource_label,
                    'actions': [
                        {'key': action_key, 'label': action_label, 'enabled': permissions.get(resource_key, {}).get(action_key, False), 'disabled': assistant and not ASSISTANT_CEILING.get(resource_key, {}).get(action_key, False)}
                        for action_key, action_label in PERMISSION_ACTIONS
                    ],
                }
                for resource_key, resource_label in PERMISSION_RESOURCES
            ]
        return context

    def form_valid(self, form):
        try:
            user = form.save()
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        member_name = user.get_full_name() or user.email
        try:
            sent = send_account_access_email(self.request, user)
        except Exception:
            sent = False
        if sent:
            messages.success(self.request, f"Invitation sent to {user.email}. They can set their password using the link.")
        else:
            messages.warning(self.request, ui_text("Team member was added, but the invitation email could not be sent. Use Resend invitation to try again."))
        log_audit_event(
            self.request,
            AuditLog.Action.CREATE,
            "accounts.UserProfile",
            user.nuvia_profile.pk,
            practice=user.nuvia_profile.practice,
            metadata={"user_id": user.pk, "role": user.nuvia_profile.role},
        )
        if not sync_subscription_user_quantity(user.nuvia_profile.practice):
            messages.warning(self.request, ui_text('Team member was created, but Stripe subscription quantity could not be updated. Please review billing in Stripe.'))
        return super().form_valid(form)


class TeamMemberActionView(LoginRequiredMixin, View):
    http_method_names = ["post"]

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return super().dispatch(request, *args, **kwargs)
        profile = getattr(request.user, "nuvia_profile", None)
        if is_client_user(request.user) or not profile or profile.role not in {UserProfile.Role.OWNER, UserProfile.Role.ADMIN}:
            return permission_redirect(request, "Team management is reserved for practice owners and admins.")
        return super().dispatch(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        practice = get_practice_for_user(request.user)
        target = get_object_or_404(UserProfile.objects.select_related("user"), pk=kwargs["pk"], practice=practice)
        if target.user.is_staff or target.user.is_superuser:
            request._audit_denied_reason = 'platform_account_protected'
            raise PermissionDenied('Platform accounts are managed through secured platform administration.')
        action = request.POST.get("action")
        if action == "delete":
            if target.role == UserProfile.Role.OWNER:
                messages.error(request, ui_text("Practice owners cannot be deleted from Team Management."))
                return redirect("team_management")
            if target.user_id == request.user.pk:
                messages.error(request, ui_text("You cannot delete your own account."))
                return redirect("team_management")
            if target.user.is_active:
                messages.error(request, ui_text("Deactivate the team member before deleting the account permanently."))
                return redirect("team_management")
            member_name = target.user.get_full_name() or target.user.email
            target_user_id = target.user_id
            try:
                with db_transaction.atomic():
                    target.user.delete()
                    log_audit_event(request, AuditLog.Action.DELETE, 'auth.User', target_user_id,
                        practice=practice, metadata={'event': 'team_member_deleted'})
            except ProtectedError:
                messages.error(request, ui_text("This member has related records and cannot be deleted. Keep the account deactivated instead."))
                return redirect("team_management")
            messages.success(request, f"{member_name} was permanently deleted.")
            return redirect("team_management")
        if action == 'update_permissions':
            if target.role not in {UserProfile.Role.THERAPIST, UserProfile.Role.ASSISTANT}:
                messages.error(request, ui_text('Only therapist and assistant permissions can be customized.'))
                return redirect('team_management')
            target.permissions = {
                resource_key: {
                    action_key: request.POST.get(f'perm_{resource_key}_{action_key}') == 'on'
                    for action_key, _action_label in PERMISSION_ACTIONS
                }
                for resource_key, _resource_label in PERMISSION_RESOURCES
            }
            if target.role == UserProfile.Role.ASSISTANT:
                from .assistant_access import ASSISTANT_CEILING
                target.permissions = {resource: {action: allowed and target.permissions[resource][action]
                    for action, allowed in actions.items()} for resource, actions in ASSISTANT_CEILING.items()}
            with db_transaction.atomic():
                target.save(update_fields=['permissions', 'updated_at'])
                log_audit_event(request, AuditLog.Action.UPDATE, 'accounts.UserProfile', target.pk,
                    practice=practice, metadata={'event': 'team_permissions_updated', 'permissions': target.permissions})
            messages.success(request, f'Permissions updated for {target.user.get_full_name() or target.user.email}.')
            return redirect('team_management')
        if target.role == UserProfile.Role.OWNER and action == "deactivate":
            owner_count = practice.user_profiles.filter(role=UserProfile.Role.OWNER, user__is_active=True).count()
            if owner_count <= 1:
                messages.error(request, ui_text("The practice must keep at least one active owner."))
                return redirect("team_management")
        if target.pk == request.user.nuvia_profile.pk and action == "deactivate":
            messages.error(request, ui_text("You cannot deactivate your own account."))
            return redirect("team_management")
        if action == "deactivate":
            with db_transaction.atomic():
                target.user.is_active = False
                target.user.save(update_fields=["is_active"])
                log_audit_event(request, AuditLog.Action.UPDATE, 'auth.User', target.user_id,
                    practice=practice, metadata={'event': 'team_member_deactivated'})
            messages.success(request, f"{target.user.get_full_name() or target.user.email} was deactivated.")
            if not sync_subscription_user_quantity(practice):
                messages.warning(request, ui_text('Stripe subscription quantity could not be updated. Please review billing in Stripe.'))
        elif action == "reactivate":
            from apps.practices.early_access import assert_free_seat_available
            from apps.practices.models import Practice
            from django.db import transaction
            with transaction.atomic():
                locked_practice = Practice.objects.select_for_update().get(pk=practice.pk)
                try:
                    assert_free_seat_available(locked_practice, exclude_user_id=target.user_id, role=target.role)
                except ValidationError as error:
                    messages.error(request, error.messages[0])
                    return redirect("team_management")
                target.user.is_active = True
                target.user.save(update_fields=["is_active"])
                log_audit_event(request, AuditLog.Action.UPDATE, 'auth.User', target.user_id,
                    practice=practice, metadata={'event': 'team_member_reactivated'})
            messages.success(request, f"{target.user.get_full_name() or target.user.email} was reactivated.")
            if not sync_subscription_user_quantity(practice):
                messages.warning(request, ui_text('Stripe subscription quantity could not be updated. Please review billing in Stripe.'))
        elif action == "resend_invitation":
            if target.user.has_usable_password():
                messages.error(request, ui_text('This account is already set up. They can use password recovery from the sign-in page.'))
                return redirect('team_management')
            log_audit_event(request, AuditLog.Action.UPDATE, 'auth.User', target.user_id,
                practice=practice, metadata={'event': 'team_invitation_requested'})
            try:
                sent = send_account_access_email(request, target.user)
            except Exception:
                sent = False
            if sent:
                messages.success(request, ui_text('A new invitation was sent. Previous invitation links no longer work.'))
            else:
                messages.warning(request, ui_text('The invitation email could not be sent. Check the email address and try again.'))
        else:
            messages.error(request, ui_text("Unknown team action."))
        return redirect("team_management")


class PracticeSignupView(FormView):
    form_class = PracticeSignupForm
    template_name = "accounts/signup.html"
    default_plan = PracticeSubscription.Plan.SOLO
    default_period = PracticeSubscription.BillingPeriod.MONTHLY

    def get_plan_period(self):
        plan = self.request.POST.get("plan") or self.request.GET.get("plan") or self.default_plan
        period = self.request.POST.get("period") or self.request.GET.get("period") or self.default_period
        if plan not in PracticeSubscription.Plan.values:
            plan = self.default_plan
        if period not in PracticeSubscription.BillingPeriod.values:
            period = self.default_period
        return plan, period

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            from django.shortcuts import redirect

            if is_client_user(request.user):
                return redirect("portal:dashboard")
            return redirect("dashboard")
        return super().dispatch(request, *args, **kwargs)

    def get_initial(self):
        initial = super().get_initial()
        initial['invitation'] = self.request.GET.get('invitation', '')
        initial['offer_code'] = self.request.GET.get('offer', '')[:100]
        return initial

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        plan, period = self.get_plan_period()
        context["selected_plan"] = plan
        context["selected_period"] = period
        context["selected_plan_label"] = PracticeSubscription.Plan(plan).label
        context["selected_period_label"] = PracticeSubscription.BillingPeriod(period).label
        return context

    def get_success_url(self):
        return reverse("dashboard")

    def form_valid(self, form):
        try:
            user = form.save()
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        from apps.dashboard.website_metrics import record_metric
        record_metric(self.request, "signup")
        from apps.dashboard.website_metrics import record_blog_metric, blog_attribution
        record_blog_metric(self.request, blog_attribution(self.request), "signup")
        from .notifications import notify_new_signup
        transaction.on_commit(lambda: notify_new_signup(user))
        login(self.request, user)
        return super().form_valid(form)


class NotificationPreferencesView(LoginRequiredMixin, View):
    http_method_names = ['post']

    def post(self, request):
        profile = getattr(request.user, 'nuvia_profile', None)
        if not profile or is_client_user(request.user):
            raise PermissionDenied('Staff workspace required.')
        form = NotificationPreferencesForm(request.POST, instance=profile)
        if form.is_valid():
            profile = form.save(commit=False)
            profile.save(update_fields=['session_email_notifications', 'request_email_notifications', 'updated_at'])
            log_audit_event(request, AuditLog.Action.UPDATE, 'accounts.UserProfile', profile.pk,
                practice=profile.practice, metadata={'notification_preferences_updated': True})
            messages.success(request, ui_text('Email notification preferences saved.'))
        else:
            messages.error(request, ui_text('Unable to save email notification preferences.'))
        return redirect('profile_settings')


class RedeemFoundingOfferView(LoginRequiredMixin, PostRateLimitMixin, View):
    http_method_names = ['post']
    rate_limit_scope = 'founding_offer'
    rate_limit_count = 5
    rate_limit_seconds = 900

    def post(self,request):
        profile = getattr(request.user,'nuvia_profile',None)
        if not profile or profile.role != UserProfile.Role.OWNER or is_client_user(request.user):
            raise PermissionDenied('Only the practice owner can redeem an offer.')
        form = FoundingOfferForm(request.POST)
        if form.is_valid():
            from apps.practices.founding_offer import redeem_existing_offer
            try:
                practice = redeem_existing_offer(request.user,form.cleaned_data['offer_code'])
            except ValidationError as error:
                messages.error(request,' '.join(error.messages))
            else:
                log_audit_event(request,AuditLog.Action.UPDATE,'practices.Practice',practice.pk,
                    practice=practice,metadata={'founding_offer_redeemed':True,'months':6})
                messages.success(request,ui_text('Your six months of free access are active for one internal user. No automatic charges.'))
        else:
            messages.error(request,ui_text('Enter a valid personal offer code.'))
        return redirect('profile_settings')


class AppearancePreferencesView(LoginRequiredMixin, View):
    http_method_names = ['post']

    def post(self, request):
        profile = getattr(request.user, 'nuvia_profile', None)
        if not profile or is_client_user(request.user):
            raise PermissionDenied('Staff workspace required.')
        theme = request.POST.get('workspace_theme')
        if theme not in UserProfile.Theme.values:
            return HttpResponseBadRequest('Choose one of the available workspace themes.')
        profile.workspace_theme = theme
        profile.save(update_fields=['workspace_theme', 'updated_at'])
        messages.success(request, ui_text('Your workspace appearance has been saved.'))
        return redirect(reverse('profile_settings') + '#appearance')
