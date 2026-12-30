#!/usr/bin/env bash
set -euo pipefail

STACK_NAME="${1:-line-expense-tracker}"
REGION="${AWS_REGION:-ap-southeast-1}"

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

echo "Invalidating CloudFront distribution ${DIST_ID} ..."
aws cloudfront create-invalidation \
  --distribution-id "$DIST_ID" \
  --paths "/*" >/dev/null

echo "Done! Dashboard updated."
