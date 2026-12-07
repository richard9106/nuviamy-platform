from apps.accounts.invitation_views import AccountPasswordConfirmView
from django.contrib import admin
from django.contrib.auth.views import PasswordResetCompleteView, PasswordResetDoneView
from django.urls import path, include
from django.views.generic import RedirectView, TemplateView
from django.views.i18n import JavaScriptCatalog
from apps.accounts.localization import set_interface_language
from django.conf import settings
from django.conf.urls.static import static

from apps.dashboard.views import (
    ClinicalNotesSoftwarePageView,
    ClientPortalSoftwarePageView,
    DashboardView,
    StaffMonitoringView,
    TaskCreateView,
    TaskDetailView,
    TaskListView,
    TaskStatusUpdateView,
    FeaturesPageView,
    HomePageView,
    HelpCenterView,
    HealthCheckView,
    SupportContactView,
    MentalHealthBillingSoftwarePageView,
    PricingPageView,
    TherapyPracticeManagementPageView,
    TherapySchedulingPageView,
)
from apps.billing.urls import settings_patterns
from apps.dashboard.support_views import (
    SupportTicketListView, SupportTicketDetailView, SupportInboxView, SupportInboxDetailView,
)
from apps.dashboard.getting_started import GettingStartedView, FirstSessionActionView, FirstSessionSetupView, FirstSessionDemoView
from apps.dashboard.inbox import PendingInboxView, PendingInboxDetailView
from apps.dashboard.founding_views import FoundingTherapistApplicationView
from apps.dashboard.platform_views import (
    PlatformOverviewView, PlatformPracticesView, PlatformPracticeDetailView,
    PlatformUsersView, PlatformUserActionView, PlatformOffersView,
    PlatformSubscriptionsView, PlatformNotificationsView, PlatformContractsView, PlatformActivityView,
)
from apps.dashboard.blog import ARTICLES, blog_article, blog_index, blog_download, blog_start, blog_explore
from apps.accounts.views import ConfirmLogoutView, ForcePasswordChangeView, RateLimitedPasswordResetView, RoleAwareLoginView
from apps.portal.settings_urls import urlpatterns as portal_settings_patterns
from apps.portal.intake_urls import urlpatterns as intake_patterns
from apps.portal.practice_urls import urlpatterns as portal_request_patterns
from apps.portal.views import PublicBookingRequestCreateView
from apps.practices.settings_urls import urlpatterns as practice_settings_patterns

urlpatterns = [
    path('language/', set_interface_language, name='set_language'),
    path('language/catalog.js', JavaScriptCatalog.as_view(), name='javascript_catalog'),
    path('admin/', admin.site.urls),
    path('accounts/', include('apps.accounts.urls')),
    path('appointments/', include('apps.appointments.urls')),
    path('practice-assistant/', include('apps.practice_ai.urls')),
    path('telehealth/', include('apps.telehealth.urls')),
    path('clients/', include('apps.clients.urls')),
    path('clinical-notes/', include('apps.clinical.urls')),
    path('billing/', include('apps.billing.urls')),
    path('settings/', include((settings_patterns, 'settings'), namespace='settings')),
    path('settings/', include((portal_settings_patterns, 'portal_settings'), namespace='portal_settings')),
    path('settings/', include((practice_settings_patterns, 'practice_settings'), namespace='practice_settings')),
    path('documents/', include('apps.documents.urls')),
    path('intake/', include((intake_patterns, 'intake'), namespace='intake')),
    path('requests/', include((portal_request_patterns, 'portal_requests'), namespace='portal_requests')),
    path('portal/', include('apps.portal.urls')),
    path('book/<slug:slug>/', PublicBookingRequestCreateView.as_view(), name='public_booking'),
    path('login/', RoleAwareLoginView.as_view(), name='login'),
    path('password-reset/', RateLimitedPasswordResetView.as_view(template_name='registration/password_reset_form.html', email_template_name='registration/password_reset_email.html', subject_template_name='registration/password_reset_subject.txt', success_url='/password-reset/done/'), name='password_reset'),
    path('password-reset/done/', PasswordResetDoneView.as_view(template_name='registration/password_reset_done.html'), name='password_reset_done'),
    path('password-reset/<uidb64>/<token>/', AccountPasswordConfirmView.as_view(template_name='registration/password_reset_confirm.html', success_url='/password-reset/complete/'), name='password_reset_confirm'),
    path('password-reset/complete/', PasswordResetCompleteView.as_view(template_name='registration/password_reset_complete.html'), name='password_reset_complete'),
    path('change-temporary-password/', ForcePasswordChangeView.as_view(), name='force_password_change'),
    path('logout/', ConfirmLogoutView.as_view(), name='logout'),
    path('summernote/', include('django_summernote.urls')),
    path('getting-started/', GettingStartedView.as_view(), name='getting_started'),
    path('getting-started/action/', FirstSessionActionView.as_view(), name='first_session_action'),
    path('getting-started/practice/', FirstSessionSetupView.as_view(), name='first_session_setup'),
    path('getting-started/demo/', FirstSessionDemoView.as_view(), name='first_session_demo'),
    path('dashboard/', DashboardView.as_view(), name='dashboard'),
    path('staff/monitoring/', StaffMonitoringView.as_view(), name='staff_monitoring'),
    path('staff/', PlatformOverviewView.as_view(), name='staff_overview'),
    path('staff/practices/', PlatformPracticesView.as_view(), name='staff_practices'),
    path('staff/practices/<int:pk>/', PlatformPracticeDetailView.as_view(), name='staff_practice_detail'),
    path('staff/users/', PlatformUsersView.as_view(), name='staff_users'),
    path('staff/users/<int:pk>/action/', PlatformUserActionView.as_view(), name='staff_user_action'),
    path('staff/offers/', PlatformOffersView.as_view(), name='staff_offers'),
    path('staff/subscriptions/', PlatformSubscriptionsView.as_view(), name='staff_subscriptions'),
    path('staff/notifications/', PlatformNotificationsView.as_view(), name='staff_notifications'),
    path('staff/contracts/', PlatformContractsView.as_view(), name='staff_contracts'),
    path('staff/activity/', PlatformActivityView.as_view(), name='staff_activity'),
    path('staff/support/', SupportInboxView.as_view(), name='staff_support'),
    path('staff/support/<uuid:pk>/', SupportInboxDetailView.as_view(), name='staff_support_detail'),
    path('health/', HealthCheckView.as_view(), name='health'),
    path('inbox/', PendingInboxView.as_view(), name='pending_inbox'),
    path('inbox/<str:kind>/<int:pk>/', PendingInboxDetailView.as_view(), name='pending_inbox_detail'),
    path('tasks/', TaskListView.as_view(), name='tasks_list'),
    path('tasks/create/', TaskCreateView.as_view(), name='tasks_create'),
    path('tasks/<int:pk>/', TaskDetailView.as_view(), name='tasks_detail'),
    path('tasks/<int:pk>/status/', TaskStatusUpdateView.as_view(), name='tasks_status'),
    path('features/', FeaturesPageView.as_view(), name='features'),
    path('support-nuviamy/', TemplateView.as_view(
        template_name='marketing/support_nuviamy.html',
        extra_context={'fundraiser_url': 'https://www.gofundme.com/f/help-nuviamy-grow-so-therapists-can-focus-on-care'},
    ), name='support_nuviamy'),
    path('pricing/', PricingPageView.as_view(), name='pricing'),
    path('help/', HelpCenterView.as_view(), name='help_center'),
    path('help/contact/', SupportContactView.as_view(), name='support_contact'),
    path('founding-therapists/', FoundingTherapistApplicationView.as_view(), name='founding_therapists'),
    path('help/requests/', SupportTicketListView.as_view(), name='support_requests'),
    path('help/requests/<uuid:pk>/', SupportTicketDetailView.as_view(), name='support_request_detail'),
    path('cookie-policy/', TemplateView.as_view(template_name='marketing/cookie_policy.html'), name='cookie_policy'),
    path('privacy/', TemplateView.as_view(template_name='marketing/privacy_policy.html'), name='privacy_policy'),
    path('terms/', TemplateView.as_view(template_name='marketing/terms.html'), name='terms_of_service'),
    path('legal/', TemplateView.as_view(template_name='marketing/legal_notice.html'), name='legal_notice'),
    path('therapy-practice-management-software/', TherapyPracticeManagementPageView.as_view(), name='therapy_practice_management'),
    path('therapy-scheduling-software/', TherapySchedulingPageView.as_view(), name='therapy_scheduling_software'),
    path('clinical-notes-software-for-therapists/', ClinicalNotesSoftwarePageView.as_view(), name='clinical_notes_software'),
    path('client-portal-software-for-therapists/', ClientPortalSoftwarePageView.as_view(), name='client_portal_software'),
    path('mental-health-billing-software/', MentalHealthBillingSoftwarePageView.as_view(), name='mental_health_billing_software'),
    path('blog/', blog_index, name='blog'),
    path('blog/<slug:slug>/download/', blog_download, name='blog_download'),
    path('blog/<slug:slug>/start/', blog_start, name='blog_start'),
    path('blog/<slug:slug>/explore/', blog_explore, name='blog_explore'),
    path('blog/<slug:slug>/', blog_article, name='blog_article'),
    path('robots.txt', TemplateView.as_view(template_name='marketing/robots.txt', content_type='text/plain'), name='robots_txt'),
    path('sitemap.xml', TemplateView.as_view(template_name='marketing/sitemap.xml', content_type='application/xml', extra_context={'blog_slugs': ARTICLES.keys()}), name='sitemap_xml'),
    path('favicon.ico', RedirectView.as_view(url='/static/favicon.ico', permanent=True), name='favicon'),
    path('', HomePageView.as_view(), name='home'),
] 

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, 
                          document_root=settings.MEDIA_ROOT)
