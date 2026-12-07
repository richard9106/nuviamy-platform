from django.utils.translation import gettext_lazy as ui_text
from apps.accounts.localized_forms import InterfaceFormMixin
from datetime import timedelta

from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, SetPasswordForm
from django.contrib.auth.password_validation import validate_password, get_default_password_validators, MinimumLengthValidator
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.crypto import get_random_string
from django.utils import timezone

from apps.accounts.models import UserProfile
from apps.practices.models import Practice, TherapistProfile

from .standard_agreements import StandardAgreementForm, accept_standard_agreement


def configure_password_fields(form, first, confirmation, requirements_id):
    minimum = max((validator.min_length for validator in get_default_password_validators()
                   if isinstance(validator, MinimumLengthValidator)), default=8)
    form.password_minimum_length = minimum
    for name in (first, confirmation):
        form.fields[name].widget.attrs.update(autocomplete='new-password', minlength=minimum)
    form.fields[first].widget.attrs.update({'data-password-minimum': minimum, 'aria-describedby': requirements_id})


class PracticeSignupForm(InterfaceFormMixin, StandardAgreementForm):
    representative_name = None
    invitation = forms.CharField(required=False, widget=forms.HiddenInput, max_length=200)
    offer_code = forms.CharField(label="Personal offer code", required=False, max_length=100, widget=forms.TextInput(attrs={"autocomplete":"off", "spellcheck":"false"}))
    practice_name = forms.CharField(max_length=140)
    practice_type = forms.ChoiceField(choices=Practice.PracticeType.choices)
    practice_email = forms.EmailField(required=False)
    practice_phone = forms.CharField(max_length=20, required=False)
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)
    email = forms.EmailField()
    password1 = forms.CharField(label="Password", strip=False, widget=forms.PasswordInput)
    password2 = forms.CharField(label="Confirm password", strip=False, widget=forms.PasswordInput)
    license_number = forms.CharField(max_length=60)
    license_state = forms.CharField(max_length=60)
    specialty = forms.CharField(max_length=140, required=False)
    profile_photo = forms.ImageField(required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        configure_password_fields(self, 'password1', 'password2', 'signup-password-requirements')

    @property
    def invitation_months(self):
        try:
            code = self['offer_code'].value()
            legacy = self['invitation'].value()
            if code and not legacy:
                from apps.practices.founding_offer import offer_for
                offer_for(code)
                return 6
            if legacy and not code:
                from apps.practices.early_access import invitation_for
                invitation_for(legacy)
                return 12
        except ValidationError:
            pass
        return None

    def clean_email(self):
        email = self.cleaned_data["email"]
        if get_user_model().objects.filter(email__iexact=email).exists():
            raise ValidationError(ui_text("A user with this email already exists."))
        return email

    def build_username(self):
        User = get_user_model()
        base = self.cleaned_data["email"].split("@", 1)[0].strip().lower() or "user"
        base = "".join(char for char in base if char.isalnum() or char in "._+-")[:140] or "user"
        username = base
        counter = 2
        while User.objects.filter(username__iexact=username).exists():
            suffix = f"-{counter}"
            username = f"{base[:150 - len(suffix)]}{suffix}"
            counter += 1
        return username

    def clean(self):
        cleaned_data = super().clean()
        password1 = cleaned_data.get("password1")
        password2 = cleaned_data.get("password2")
        license_number = cleaned_data.get("license_number")
        license_state = cleaned_data.get("license_state")

        if password1 and password2 and password1 != password2:
            self.add_error("password2", ui_text("Passwords do not match."))

        if password1:
            try:
                candidate = get_user_model()(email=cleaned_data.get('email', ''),
                    username=cleaned_data.get('email', ''), first_name=cleaned_data.get('first_name', ''),
                    last_name=cleaned_data.get('last_name', ''))
                validate_password(password1, user=candidate)
            except ValidationError as error:
                self.add_error("password1", error)

        if license_number and license_state and TherapistProfile.objects.filter(
            license_number__iexact=license_number,
            license_state__iexact=license_state,
        ).exists():
            self.add_error("license_number", ui_text("A therapist profile with this license already exists in that state."))

        if cleaned_data.get('invitation') and cleaned_data.get('offer_code'):
            self.add_error('offer_code', ui_text('Use only one invitation or offer code.'))
        elif cleaned_data.get('offer_code'):
            from apps.practices.founding_offer import offer_for
            try:
                offer_for(cleaned_data['offer_code'],cleaned_data.get('email'))
            except ValidationError as error:
                self.add_error('offer_code',error)
        elif cleaned_data.get("invitation"):
            from apps.practices.early_access import invitation_for
            invitation_for(cleaned_data["invitation"], cleaned_data.get("email"))
        return cleaned_data

    @transaction.atomic
    def save(self):
        invitation = None
        founding_offer = None
        if self.cleaned_data.get('offer_code'):
            from apps.practices.founding_offer import offer_for
            founding_offer = offer_for(self.cleaned_data['offer_code'],self.cleaned_data['email'],lock=True)
        if self.cleaned_data.get("invitation"):
            from apps.practices.early_access import invitation_for
            invitation = invitation_for(self.cleaned_data["invitation"], self.cleaned_data["email"], lock=True)
        User = get_user_model()
        user = User.objects.create_user(
            username=self.build_username(),
            email=self.cleaned_data["email"],
            password=self.cleaned_data["password1"],
            first_name=self.cleaned_data["first_name"],
            last_name=self.cleaned_data["last_name"],
        )
        trial_started = timezone.now()
        practice = Practice.objects.create(
            name=self.cleaned_data["practice_name"],
            subscription_required=True,
            free_trial_started_at=trial_started,
            free_trial_ends_at=trial_started + timedelta(days=30),
            practice_type=self.cleaned_data["practice_type"],
            email=self.cleaned_data.get("practice_email", ""),
            phone=self.cleaned_data.get("practice_phone", ""),
        )
        if invitation:
            try:
                practice.free_trial_ends_at = trial_started.replace(year=trial_started.year + 1)
            except ValueError:
                practice.free_trial_ends_at = trial_started.replace(year=trial_started.year + 1, day=28)
            practice.free_access_kind = "early_access"
            practice.save(update_fields=["free_trial_ends_at", "free_access_kind"])
            invitation.practice = practice
            invitation.redeemed_at = trial_started
            invitation.save(update_fields=["practice", "redeemed_at"])
        if founding_offer:
            from apps.practices.founding_offer import redeem_for_practice
            redeem_for_practice(founding_offer,practice,trial_started)
        TherapistProfile.objects.create(
            user=user,
            practice=practice,
            license_number=self.cleaned_data["license_number"],
            license_state=self.cleaned_data["license_state"],
            specialty=self.cleaned_data.get("specialty", ""),
        )
        UserProfile.objects.create(
            user=user,
            practice=practice,
            role=UserProfile.Role.OWNER,
            phone=self.cleaned_data.get("practice_phone", ""),
        )
        accept_standard_agreement(user, practice, self.cleaned_data)
        return user


class PasswordSetupForm(InterfaceFormMixin, SetPasswordForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        configure_password_fields(self, 'new_password1', 'new_password2', 'new-password-requirements')


class ForcePasswordChangeForm(PasswordSetupForm):
    pass

class EmailAuthenticationForm(InterfaceFormMixin, AuthenticationForm):
    username = forms.EmailField(
        label="Email",
        widget=forms.EmailInput(attrs={"autofocus": True, "autocomplete": "email"}),
    )

    error_messages = {
        "invalid_login": "Please enter a correct email and password.",
        "inactive": "This account is inactive.",
    }

    def clean(self):
        email = self.cleaned_data.get("username")
        if email:
            user = get_user_model().objects.filter(email__iexact=email).first()
            if user:
                self.cleaned_data["username"] = user.get_username()
        return super().clean()


class TeamMemberCreateForm(InterfaceFormMixin, forms.Form):
    role = forms.ChoiceField(choices=(
        (UserProfile.Role.THERAPIST, "Therapist"),
        (UserProfile.Role.ADMIN, "Practice Admin (full clinical access)"),
        (UserProfile.Role.ASSISTANT, "Administrative assistant"),
    ))
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150)
    email = forms.EmailField()
    phone = forms.CharField(max_length=20, required=False)
    license_number = forms.CharField(max_length=60, required=False)
    license_state = forms.CharField(max_length=60, required=False)
    specialty = forms.CharField(max_length=140, required=False)
    def __init__(self, *args, practice=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.practice = practice

    def build_username(self):
        User = get_user_model()
        base = self.cleaned_data["email"].split("@", 1)[0].strip().lower() or "user"
        base = "".join(char for char in base if char.isalnum() or char in "._+-")[:140] or "user"
        username = base
        counter = 2
        while User.objects.filter(username__iexact=username).exists():
            suffix = f"-{counter}"
            username = f"{base[:150 - len(suffix)]}{suffix}"
            counter += 1
        return username

    def clean_email(self):
        email = self.cleaned_data["email"]
        if get_user_model().objects.filter(email__iexact=email).exists():
            raise ValidationError(ui_text("A user with this email already exists."))
        return email

    def clean(self):
        cleaned_data = super().clean()
        from apps.practices.early_access import assert_free_seat_available
        assert_free_seat_available(self.practice, role=self.cleaned_data.get("role"))
        role = cleaned_data.get("role")
        license_number = cleaned_data.get("license_number")
        license_state = cleaned_data.get("license_state")

        if role == UserProfile.Role.THERAPIST:
            if not license_number:
                self.add_error("license_number", ui_text("Therapists need a license number."))
            if not license_state:
                self.add_error("license_state", ui_text("Therapists need a license state."))
            if license_number and license_state and TherapistProfile.objects.filter(
                license_number__iexact=license_number,
                license_state__iexact=license_state,
            ).exists():
                self.add_error("license_number", ui_text("A therapist profile with this license already exists in that state."))

        return cleaned_data

    @transaction.atomic
    def save(self):
        from apps.practices.early_access import assert_free_seat_available
        self.practice = Practice.objects.select_for_update().get(pk=self.practice.pk)
        assert_free_seat_available(self.practice, role=self.cleaned_data.get("role"))
        User = get_user_model()
        user = User.objects.create_user(
            username=self.build_username(),
            email=self.cleaned_data["email"],
            password=None,
            first_name=self.cleaned_data["first_name"],
            last_name=self.cleaned_data["last_name"],
        )
        if self.cleaned_data["role"] == UserProfile.Role.THERAPIST:
            TherapistProfile.objects.create(
                user=user,
                practice=self.practice,
                license_number=self.cleaned_data["license_number"],
                license_state=self.cleaned_data["license_state"],
                specialty=self.cleaned_data.get("specialty", ""),
            )
        profile = UserProfile(
            user=user,
            practice=self.practice,
            role=self.cleaned_data["role"],
            phone=self.cleaned_data.get("phone", ""),
            profile_photo=self.cleaned_data.get('profile_photo'),
            must_change_password=False,
        )
        if profile.role == UserProfile.Role.THERAPIST:
            from .access import DEFAULT_THERAPIST_PERMISSIONS

            profile.permissions = DEFAULT_THERAPIST_PERMISSIONS.copy()
        if profile.role == UserProfile.Role.ASSISTANT:
            from .assistant_access import DEFAULT_ASSISTANT_PERMISSIONS
            from copy import deepcopy
            profile.permissions = deepcopy(DEFAULT_ASSISTANT_PERMISSIONS)
        profile.full_clean()
        profile.save()
        return user


class ProfileDetailsForm(InterfaceFormMixin, forms.Form):
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150, required=False)
    email = forms.EmailField()
    phone = forms.CharField(max_length=20, required=False)

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        if settings.EMAIL_TWO_STEP_REQUIRED:
            self.fields['email'].widget.attrs['readonly'] = True
            self.fields['email'].help_text = 'Your sign-in email is protected. Contact support to change it.'
        if user and not self.is_bound:
            self.initial.update({
                'first_name': user.first_name,
                'last_name': user.last_name,
                'email': user.email,
                'phone': getattr(user.nuvia_profile, 'phone', ''),
            })

    def clean_email(self):
        email = self.cleaned_data['email']
        if settings.EMAIL_TWO_STEP_REQUIRED and email.casefold() != self.user.email.casefold():
            raise ValidationError(ui_text('Contact support to change your sign-in email securely.'))
        if get_user_model().objects.filter(email__iexact=email).exclude(pk=self.user.pk).exists():
            raise ValidationError(ui_text('A user with this email already exists.'))
        return email

    def save(self):
        user = self.user
        user.first_name = self.cleaned_data['first_name']
        user.last_name = self.cleaned_data['last_name']
        user.email = self.cleaned_data['email']
        user.save(update_fields=['first_name', 'last_name', 'email'])
        profile = user.nuvia_profile
        profile.phone = self.cleaned_data['phone']
        profile.save(update_fields=['phone', 'updated_at'])
        return user


class NotificationPreferencesForm(InterfaceFormMixin, forms.ModelForm):
    class Meta:
        model = UserProfile
        fields = ('session_email_notifications', 'request_email_notifications')
        labels = {
            'session_email_notifications': 'Session updates',
            'request_email_notifications': 'Client change requests',
        }


class FoundingOfferForm(InterfaceFormMixin, forms.Form):
    offer_code = forms.CharField(label='Personal offer code', max_length=100,
        widget=forms.TextInput(attrs={'autocomplete':'off','spellcheck':'false'}))
