#!/usr/bin/env bash
# Deploys chrispivonka.com to its S3 bucket and CloudFront distribution; run by the shared
# pipeline (the `site` deployment in pipeline.yml). The old deploy workflow's steps: inject the
# stream configuration, stamp the build info (commit and passing tests) into the pages, sync the
# site's files (the blog is published separately), and invalidate the cache.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
: "${AWS_S3_BUCKET:?}" "${AWS_CLOUDFRONT_DISTRIBUTION_ID:?}" "${YOUTUBE_VIDEO_ID:?}" "${GITHUB_SHA:?}"

sed -i "s/YOUR_VIDEO_ID/$YOUTUBE_VIDEO_ID/g" subdomains/kittycam/stream-config.js
results="${RUNNER_TEMP:-/tmp}/jest-results.json"
NODE_OPTIONS=--experimental-vm-modules npx jest --silent --json --outputFile="$results" || true
passed=$(node -p "require('$results').numPassedTests")
node scripts/stamp-build.mjs --sha "$GITHUB_SHA" --tests "$passed" \
  index.html subdomains/3dprinting/printing.html subdomains/kittycam/kitty-cam.html

aws s3 sync . "s3://$AWS_S3_BUCKET" --exclude "*" \
  --include "*.html" --include "css/*" --include "js/*" --include "assets/*" --include "partials/*" \
  --include "robots.txt" --include "sitemap.xml" --include "manifest.json" --include ".well-known/*" \
  --include "subdomains/**" --exclude "blog/*" --delete
aws cloudfront create-invalidation --distribution-id "$AWS_CLOUDFRONT_DISTRIBUTION_ID" --paths "/*"
echo "https://chrispivonka.com" >"${DEPLOY_URL_FILE:?}"
