#!/usr/bin/env bash
# Builds the blog from Notion and publishes it under /blog on the main site's bucket. Run by
# .github/workflows/publish-blog.yml (the shared run-task.yml) with the production environment.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
: "${NOTION_TOKEN:?}" "${NOTION_DATABASE_ID:?}" "${AWS_S3_BUCKET:?}" "${AWS_CLOUDFRONT_DISTRIBUTION_ID:?}"
export AWS_REGION=us-west-2 AWS_DEFAULT_REGION=us-west-2

node scripts/build-blog.mjs
# Images are content-hashed, so they can be cached for a long time.
aws s3 sync blog/images/ "s3://$AWS_S3_BUCKET/blog/images/" --cache-control "public, max-age=31536000, immutable" --delete
aws s3 sync blog/ "s3://$AWS_S3_BUCKET/blog/" --exclude "images/*" --cache-control "public, max-age=300" --delete
aws cloudfront create-invalidation --distribution-id "$AWS_CLOUDFRONT_DISTRIBUTION_ID" --paths "/blog/*"
