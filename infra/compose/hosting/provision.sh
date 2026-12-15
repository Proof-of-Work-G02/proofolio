#!/bin/sh
set -eu

: "${HOSTING_S3_ACCESS_KEY_ID:?Set a dedicated hosting access key in the shell or .env}"
: "${HOSTING_S3_SECRET_ACCESS_KEY:?Set a dedicated hosting secret in the shell or .env}"
if [ "$HOSTING_S3_ACCESS_KEY_ID" = "$S3_ACCESS_KEY_ID" ] ||
   [ "$HOSTING_S3_SECRET_ACCESS_KEY" = "$S3_SECRET_ACCESS_KEY" ]; then
    echo "Use a hosting identity separate from the RustFS administrator." >&2
    exit 1
fi

bucket=$S3_BUCKET_PUBLISHED_WEBSITES
case "$bucket" in
    ''|*[!a-z0-9.-]*) echo "Invalid published websites bucket name." >&2; exit 1 ;;
esac
if [ "$bucket" = "$S3_BUCKET_UPLOADS" ] || [ "$bucket" = "$S3_BUCKET_EXTRACTION_RESULTS" ]; then
    echo "Use a separate bucket for published websites." >&2
    exit 1
fi

# The bundled rc reuses RustFS's authenticated admin client. Its alias and policy
# file live in the provisioner's temporary filesystem.
umask 077
policy=/tmp/published-object-reader.json
cat > "$policy" <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": "s3:GetObject",
      "Resource": "arn:aws:s3:::$bucket/*/*"
    }
  ]
}
EOF

rc alias set local "$AWS_ENDPOINT_URL_S3" "$S3_ACCESS_KEY_ID" "$S3_SECRET_ACCESS_KEY" \
    --region "$AWS_REGION" --bucket-lookup path >/dev/null
if rc admin service-account info local "$HOSTING_S3_ACCESS_KEY_ID" >/dev/null 2>&1; then
    rc admin service-account update local "$HOSTING_S3_ACCESS_KEY_ID" \
        --secret-key "$HOSTING_S3_SECRET_ACCESS_KEY" --policy "$policy" >/dev/null
else
    rc admin service-account create local "$HOSTING_S3_ACCESS_KEY_ID" \
        "$HOSTING_S3_SECRET_ACCESS_KEY" --policy "$policy" >/dev/null
fi
