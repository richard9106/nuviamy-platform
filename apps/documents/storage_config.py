"""Amazon S3 settings with support for the SDK credential provider chain."""
from django.core.exceptions import ImproperlyConfigured


def cloud_storage_settings(env):
    backend = env.get('DJANGO_STORAGE_BACKEND', '')
    if not backend:
        return {}
    if backend != 's3':
        raise ImproperlyConfigured('Set DJANGO_STORAGE_BACKEND to s3 or leave it empty for local storage.')
    bucket = env.get('AWS_STORAGE_BUCKET_NAME', '').strip()
    if not bucket:
        raise ImproperlyConfigured('Cloud storage requires a bucket name.')
    access = env.get('AWS_ACCESS_KEY_ID') or None
    secret = env.get('AWS_SECRET_ACCESS_KEY') or None
    if bool(access) != bool(secret):
        raise ImproperlyConfigured('Configure both static credentials or neither for an instance role.')
    endpoint = env.get('AWS_S3_ENDPOINT_URL') or None
    if endpoint:
        raise ImproperlyConfigured('Remove AWS_S3_ENDPOINT_URL to use native Amazon S3.')
    region = env.get('AWS_S3_REGION_NAME') or 'us-east-1'
    if region == 'auto':
        raise ImproperlyConfigured('Native S3 requires an explicit AWS region.')
    return {'AWS_ACCESS_KEY_ID': access, 'AWS_SECRET_ACCESS_KEY': secret,
            'AWS_SESSION_TOKEN': env.get('AWS_SESSION_TOKEN') or None,
            'AWS_STORAGE_BUCKET_NAME': bucket, 'AWS_S3_ENDPOINT_URL': endpoint,
            'AWS_S3_REGION_NAME': region, 'AWS_S3_SIGNATURE_VERSION': 's3v4',
            'AWS_S3_ADDRESSING_STYLE': 'virtual',
            'AWS_DEFAULT_ACL': None, 'AWS_QUERYSTRING_AUTH': True,
            'AWS_S3_FILE_OVERWRITE': False}
