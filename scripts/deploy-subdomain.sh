#!/usr/bin/env bash
# Deploys a subdomain's SAM stack and static files: `deploy-subdomain.sh 3dprinting|kittycam`. Run
# by the shared pipeline with that subdomain's role and the template's runtimes. The old
# deploy-3dprinting/deploy-kittycam workflows' steps: inject the Lambda config, sam build and
# deploy, then sync the pages and the main site's shared assets and invalidate the cache.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
sub=${1:?usage: deploy-subdomain.sh 3dprinting|kittycam}
export SECRETS_REGION=us-west-2
case $sub in
  3dprinting)
    stack=printing3d page=printing.html
    params=("HostedZoneId=${PRINTING_HOSTED_ZONE_ID:?}")
    if [[ -n ${PRINTING_ALERT_EMAIL:-} ]]; then params+=("AlertEmail=$PRINTING_ALERT_EMAIL"); fi
    # No --delete: the printer's telemetry publisher writes printer-status.json and history/*.stl
    # straight to this bucket, outside of git.
    sync=(--include printing.html --include printing-config.js --include printing-loader.js --include printing-format.js
      --include request.html --include request-loader.js --include admin.html --include admin-loader.js
      --include robots.txt --include output.stl --include sample-box.stl)
    paths=(/printing.html /printing-config.js /printing-loader.js /printing-format.js /request.html /request-loader.js
      /admin.html /admin-loader.js /output.stl /sample-box.stl "/css/*" "/js/*" "/assets/*" "/partials/*")
    ;;
  kittycam)
    stack=kittycam page=kitty-cam.html
    # Which domains the page may connect to and embed (CSP), kept in Secrets Manager.
    origins=$(aws secretsmanager get-secret-value --secret-id kittycam/stream-origins --region "$SECRETS_REGION" \
      --query SecretString --output text 2>/dev/null || echo '{}')
    connect=$(jq -r ".connect_src // \"'self'\"" <<<"$origins")
    frame=$(jq -r '.frame_src // "https://www.youtube.com https://www.youtube-nocookie.com"' <<<"$origins")
    params=("HostedZoneId=${KITTYCAM_HOSTED_ZONE_ID:?}" "AlertEmail=${KITTYCAM_ALERT_EMAIL:?}"
      "StreamConnectOrigins=$connect" "StreamFrameOrigins=$frame")
    sync=(--include kitty-cam.html --include stream-config.js --include stream-loader.js --include health.json
      --include robots.txt --delete)
    paths=("/*")
    ;;
  *) echo "unknown subdomain: $sub" >&2; exit 2 ;;
esac

(cd "infra/$sub" && node buildspec.mjs && sam build && sam deploy --no-fail-on-empty-changeset --parameter-overrides "${params[@]}")
output() {
  aws cloudformation describe-stacks --stack-name "$stack" --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text
}
bucket=$(output ContentBucketName)
distribution=$(output DistributionId)

node scripts/stamp-build.mjs --sha "$GITHUB_SHA" "subdomains/$sub/$page"
aws s3 sync "subdomains/$sub/" "s3://$bucket" --exclude "*" "${sync[@]}"
for dir in css js assets partials; do aws s3 sync "$dir/" "s3://$bucket/$dir/"; done
aws cloudfront create-invalidation --distribution-id "$distribution" --paths "${paths[@]}"
echo "https://$sub.chrispivonka.com" >"${DEPLOY_URL_FILE:?}"
