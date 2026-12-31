# ระบบบันทึกรายรับ-รายจ่าย LINE + AWS (Python)

ระบบจดรายรับ-รายจ่ายผ่าน **LINE Messaging API** (รองรับพิมพ์ข้อความ 1-1 / กลุ่ม, พิมพ์หลายบรรทัด, อ่านรูปสลิปธนาคารด้วย Gemini Vision) ทำงานแบบ Serverless บน **AWS (Python 3.13 + DynamoDB + API Gateway + CloudFront + S3 + SSM)** พร้อมหน้าเว็บ **ตารางและกราฟ 3 ระดับ (รายวัน / รายเดือน / รายปี)** รองรับโดเมน **`expense.nuengkrub.com`**

> 📘 **สรุปการทำงานและไดอะแกรมทั้งระบบ**: อ่านได้ที่ [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)

---

## รูปแบบการพิมพ์ข้อความใน LINE

ใช้อักษรนำหน้า `#` (หรือ `.`, `/`, `+`, `-`) เพื่อแยกจากข้อความแชททั่วไป

| ข้อความที่พิมพ์ใน LINE | ประเภทที่ระบบจับได้ | หมวดหมู่ | จำนวนเงิน |
| :--- | :--- | :--- | ---: |
| `#เงินเดือน 45000` | รายรับ | เงินเดือนและรายได้ | +45,000 |
| `#เงินฝาก 5,000` | รายรับ | เงินออมและเงินฝาก | +5,000 |
| `#เงินเก็บ 3500` | รายรับ | เงินออมและเงินฝาก | +3,500 |
| `#ค่าเตี๋ยว 60` / `#ก๋วยเตี๋ยว 65` | รายจ่าย | อาหาร | -60 / -65 |
| `#ข้าวเช้า 55 บาท` / `#ข้าวเที่ยง 80` | รายจ่าย | อาหาร | -55 / -80 |
| `#ค่ากาแฟ 75` / `#กาแฟ 65` | รายจ่าย | เครื่องดื่มและขนม | -75 / -65 |
| `#เค็ก 120` / `#ค่าเค็ก 135` / `#ค่าขนม 45` | รายจ่าย | เครื่องดื่มและขนม | -120 / -135 / -45 |
| `#ค่าจอดรถ 40` / `#ค่าทางด่วน 50` | รายจ่าย | เดินทาง | -40 / -50 |
| `#ให้เงินลูก 200` | รายจ่าย | ครอบครัว | -200 |
| `+ขายของ 850` | **บังคับเป็นรายรับ** | เงินเดือนและรายได้ | +850 |
| `-ซื้อของ 320` | **บังคับเป็นรายจ่าย** | รายจ่ายทั่วไป | -320 |
| `วันนี้กินอะไรดี` | *(ข้าม ไม่บันทึก)* | — | — |

### คำสั่งพิเศษใน LINE
- `#สรุปวันนี้` — ดูสรุปรายรับ-รายจ่ายวันนี้
- `#สรุป` หรือ `#สรุป 2026-12` — ดูสรุปรายเดือนพร้อมหมวดจ่ายสูงสุด
- `#ลบ` — ยกเลิกรายการล่าสุดที่เพิ่งบันทึก
- `#กราฟ` หรือ `#เว็บ` — ส่งลิงก์เปิดหน้าตารางและกราฟ (`https://expense.nuengkrub.com`)
- `#วิธีใช้` — แสดงวิธีพิมพ์

---

## 1. ทดสอบในเครื่องก่อน Deploy (ไม่ต้องมีบัญชี AWS)

```bash
# รัน Unit Tests ทั้งหมด
python3 -m unittest discover -s backend/tests -v

# เปิดเซิร์ฟเวอร์ทดสอบในเครื่อง (Python + SQLite + Dashboard)
python3 backend/src/local_server.py
```

เปิดเบราว์เซอร์ไปที่ `http://127.0.0.1:8080` เพื่อทดสอบพิมพ์ข้อความจำลองแบบ LINE ดูตารางและกราฟทันที

---

## 2. ขั้นตอน Deploy ขึ้น AWS + เชื่อมโดเมน `expense.nuengkrub.com`

### ขั้นที่ 1: ขอ SSL Certificate สำหรับ `nuengkrub.com` (ครั้งเดียว)
1. ไปที่ **AWS Certificate Manager (ACM)** — **ต้องเลือก Region `us-east-1` (N. Virginia)** เพราะ CloudFront ใช้ใบรับรองจาก Region นี้เท่านั้น
2. กด **Request certificate** → ใส่ `expense.nuengkrub.com` (หรือ `*.nuengkrub.com`)
3. ยืนยันความเป็นเจ้าของโดเมนด้วย DNS (เพิ่ม CNAME ที่ ACM ให้มาใน DNS ของ `nuengkrub.com`)
4. คัดลอก **Certificate ARN** เก็บไว้

### ขั้นที่ 2: สร้าง LINE Official Account & Messaging API
1. ไปที่ [LINE Developers Console](https://developers.line.biz/)
2. สร้าง Provider → สร้าง **Messaging API Channel**
3. คัดลอกค่า 2 ตัว:
   - **Channel secret** (แท็บ Basic settings)
   - **Channel access token (long-lived)** (แท็บ Messaging API)
4. ปิด **Auto-reply messages** ใน LINE Official Account Manager เพื่อไม่ให้บอทตอบข้อความอัตโนมัติซ้อนกัน

### ขั้นที่ 3: Deploy ด้วย AWS SAM CLI (แนะนำ Region `ap-southeast-1` Singapore)

```bash
sam build
sam deploy --guided --region ap-southeast-1
```

กรอกค่าพารามิเตอร์ตอนถาม:
- `Stack Name`: `line-expense-tracker`
- `LineChannelSecret`: ใส่ Channel Secret จาก LINE
- `LineChannelAccessToken`: ใส่ Channel Access Token จาก LINE
- `DashboardPin`: ตั้งรหัส PIN ส่วนตัวสำหรับเปิดหน้าเว็บ เช่น `2569` (เว้นว่างได้ถ้าไม่ต้องการล็อก)
- `CustomDomainName`: `expense.nuengkrub.com`
- `AcmCertificateArn`: วาง ARN จากขั้นที่ 1
- `MessagePrefixes`: กด Enter ใช้ค่าเริ่มต้น `#,.,/,+,-`

### ขั้นที่ 4: ชี้ DNS ของ `nuengkrub.com` ไปที่ CloudFront
หลัง `sam deploy` เสร็จ ให้ดูค่า `CloudFrontDomainName` ใน Outputs (เช่น `d1234abcd.cloudfront.net`) แล้วไปเพิ่ม DNS Record ในผู้ให้บริการโดเมน `nuengkrub.com` (Route 53 / Cloudflare / Registrar):
- **Type**: `CNAME`
- **Name**: `expense`
- **Target**: `<CloudFrontDomainName>` (ถ้าใช้ Cloudflare แนะนำปิด Proxy เป็น DNS Only ก่อนเพื่อให้ SSL ของ CloudFront ทำงานตรง)

### ขั้นที่ 5: อัปโหลดหน้าเว็บ Dashboard ขึ้น S3

```bash
chmod +x scripts/deploy_frontend.sh
./scripts/deploy_frontend.sh line-expense-tracker
```

### ขั้นที่ 6: ตั้งค่า Webhook ใน LINE Developers
1. เปิดแท็บ **Messaging API** ใน LINE Developers Console
2. ใส่ **Webhook URL**: `https://expense.nuengkrub.com/webhook`
3. กด **Verify** (ควรขึ้น Success) และเปิดสวิตช์ **Use webhook**
4. ลองพิมพ์ `#กาแฟ 65` ในแชท LINE บอทจะตอบยืนยัน และรายการจะปรากฏใน `https://expense.nuengkrub.com` ทันที!
