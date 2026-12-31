#!/usr/bin/env bash
set -euo pipefail

STACK_NAME="${1:-line-expense-tracker}"
REGION="${2:-ap-south-1}"

BUCKET=$(aws cloudformation describe-stacks \
  --stack-name "$STACK_NAME" \
  --region "$REGION" \
  --query "Stacks[0].Outputs[?OutputKey=='FrontendBucketName'].OutputValue" \
  --output text)

DIST_ID=$(aws cloudformation describe-stacks \
  --stack-name "$STACK_NAME" \
  --region "$REGION" \
  --query "Stacks[0].Outputs[?OutputKey=='CloudFrontDistributionId'].OutputValue" \
  --output text)

echo "Syncing frontend/ to s3://${BUCKET} ..."
aws s3 sync frontend/ "s3://${BUCKET}/" --delete --region "$REGION"

# Ensure PWA manifest has proper MIME type and shell entry points never stick in browser cache
aws s3 cp frontend/manifest.webmanifest "s3://${BUCKET}/manifest.webmanifest" \
  --content-type "application/manifest+json" \
  --cache-control "no-cache" \
  --region "$REGION" >/dev/null

aws s3 cp frontend/sw.js "s3://${BUCKET}/sw.js" \
  --content-type "application/javascript" \
  --cache-control "no-cache, no-store, must-revalidate" \
  --region "$REGION" >/dev/null

aws s3 cp frontend/index.html "s3://${BUCKET}/index.html" \
  --content-type "text/html; charset=utf-8" \
  --cache-control "no-cache" \
  --region "$REGION" >/dev/null

echo "Invalidating CloudFront distribution ${DIST_ID} ..."
aws cloudfront create-invalidation \
  --distribution-id "$DIST_ID" \
  --paths "/*" >/dev/null

echo "Done! Dashboard updated."
