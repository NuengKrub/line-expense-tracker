#!/usr/bin/env bash
set -euo pipefail

STACK_NAME="${1:-line-expense-tracker}"
REGION="${2:-ap-south-1}"
PREFIX="/${STACK_NAME}"

echo "=== บันทึกค่าความลับลง AWS SSM Parameter Store (ฟรี 100%, ทำครั้งเดียว) ==="
echo "Stack: ${STACK_NAME} | Region: ${REGION} | Path: ${PREFIX}/*"
echo ""

DEFAULT_URL=$(aws cloudformation describe-stacks \
  --stack-name "$STACK_NAME" \
  --region "$REGION" \
  --query "Stacks[0].Outputs[?OutputKey=='DashboardUrl'].OutputValue" \
  --output text 2>/dev/null || true)

read -rp "1) ใส่ LINE Channel Secret (เว้นว่างเพื่อคงค่าเดิม): " LINE_SECRET
read -rp "2) ใส่ LINE Channel Access Token (เว้นว่างเพื่อคงค่าเดิม): " LINE_TOKEN
read -rp "3) ใส่ Dashboard PIN (เช่น 2569, พิมพ์ '-' เพื่อลบ PIN, หรือเว้นว่างเพื่อคงค่าเดิม): " DASH_PIN
read -rp "4) ใส่ Dashboard URL [${DEFAULT_URL:-https://expense.nuengkrub.com}]: " DASH_URL
read -rp "5) ใส่ Gemini API Key สำหรับอ่านสลิปธนาคาร (เว้นว่างเพื่อคงค่าเดิม): " GEMINI_KEY
DASH_URL="${DASH_URL:-${DEFAULT_URL:-https://expense.nuengkrub.com}}"

put_param() {
  local name="$1"
  local value="$2"
  local type="$3"
  aws ssm put-parameter \
    --region "$REGION" \
    --name "${PREFIX}/${name}" \
    --value "$value" \
    --type "$type" \
    --overwrite >/dev/null
  echo "  ✓ บันทึก ${PREFIX}/${name} เรียบร้อย"
}

if [[ -n "$LINE_SECRET" ]]; then
  put_param "LINE_CHANNEL_SECRET" "$LINE_SECRET" "SecureString"
fi

if [[ -n "$LINE_TOKEN" ]]; then
  put_param "LINE_CHANNEL_ACCESS_TOKEN" "$LINE_TOKEN" "SecureString"
fi

if [[ "$DASH_PIN" == "-" ]]; then
  aws ssm delete-parameter --region "$REGION" --name "${PREFIX}/DASHBOARD_PIN" >/dev/null 2>&1 || true
  echo "  ✓ ลบ ${PREFIX}/DASHBOARD_PIN เรียบร้อย"
elif [[ -n "$DASH_PIN" ]]; then
  put_param "DASHBOARD_PIN" "$DASH_PIN" "SecureString"
fi

if [[ -n "$DASH_URL" ]]; then
  put_param "DASHBOARD_URL" "$DASH_URL" "String"
fi

if [[ -n "$GEMINI_KEY" ]]; then
  put_param "GEMINI_API_KEY" "$GEMINI_KEY" "SecureString"
fi

echo ""
echo "เสร็จเรียบร้อย! ค่าทั้งหมดถูกเข้ารหัสเก็บใน AWS SSM Parameter Store แล้ว"
echo "ครั้งต่อไปเวลาอัปเดตโค้ด แค่รัน: ./scripts/update.sh"
