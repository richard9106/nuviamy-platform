from django.urls import path

from .invitation_views import AccountInvitationView
from .views import AppearancePreferencesView, RedeemFoundingOfferView, NotificationPreferencesView, PracticeDataExportView, PracticeSignupView, ProfileSettingsView, TeamManagementView, TeamMemberActionView


from .security_views import (MFASetupView, MFAChallengeView, RecoveryCodesView,
                             ReauthenticateView, SecuritySettingsView, SecuritySessionView)

from .email_security import EmailChallengeView

from .contract_views import ContractsView, ContractReviewView, ContractSignView, ContractDownloadView

from .standard_agreement_views import StandardAgreementOfferView, StandardAgreementDownloadView

from .assistant_views import (AssistantWorkspaceView, AssistantContactView, AssistantAppointmentView,
    AssistantCancelView, AssistantPortalInviteView, AssistantPaymentView)

urlpatterns = [
    path('assistant/', AssistantWorkspaceView.as_view(), name='assistant_workspace'),
    path('assistant/contacts/new/', AssistantContactView.as_view(), name='assistant_contact_create'),
    path('assistant/contacts/<int:pk>/', AssistantContactView.as_view(), name='assistant_contact'),
    path('assistant/appointments/new/', AssistantAppointmentView.as_view(), name='assistant_appointment_create'),
    path('assistant/appointments/<int:pk>/', AssistantAppointmentView.as_view(), name='assistant_appointment'),
    path('assistant/appointments/<int:pk>/cancel/', AssistantCancelView.as_view(), name='assistant_cancel'),
    path('assistant/contacts/<int:pk>/invite/', AssistantPortalInviteView.as_view(), name='assistant_portal_invite'),
    path('assistant/payments/new/', AssistantPaymentView.as_view(), name='assistant_payment'),
    path('appearance/', AppearancePreferencesView.as_view(), name='appearance_preferences'),
    path('offers/redeem/', RedeemFoundingOfferView.as_view(), name='redeem_founding_offer'),
    path('notifications/', NotificationPreferencesView.as_view(), name='notification_preferences'),
    path('agreements/', StandardAgreementOfferView.as_view(), name='standard_agreement_offer'),
    path('agreements/<int:pk>/download/', StandardAgreementDownloadView.as_view(), name='standard_agreement_download'),
    path('contracts/', ContractsView.as_view(), name='clinical_contracts'),
    path('contracts/<uuid:pk>/', ContractReviewView.as_view(), name='clinical_contract_review'),
    path('contracts/<uuid:pk>/sign/', ContractSignView.as_view(), name='clinical_contract_sign'),
    path('contracts/<uuid:pk>/download/', ContractDownloadView.as_view(), name='clinical_contract_download'),
    path('security/email/', EmailChallengeView.as_view(), name='email_security_challenge'),
    path('invitations/<uidb64>/<token>/', AccountInvitationView.as_view(), name='account_invitation'),
    path('security/', SecuritySettingsView.as_view(), name='security_settings'),
    path('security/setup/', MFASetupView.as_view(), name='mfa_setup'),
    path('security/challenge/', MFAChallengeView.as_view(), name='mfa_challenge'),
    path('security/codes/', RecoveryCodesView.as_view(), name='mfa_recovery_codes'),
    path('security/reauthenticate/', ReauthenticateView.as_view(), name='security_reauthenticate'),
    path('security/session/', SecuritySessionView.as_view(), name='security_session'),
    path("signup/", PracticeSignupView.as_view(), name="signup"),
    path("profile/", ProfileSettingsView.as_view(), name="profile_settings"),
    path("export/", PracticeDataExportView.as_view(), name="practice_data_export"),
    path("team/", TeamManagementView.as_view(), name="team_management"),
    path("team/<int:pk>/action/", TeamMemberActionView.as_view(), name="team_member_action"),
]
