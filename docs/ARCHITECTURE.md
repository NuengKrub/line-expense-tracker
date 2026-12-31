# สรุปการทำงานและไดอะแกรมระบบ บันทึกรายรับ-รายจ่าย (LINE + AWS)

เอกสารนี้สรุปภาพรวมการทำงานทั้งหมดของระบบ **N-save (`expense.nuengkrub.com`)** ตั้งแต่สถาปัตยกรรมบน AWS, ลำดับการทำงานของ LINE Bot และสลิปธนาคาร, ระบบความปลอดภัยเฉพาะบุคคล, โครงสร้างฐานข้อมูล ไปจนถึงขั้นตอนการอัปเดตขึ้นระบบจริง

---

## 1. ภาพรวมสถาปัตยกรรมระบบ (System Architecture)

ระบบทั้งหมดทำงานแบบ **Serverless บน AWS (`ap-south-1` Mumbai)** ใช้ Python 3.13 (ARM64) ไม่มีเซิร์ฟเวอร์เปิดค้างไว้ จึงประหยัดค่าใช้จ่ายและรองรับการใช้งานพร้อมกันได้หลายคนโดยแยกข้อมูลชัดเจน

```mermaid
flowchart TB
    subgraph Client["ฝั่งผู้ใช้งาน (iPhone / Tablet / PC)"]
        LINE["LINE App (แชท 1-1 หรือแชทกลุ่ม)"]
        WEB["เว็บเบราว์เซอร์ (https://expense.nuengkrub.com)"]
    end

    subgraph Edge["โดเมนและ CDN"]
        CFDNS["Cloudflare DNS (CNAME)"]
        CF["Amazon CloudFront + SSL (ACM)"]
    end

    subgraph AWS["AWS Cloud (Region: ap-south-1)"]
        S3["Amazon S3 (Private Frontend: index.html, app.js, styles.css)"]
        APIGW["API Gateway HTTP API"]
        L_HOOK["Lambda: LineWebhookFunction (Python 3.13)"]
        L_API["Lambda: DashboardApiFunction (Python 3.13)"]
        DDB[("Amazon DynamoDB: TransactionsTable")]
        SSM["AWS SSM Parameter Store (/line-expense-tracker/*)"]
    end

    subgraph External["บริการภายนอก"]
        LINE_API["LINE Messaging API (Reply / Get Image / Profile)"]
        GEMINI["Google Gemini Vision API (gemini-3.5-flash-lite)"]
    end

    LINE -->|"Webhook POST /webhook"| LINE_API
    LINE_API --> CFDNS
    WEB -->|"HTTPS GET / และ /api/*"| CFDNS
    CFDNS --> CF

    CF -->|"ไฟล์หน้าเว็บ (/*)"| S3
    CF -->|"/webhook"| APIGW
    CF -->|"/api/*"| APIGW

    APIGW -->|"POST /webhook"| L_HOOK
    APIGW -->|"ANY /api/{proxy+}"| L_API

    L_HOOK --> DDB
    L_API --> DDB
    L_HOOK --> SSM
    L_API --> SSM
    L_HOOK <-->|"โหลดรูปสลิป & ตอบกลับ"| LINE_API
    L_HOOK <-->|"อ่านข้อมูลสลิป OCR"| GEMINI
```

> [!NOTE]
> **ความลับทั้งหมด (Secrets)** เช่น `LINE_CHANNEL_SECRET`, `LINE_CHANNEL_ACCESS_TOKEN`, `DASHBOARD_PIN`, `DASHBOARD_URL`, และ `GEMINI_API_KEY` ถูกเก็บไว้ใน **AWS SSM Parameter Store** และ Lambda จะดึงมาแคชไว้ใช้งานเองอัตโนมัติ (ดูโค้ดที่ [`backend/src/config.py`](../backend/src/config.py))

---

## 2. Flow การทำงานฝั่ง LINE Bot (ข้อความ & สลิปธนาคาร)

เมื่อผู้ใช้ส่งข้อความหรือรูปภาพเข้ามาในแชท LINE ระบบจะแยกเส้นทางประมวลผลดังนี้:

```mermaid
flowchart TD
    START(["ผู้ใช้ส่งข้อความหรือรูปใน LINE"]) --> VERIFY["ตรวจลายเซ็น X-Line-Signature"]
    VERIFY --> LEDGER["ระบุสมุดบัญชี: แชท 1-1 ใช้ userId / กลุ่มใช้ groupId"]
    LEDGER --> TYPE{"ประเภทข้อความ?"}

    %% เส้นทางข้อความ
    TYPE -->|"ข้อความ (Text)"| CHATMODE{"เป็นแชทกลุ่ม?"}
    CHATMODE -->|"ใช่ (Group)"| PREFIX{"ขึ้นต้นด้วย #, ., /, +, - ?"}
    PREFIX -->|"ไม่ใช่"| IGNORE1(["ข้ามข้อความคุยเล่นทั่วไป"])
    PREFIX -->|"ใช่"| PARSE
    CHATMODE -->|"ไม่ (1-1)"| PARSE["วิเคราะห์ข้อความ (parser.py)"]

    PARSE --> KIND{"ชนิดข้อความ?"}
    KIND -->|"คำสั่งลัด"| CMD["สรุปวันนี้ / รายวัน / สรุปเดือน / สรุปธนาคาร / สรุปปี / ลบล่าสุด / เปิดกราฟ"]
    KIND -->|"1 บรรทัด หรือ หลายบรรทัด"| RULES["ตรวจกฎคำศัพท์ของ User + คำสำคัญธนาคาร (kbank, scb ฯลฯ)"]
    RULES --> SAVE_TXT["บันทึกลง DynamoDB"]
    SAVE_TXT --> BUDGET["คำนวณงบประมาณเดือนนี้ (เตือนที่ 80% และ 100%)"]
    BUDGET --> REPLY["ตอบกลับ LINE พร้อมอีโมจิ + ปุ่มลัด Quick Reply"]
    CMD --> REPLY

    %% เส้นทางรูปสลิป
    TYPE -->|"รูปภาพ (Image)"| DL["ดาวน์โหลดรูปจาก LINE Content API"]
    DL --> OCR["ส่งรูปให้ Gemini Vision API อ่านสลิป (slip_reader.py)"]
    OCR --> ISSLIP{"ใช่สลิปโอนเงินหรือไม่?"}
    ISSLIP -->|"ไม่ใช่"| NOTSLIP["แจ้งว่าไม่ใช่สลิป (ถ้าอยู่ในกลุ่มจะข้ามเงียบๆ)"]
    ISSLIP -->|"ใช่"| DEDUP{"ตรวจ Ref ID ใน DynamoDB ซ้ำไหม?"}
    DEDUP -->|"ซ้ำ"| DUPMSG["แจ้งเตือนว่าสลิปนี้บันทึกไปแล้ว"]
    DEDUP -->|"ไม่ซ้ำ"| SAVE_SLIP["บันทึกยอด + ธนาคาร + วันที่สลิป + Ref ID"]
    SAVE_SLIP --> BUDGET
```

### จุดเด่นของ Flow ฝั่ง LINE
- **พิมพ์หลายบรรทัดในครั้งเดียวได้**: เช่นส่ง 3 บรรทัดพร้อมกัน บอทจะบันทึกให้ครบทุกรายการและสรุปรวมให้ในข้อความเดียว ([`backend/src/webhook_handler.py`](../backend/src/webhook_handler.py))
- **รองรับชื่อธนาคารในข้อความ**: พิมพ์ต่อท้าย เช่น `กาแฟ 75 kbank` หรือ `ค่าทางด่วน 50 scb` ระบบจะแท็กธนาคารให้อัตโนมัติ ([`backend/src/parser.py`](../backend/src/parser.py))
- **กันบันทึกสลิปซ้ำแบบ `O(1)`**: ใช้เลขที่อ้างอิงสลิป (`REF#<ref_id>`) เช็กก่อนบันทึกทุกครั้ง และถ้ากด `ลบล่าสุด` ระบบจะปลดล็อก Ref ID นั้นให้ส่งใหม่ได้ด้วย ([`backend/src/db.py`](../backend/src/db.py))

---

## 3. Flow ความเป็นส่วนตัวและการยืนยันตัวตนหน้า Dashboard

เพื่อไม่ให้ผู้ใช้คนอื่นแอบดูข้อมูลกันได้ ระบบใช้ **ลิงก์ส่วนตัวที่เซ็นด้วย HMAC-SHA256** และล็อกการเข้าถึงเฉพาะสมุดของเจ้าของลิงก์เท่านั้น:

```mermaid
sequenceDiagram
    actor User as ผู้ใช้ (LINE)
    participant Bot as LineWebhookFunction
    participant Browser as เว็บ Dashboard (app.js)
    participant API as DashboardApiFunction
    participant DB as DynamoDB

    User->>Bot: พิมพ์ "เปิดกราฟ" หรือกดปุ่ม Quick Reply
    Bot->>Bot: สร้างลายเซ็น sig = HMAC-SHA256(ledger_id, secret)
    Bot-->>User: ส่งลิงก์ส่วนตัว https://expense.nuengkrub.com/?ledger=...&sig=...

    User->>Browser: แตะเปิดลิงก์
    Browser->>Browser: จำค่า ledger และ sig ลง localStorage
    Browser->>API: GET /api/me + /api/summary (ส่งทั้ง Header และ Query)
    API->>API: ตรวจ Dashboard PIN (ถ้าตั้งไว้) + ตรวจ sig ด้วย compare_digest

    alt ลายเซ็นไม่ถูกต้อง หรือไม่มีสิทธิ์
        API-->>Browser: 403 Forbidden (LEDGER_SIG_REQUIRED)
        Browser-->>User: แสดงหน้าล็อกส่วนตัว ให้เปิดจากแชท LINE ของตัวเอง
    else ผ่านการตรวจสอบ
        API->>DB: Query เฉพาะ PK = LEDGER#<ledger_id>
        DB-->>API: ส่งคืนเฉพาะข้อมูลของเจ้าของลิงก์
        API-->>Browser: 200 OK (JSON ข้อมูลสรุป + รายการ)
        Browser-->>User: แสดงตารางและกราฟส่วนตัว
    end
```

---

## 4. Flow การใช้งานหน้าเว็บ Dashboard (เจาะดู 3 ระดับ)

หน้าเว็บ ([`frontend/index.html`](../frontend/index.html), [`frontend/app.js`](../frontend/app.js)) ออกแบบให้สลับดูและเจาะลึกได้ตั้งแต่ภาพรวมทั้งปีลงมาจนถึงรายการรายวัน:

```mermaid
flowchart LR
    YEAR["มุมมอง รายปี (/api/yearly)"] -->|"แตะแท่งเดือน หรือ แถวเดือน"| MONTH["มุมมอง รายเดือน (/api/summary + /api/transactions)"]
    MONTH -->|"แตะแท่งวันในกราฟ หรือ วันที่ในตาราง"| DAY["มุมมอง รายวัน (/api/daily)"]
    DAY -->|"กด ดูภาพรวมทั้งเดือน"| MONTH

    subgraph Actions["เครื่องมือจัดการที่ใช้ได้จากทุกมุมมอง"]
        ADD["เพิ่ม / แก้ไข / ลบ รายการ"]
        PREFS["ตั้งค่างบประมาณ + หมวดหมู่และกฎคำศัพท์เอง"]
        CSV["Export CSV (รายวัน / รายเดือน / รายปี)"]
    end

    DAY -.-> Actions
    MONTH -.-> Actions
    YEAR -.-> Actions
```

### รายการ REST API ทั้งหมด ([`backend/src/api_handler.py`](../backend/src/api_handler.py))

| Method | Endpoint | หน้าที่ |
| :--- | :--- | :--- |
| `GET` | `/api/health` | ตรวจสถานะระบบและโหมด PIN |
| `GET` | `/api/me` | ดึงชื่อเจ้าของสมุดบัญชีปัจจุบัน |
| `GET` / `PUT` | `/api/settings` | อ่านและบันทึกงบประมาณรายเดือน, หมวดหมู่เอง, และกฎจับคำศัพท์ |
| `GET` | `/api/daily?date=YYYY-MM-DD` | สรุปยอด หมวดหมู่ ธนาคาร และรายการทั้งหมดของวันที่เลือก |
| `GET` | `/api/summary?month=YYYY-MM` | สรุป KPIs, กราฟรายวัน, แนวโน้ม 6 เดือน, แยกธนาคาร, สถานะงบ |
| `GET` | `/api/yearly?year=YYYY` | สรุปภาพรวมทั้งปี 12 เดือน, หมวดหมู่สูงสุด, และยอดแยกธนาคารทั้งปี |
| `GET` / `POST` / `PUT` / `DELETE` | `/api/transactions` | ค้นหา/กรองรายการ, เพิ่มรายการ (ทั้งฟอร์มและพิมพ์แบบ LINE), แก้ไข, ลบ |
| `GET` | `/api/export` | ส่งออกไฟล์ CSV (UTF-8 BOM เปิดใน Excel ภาษาไทยไม่เพี้ยน) รองรับ `date`, `month`, `year` |

---

## 5. โครงสร้างฐานข้อมูล DynamoDB (Single-Table Design)

ใช้ตารางเดียวคือ `TransactionsTable` (โหมด `PAY_PER_REQUEST` จ่ายตามการใช้งานจริง) แยกข้อมูลแต่ละประเภทด้วย Partition Key (`pk`) และ Sort Key (`sk`):

| ประเภทข้อมูล | Partition Key (`pk`) | Sort Key (`sk`) | คำอธิบาย |
| :--- | :--- | :--- | :--- |
| **รายการรายรับ-รายจ่าย** | `LEDGER#<userId หรือ groupId>` | `TX#<ISO_TIMESTAMP>#<tx_id>` | ทำให้ Query รายวัน (`TX#2026-12-30`), รายเดือน (`TX#2026-12`), รายปี (`between`) ได้รวดเร็วมาก |
| **กันสลิปซ้ำ** | `LEDGER#<userId หรือ groupId>` | `REF#<slip_ref_id>` | เช็กสลิปซ้ำได้ทันทีใน 1 query |
| **ตั้งค่าส่วนตัว** | `LEDGER#<userId หรือ groupId>` | `SETTINGS` | เก็บงบประมาณ, หมวดหมู่ที่สร้างเอง, กฎคำศัพท์ (JSON) |
| **ข้อมูลโปรไฟล์สมุด** | `META#LEDGERS` | `LEDGER#<ledger_id>` | เก็บชื่อแสดงผล (Display Name) และเวลาอัปเดตล่าสุด |

---

## 6. Flow การอัปเดตโค้ดขึ้น AWS (CI/CD แบบคำสั่งเดียวบนมือถือ)

ทุกครั้งที่มีการเพิ่มฟีเจอร์หรือแก้ไขโค้ด การ Deploy จะผ่าน Flow นี้โดยไม่ต้องกรอกรหัสลับใหม่เลย:

```mermaid
flowchart LR
    DEV["แก้ไขโค้ด + รัน Unit Tests (15 เคส)"] -->|"git push"| GH["GitHub: NuengKrub/line-expense-tracker"]
    GH -->|"./scripts/update.sh ใน AWS CloudShell"| PULL["git pull + sam build (Python 3.13)"]
    PULL --> DEPLOY["sam deploy (อัปเดต Lambda + API Gateway + DynamoDB)"]
    DEPLOY --> S3SYNC["deploy_frontend.sh (Sync frontend/ ขึ้น S3)"]
    S3SYNC --> INVAL["CloudFront Invalidation (ล้างแคชให้เห็นหน้าใหม่ทันที)"]
    INVAL --> LIVE(["ใช้งานจริงที่ https://expense.nuengkrub.com & LINE N-save"])
```

- สคริปต์และไฟล์สำคัญ:
  - [`template.yaml`](../template.yaml) — AWS SAM Infrastructure as Code
  - [`scripts/update.sh`](../scripts/update.sh) — อัปเดตทั้ง Backend + Frontend ในคำสั่งเดียว
  - [`scripts/deploy_frontend.sh`](../scripts/deploy_frontend.sh) — Sync หน้าเว็บขึ้น S3 + ล้างแคช CloudFront
  - [`scripts/save_secrets.sh`](../scripts/save_secrets.sh) — บันทึกค่าลับลง AWS SSM Parameter Store
