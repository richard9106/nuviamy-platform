from pathlib import Path
import os

from dotenv import load_dotenv
from django.core.exceptions import ImproperlyConfigured

from .production import validate_production_settings

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / '.env')

SECRET_KEY = os.getenv('DJANGO_SECRET_KEY', 'dev-only-secret-key')
DJANGO_ENVIRONMENT = os.getenv('DJANGO_ENVIRONMENT', '').strip().lower()
if DJANGO_ENVIRONMENT not in {'', 'development', 'test', 'production'}:
    raise ImproperlyConfigured('DJANGO_ENVIRONMENT must be development, test, or production')
DEBUG = os.getenv('DJANGO_DEBUG', 'false' if DJANGO_ENVIRONMENT == 'production' else 'true').lower() == 'true'
if not DJANGO_ENVIRONMENT:
    DJANGO_ENVIRONMENT = 'development' if DEBUG else 'production'
ALLOWED_HOSTS = [host.strip() for host in os.getenv('DJANGO_ALLOWED_HOSTS', '127.0.0.1,localhost').split(',') if host.strip()]

MIGRATION_REHEARSAL = os.getenv('MIGRATION_REHEARSAL', 'false').lower() == 'true'

SENTRY_DSN = os.getenv('SENTRY_DSN', '')
SENTRY_ENVIRONMENT = os.getenv('SENTRY_ENVIRONMENT', 'development' if DEBUG else 'production')
SENTRY_TRACES_SAMPLE_RATE = float(os.getenv('SENTRY_TRACES_SAMPLE_RATE', '0'))
if SENTRY_DSN:
    import sentry_sdk
    from .sentry_privacy import before_send, discard_transaction, discard_breadcrumb
    from sentry_sdk.integrations.django import DjangoIntegration

    sentry_sdk.init(
        dsn=SENTRY_DSN,
        environment=SENTRY_ENVIRONMENT,
        integrations=[DjangoIntegration()],
        send_default_pii=False,
        include_local_variables=False,
        traces_sample_rate=SENTRY_TRACES_SAMPLE_RATE,
        before_send=before_send,
        before_send_transaction=discard_transaction,
        before_breadcrumb=discard_breadcrumb,
        profiles_sample_rate=0.0,
        enable_logs=False,
        send_client_reports=False,
    )

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    # funtionalities
    'config.apps.SummernoteConfig',
    # core apps
    'apps.dashboard',
    'apps.practices',
    'apps.clients',
    'apps.appointments',
    'apps.clinical',
    'apps.accounts',
    'apps.billing',
    'apps.portal',
    'apps.documents',
    'apps.audit',
    'apps.telehealth',
    'apps.notifications',
    'apps.practice_ai',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'apps.dashboard.marketing.PublicWebsiteCanonicalMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'apps.accounts.localization.InterfaceLocaleMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'apps.practices.timezones.PracticeTimezoneMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'apps.audit.middleware.AccessAuditMiddleware',
    'apps.accounts.security_middleware.SecuritySessionMiddleware',
    'apps.accounts.assistant_access.AssistantBoundaryMiddleware',
    'apps.billing.access.SubscriptionAccessMiddleware',
    'apps.dashboard.form_drawers.WorkspaceFormDrawerMiddleware',
    'apps.dashboard.website_metrics.PublicWebsiteMetricsMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'
TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {'context_processors': [
            'django.template.context_processors.request',
            'django.contrib.auth.context_processors.auth',
            'django.contrib.messages.context_processors.messages',
            'apps.portal.context_processors.portal_request_badge',
            'apps.accounts.access.permission_context',
            'apps.accounts.context_processors.security_context',
            'apps.accounts.context_processors.appearance_context',
            'apps.practice_ai.access.context',
            'apps.accounts.legal.legal_context',
        ], 'builtins': ['apps.billing.templatetags.money', 'django.templatetags.l10n']},
    },
]
WSGI_APPLICATION = 'config.wsgi.application'

if os.getenv('POSTGRES_DB'):
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': os.getenv('POSTGRES_DB'),
            'USER': os.getenv('POSTGRES_USER'),
            'PASSWORD': os.getenv('POSTGRES_PASSWORD'),
            'HOST': os.getenv('POSTGRES_HOST', 'localhost'),
            'PORT': os.getenv('POSTGRES_PORT', '5432'),
        }
    }
else:
    DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': BASE_DIR / 'db.sqlite3'}}

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
    {'NAME': 'apps.accounts.password_validation.PasswordCharacterValidator'},
]
LANGUAGE_CODE = 'en-us'
LANGUAGES = [('en-us', 'English'), ('es', 'Español')]
LOCALE_PATHS = [BASE_DIR / 'locale']
LANGUAGE_COOKIE_AGE = 31536000
LANGUAGE_COOKIE_HTTPONLY = True
LANGUAGE_COOKIE_SECURE = not DEBUG
LANGUAGE_COOKIE_SAMESITE = 'Lax'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True
STATIC_URL = 'static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'
MEDIA_URL = '/media/'
MEDIA_ROOT = os.path.join(BASE_DIR, 'media/')
DJANGO_STORAGE_BACKEND = os.getenv('DJANGO_STORAGE_BACKEND', '')
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage'},
}

if DJANGO_STORAGE_BACKEND in {'r2', 's3'}:
    from apps.documents.storage_config import cloud_storage_settings
    globals().update(cloud_storage_settings(os.environ))
    STORAGES['default'] = {'BACKEND': 'storages.backends.s3.S3Storage'}
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
# Summernote attachments have no Practice/client authorization boundary.
# Upload documents through the scoped Documents workspace instead.
SUMMERNOTE_CONFIG = {
    'disable_attachment': True,
    'attachment_require_authentication': True,
}
LOGIN_URL = 'login'
LOGIN_REDIRECT_URL = 'dashboard'
LOGOUT_REDIRECT_URL = 'login'

GOOGLE_OAUTH_CLIENT_ID = os.getenv('GOOGLE_OAUTH_CLIENT_ID', '')
GOOGLE_OAUTH_CLIENT_SECRET = os.getenv('GOOGLE_OAUTH_CLIENT_SECRET', '')
GOOGLE_OAUTH_REDIRECT_URI = os.getenv('GOOGLE_OAUTH_REDIRECT_URI', '')
FIELD_ENCRYPTION_KEY = os.getenv('FIELD_ENCRYPTION_KEY', '')

# Embedded video is opt-in until its IAM policy, cleanup timer and pilot are reviewed.
TELEHEALTH_ENABLED = os.getenv('TELEHEALTH_ENABLED', 'false').lower() == 'true'
TELEHEALTH_GENERAL_AVAILABLE = os.getenv('TELEHEALTH_GENERAL_AVAILABLE', 'false').lower() == 'true'
TELEHEALTH_PRACTICE_IDS = tuple(int(v.strip()) for v in os.getenv('TELEHEALTH_PRACTICE_IDS', '').split(',') if v.strip())
TELEHEALTH_CONTROL_REGION = os.getenv('TELEHEALTH_CONTROL_REGION', 'us-east-1')
TELEHEALTH_MEDIA_REGION = os.getenv('TELEHEALTH_MEDIA_REGION', 'us-east-1')
TELEHEALTH_MAX_CONCURRENT_ROOMS = 5
TELEHEALTH_MAX_SESSION_MINUTES = 120
TELEHEALTH_EARLY_JOIN_MINUTES = 15
TELEHEALTH_END_GRACE_MINUTES = 15

STRIPE_SECRET_KEY = os.getenv('STRIPE_SECRET_KEY', '')
STRIPE_PUBLISHABLE_KEY = os.getenv('STRIPE_PUBLISHABLE_KEY', '')
STRIPE_WEBHOOK_SECRET = os.getenv('STRIPE_WEBHOOK_SECRET', '')
# Optional, isolated live-delivery probe while payments remain in test mode.
STRIPE_LIVE_VERIFY_WEBHOOK_SECRET = os.getenv('STRIPE_LIVE_VERIFY_WEBHOOK_SECRET', '')
STRIPE_LIVE_VERIFY_NONCE = os.getenv('STRIPE_LIVE_VERIFY_NONCE', '')
STRIPE_INVOICE_TEMPLATE_ID = os.getenv('STRIPE_INVOICE_TEMPLATE_ID', '')
STRIPE_PRICE_PER_USER_MONTHLY = os.getenv('STRIPE_PRICE_PER_USER_MONTHLY', '')
STRIPE_PRICE_PER_USER_YEARLY = os.getenv('STRIPE_PRICE_PER_USER_YEARLY', '')
STRIPE_PRICE_IDS = {
    'solo': {
        'monthly': STRIPE_PRICE_PER_USER_MONTHLY or os.getenv('STRIPE_PRICE_SOLO_MONTHLY', ''),
        'yearly': STRIPE_PRICE_PER_USER_YEARLY or os.getenv('STRIPE_PRICE_SOLO_YEARLY', ''),
    },
    'group': {
        'monthly': STRIPE_PRICE_PER_USER_MONTHLY or os.getenv('STRIPE_PRICE_GROUP_MONTHLY', ''),
        'yearly': STRIPE_PRICE_PER_USER_YEARLY or os.getenv('STRIPE_PRICE_GROUP_YEARLY', ''),
    },
    'clinic': {
        'monthly': STRIPE_PRICE_PER_USER_MONTHLY or os.getenv('STRIPE_PRICE_CLINIC_MONTHLY', ''),
        'yearly': STRIPE_PRICE_PER_USER_YEARLY or os.getenv('STRIPE_PRICE_CLINIC_YEARLY', ''),
    },
}

CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.getenv('DJANGO_CSRF_TRUSTED_ORIGINS', '').split(',')
    if origin.strip()
]
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# Production is served exclusively through HTTPS behind the host Nginx proxy.
SECURE_SSL_REDIRECT = os.getenv('SECURE_SSL_REDIRECT', 'false' if DEBUG else 'true').lower() == 'true'
SESSION_COOKIE_SECURE = os.getenv('SESSION_COOKIE_SECURE', 'false' if DEBUG else 'true').lower() == 'true'
CSRF_COOKIE_SECURE = os.getenv('CSRF_COOKIE_SECURE', 'false' if DEBUG else 'true').lower() == 'true'
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'
SECURE_HSTS_SECONDS = int(os.getenv('SECURE_HSTS_SECONDS', '0' if DEBUG else '31536000'))
SECURE_HSTS_INCLUDE_SUBDOMAINS = os.getenv('SECURE_HSTS_INCLUDE_SUBDOMAINS', 'false' if DEBUG else 'true').lower() == 'true'
SECURE_HSTS_PRELOAD = os.getenv('SECURE_HSTS_PRELOAD', 'false' if DEBUG else 'true').lower() == 'true'

EMAIL_BACKEND = os.getenv('EMAIL_BACKEND', 'django.core.mail.backends.smtp.EmailBackend')
AWS_SES_REGION = os.getenv('AWS_SES_REGION', '')
AWS_SES_CONFIGURATION_SET = os.getenv('AWS_SES_CONFIGURATION_SET', '')
EMAIL_HOST = os.getenv('EMAIL_HOST', 'localhost')
EMAIL_PORT = int(os.getenv('EMAIL_PORT', '25'))
EMAIL_HOST_USER = os.getenv('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.getenv('EMAIL_HOST_PASSWORD', '')
EMAIL_USE_TLS = os.getenv('EMAIL_USE_TLS', 'false').lower() == 'true'
EMAIL_USE_SSL = os.getenv('EMAIL_USE_SSL', 'false').lower() == 'true'
DEFAULT_FROM_EMAIL = os.getenv('DEFAULT_FROM_EMAIL', 'NuviaMy <noreply@nuviamy.com>')
SUPPORT_EMAIL = os.getenv('SUPPORT_EMAIL', 'support@nuviamy.com')
SIGNUP_NOTIFICATION_EMAIL = os.getenv('SIGNUP_NOTIFICATION_EMAIL', SUPPORT_EMAIL)
OPERATOR_TAX_ID = os.getenv('OPERATOR_TAX_ID', '')

if DJANGO_ENVIRONMENT == 'production':
    validate_production_settings(globals())

# MFA is deferred during pre-client development; enable before clinical onboarding.
MFA_REQUIRED = os.getenv('DJANGO_MFA_REQUIRED', 'false').strip().lower() == 'true'
# Operators must enroll an authenticator even when global clinician MFA is off.
MFA_PRIVILEGED_REQUIRED = os.getenv('DJANGO_MFA_PRIVILEGED_REQUIRED',
    'true' if DJANGO_ENVIRONMENT == 'production' else 'false').strip().lower() == 'true'
SECURITY_IDLE_TIMEOUT = 60 * 60
SECURITY_ABSOLUTE_TIMEOUT = 8 * 60 * 60
SECURITY_CHALLENGE_TIMEOUT = 10 * 60
SECURITY_REAUTH_TIMEOUT = 5 * 60
SESSION_COOKIE_AGE = SECURITY_ABSOLUTE_TIMEOUT
SESSION_EXPIRE_AT_BROWSER_CLOSE = True

# Email verification gates all authenticated routes, including admin and portal.
EMAIL_TWO_STEP_REQUIRED = os.getenv('DJANGO_EMAIL_TWO_STEP_REQUIRED', 'false').strip().lower() == 'true'
# Disabled unless all three values identify the isolated reviewer tenant.
GOOGLE_REVIEW_USER_ID = os.getenv('GOOGLE_REVIEW_USER_ID', '')
GOOGLE_REVIEW_PRACTICE_ID = os.getenv('GOOGLE_REVIEW_PRACTICE_ID', '')
GOOGLE_REVIEW_ACCESS_EXPIRES_AT = os.getenv('GOOGLE_REVIEW_ACCESS_EXPIRES_AT', '')


EMAIL_TIMEOUT = 15

# Trusted canonical origin for notification links (never derived from request Host).
NOTIFICATION_SITE_URL = os.getenv('NOTIFICATION_SITE_URL', 'https://nuviamy.com').rstrip('/')

# Aggregate public-site counters; disabled in development and automated tests.
PUBLIC_WEBSITE_METRICS_ENABLED = os.getenv(
    "PUBLIC_WEBSITE_METRICS_ENABLED", "true" if DJANGO_ENVIRONMENT == "production" else "false"
).lower() == "true"

# Administrative AI: opt-in pilot; no external inference or add-on purchases by default.
PRACTICE_AI_ENABLED = os.getenv('PRACTICE_AI_ENABLED', 'false').lower() == 'true'
PRACTICE_AI_GENERAL_AVAILABLE = os.getenv('PRACTICE_AI_GENERAL_AVAILABLE', 'false').lower() == 'true'
PRACTICE_AI_PRACTICE_IDS = tuple(int(v.strip()) for v in os.getenv('PRACTICE_AI_PRACTICE_IDS', '').split(',') if v.strip())
PRACTICE_AI_BUDGET_USD = os.getenv('PRACTICE_AI_BUDGET_USD', '20')
PRACTICE_AI_BILLING_ENABLED = os.getenv('PRACTICE_AI_BILLING_ENABLED', 'false').lower() == 'true'
STRIPE_AI_MONTHLY_PRICE_ID = os.getenv('STRIPE_AI_MONTHLY_PRICE_ID', '')
