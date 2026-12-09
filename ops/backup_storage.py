"""Upload an encrypted database backup, to a dedicated Amazon S3 bucket."""
import os
import sys
import boto3


def destination(env):
    bucket = env.get('BACKUP_S3_BUCKET', '').strip()
    if not bucket:
        raise ValueError('BACKUP_S3_BUCKET is required.')
    if bucket == env.get('AWS_STORAGE_BUCKET_NAME', '').strip():
        raise ValueError('The backup bucket must be separate from the documents bucket.')
    options = {'region_name': env.get('AWS_S3_REGION_NAME') or 'us-east-1'}
    if options['region_name'] == 'auto':
        raise ValueError('Native S3 backups require an AWS region.')
    if env.get('AWS_S3_ENDPOINT_URL'):
        raise ValueError('Remove AWS_S3_ENDPOINT_URL to use native S3 backups.')
    access, secret = env.get('AWS_ACCESS_KEY_ID'), env.get('AWS_SECRET_ACCESS_KEY')
    if bool(access) != bool(secret):
        raise ValueError('Partial static credentials are not allowed.')
    if access:
        options.update(aws_access_key_id=access, aws_secret_access_key=secret)
        if env.get('AWS_SESSION_TOKEN'):
            options['aws_session_token'] = env['AWS_SESSION_TOKEN']
    return bucket, options


def main():
    bucket, options = destination(os.environ)
    path, key = sys.argv[1:]
    if not path.endswith('.gpg'):
        raise ValueError('Only encrypted GPG backups may be uploaded.')
    boto3.client('s3', **options).upload_file(path, bucket, key)
    print('Encrypted database backup uploaded.')


if __name__ == '__main__':
    main()
