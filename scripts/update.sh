#!/usr/bin/env bash
set -euo pipefail

STACK_NAME="${1:-line-expense-tracker}"
REGION="${2:-ap-south-1}"

echo "=== Updating ${STACK_NAME} in ${REGION} (secrets loaded automatically from AWS SSM) ==="

git pull
sam build

# Preserve existing custom domain settings from CloudFormation if already configured
EXISTING_DOMAIN=$(aws cloudformation describe-stacks \
  --stack-name "$STACK_NAME" \
  --region "$REGION" \
  --query "Stacks[0].Parameters[?ParameterKey=='CustomDomainName'].ParameterValue" \
  --output text 2>/dev/null || true)

EXISTING_CERT=$(aws cloudformation describe-stacks \
  --stack-name "$STACK_NAME" \
  --region "$REGION" \
  --query "Stacks[0].Parameters[?ParameterKey=='AcmCertificateArn'].ParameterValue" \
  --output text 2>/dev/null || true)

PARAM_ARGS=""
if [[ -n "$EXISTING_DOMAIN" && "$EXISTING_DOMAIN" != "None" && -n "$EXISTING_CERT" && "$EXISTING_CERT" != "None" ]]; then
  PARAM_ARGS="CustomDomainName=${EXISTING_DOMAIN} AcmCertificateArn=${EXISTING_CERT}"
fi

if [[ -n "$PARAM_ARGS" ]]; then
  sam deploy \
    --stack-name "$STACK_NAME" \
    --region "$REGION" \
    --capabilities CAPABILITY_IAM \
    --resolve-s3 \
    --no-confirm-changeset \
    --no-fail-on-empty-changeset \
    --parameter-overrides $PARAM_ARGS
else
  sam deploy \
    --stack-name "$STACK_NAME" \
    --region "$REGION" \
    --capabilities CAPABILITY_IAM \
    --resolve-s3 \
    --no-confirm-changeset \
    --no-fail-on-empty-changeset
fi

./scripts/deploy_frontend.sh "$STACK_NAME" "$REGION"
echo "Ensuring LINE Rich Menu is active ..."
python3 scripts/setup_rich_menu.py "$STACK_NAME" "$REGION" || echo "Warning: Rich Menu setup skipped"
echo "=== All done! ==="
