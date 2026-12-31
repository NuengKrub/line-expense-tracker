/* LINE + AWS Expense Tracker Frontend Dashboard (nuengkrub.com) */

const THAI_MONTHS = [
  "มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน",
  "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม",
];

const THAI_MONTHS_SHORT = [
  "ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.",
  "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค.",
];

const CAT_COLORS = [
  "#0f4c5c",
  "#d6453a",
  "#d9822b",
  "#2e7d6b",
  "#4c6b94",
  "#9c528b",
  "#6e8b3d",
  "#7a869a",
];

const EXPENSE_CATEGORIES = [
  "อาหาร",
  "เครื่องดื่มและขนม",
  "เดินทาง",
  "ครอบครัว",
  "บิลและที่อยู่อาศัย",
  "สุขภาพ",
  "ช้อปปิ้ง",
  "รายจ่ายทั่วไป",
];

const INCOME_CATEGORIES = [
  "เงินเดือนและรายได้",
  "เงินออมและเงินฝาก",
  "รายรับอื่นๆ",
];

const BANK_COLORS = {
  "กสิกรไทย (KBANK)": "#138f2d",
  "ไทยพาณิชย์ (SCB)": "#4e2a84",
  "กรุงไทย (KTB)": "#00a5e3",
  "กรุงเทพ (BBL)": "#1e4598",
  "กรุงศรี (BAY)": "#d49b00",
  "ทีทีบี (ttb)": "#0050f0",
  "ออมสิน (GSB)": "#d81b60",
  "ยูโอบี (UOB)": "#0b3975",
  "ธ.ก.ส. (BAAC)": "#2e7d32",
  "TrueMoney": "#f26522",
  "พร้อมเพย์ (PromptPay)": "#113f67",
  "เงินสด": "#475569",
  "ไม่ระบุธนาคาร": "#808f8a",
};

function getBankColor(bankName) {
  return BANK_COLORS[bankName] || "#0f4c5c";
}

const state = {
  ledger: localStorage.getItem("expense_ledger_id") || "",
  sig: localStorage.getItem("expense_ledger_sig") || "",
  ownerName: "",
  month: getCurrentMonthBangkok(),
  chartMode: "daily", // "daily" | "monthly"
  filterType: "",
  filterCategory: "",
  filterBank: "",
  search: "",
  summary: null,
  transactions: [],
  apiBase: localStorage.getItem("expense_api_base") || "",
  pin: localStorage.getItem("expense_dashboard_pin") || "",
};

const els = {
  ownerBadge: document.getElementById("ownerBadge"),
  privateGate: document.getElementById("privateGate"),
  privateGateMsg: document.getElementById("privateGateMsg"),
  dashboardMain: document.getElementById("dashboardMain"),
  monthLabel: document.getElementById("monthLabel"),
  prevMonthBtn: document.getElementById("prevMonthBtn"),
  nextMonthBtn: document.getElementById("nextMonthBtn"),
  lineQuickForm: document.getElementById("lineQuickForm"),
  lineQuickInput: document.getElementById("lineQuickInput"),
  botReplyBanner: document.getElementById("botReplyBanner"),
  kpiIncome: document.getElementById("kpiIncome"),
  kpiIncomeSub: document.getElementById("kpiIncomeSub"),
  kpiExpense: document.getElementById("kpiExpense"),
  kpiExpenseSub: document.getElementById("kpiExpenseSub"),
  kpiNet: document.getElementById("kpiNet"),
  kpiSavingsRate: document.getElementById("kpiSavingsRate"),
  kpiAvgDaily: document.getElementById("kpiAvgDaily"),
  kpiTxCount: document.getElementById("kpiTxCount"),
  modeDailyBtn: document.getElementById("modeDailyBtn"),
  modeMonthlyBtn: document.getElementById("modeMonthlyBtn"),
  barChartSubtitle: document.getElementById("barChartSubtitle"),
  barChartContainer: document.getElementById("barChartContainer"),
  donutChartContainer: document.getElementById("donutChartContainer"),
  categoryBreakdownList: document.getElementById("categoryBreakdownList"),
  bankBreakdownGrid: document.getElementById("bankBreakdownGrid"),
  clearBankFilterBtn: document.getElementById("clearBankFilterBtn"),
  bankFilter: document.getElementById("bankFilter"),
  categoryFilter: document.getElementById("categoryFilter"),
  searchInput: document.getElementById("searchInput"),
  txTableBody: document.getElementById("txTableBody"),
  tableCountMeta: document.getElementById("tableCountMeta"),
  exportCsvBtn: document.getElementById("exportCsvBtn"),
  addModal: document.getElementById("addModal"),
  openAddModalBtn: document.getElementById("openAddModalBtn"),
  closeAddModalBtn: document.getElementById("closeAddModalBtn"),
  cancelAddBtn: document.getElementById("cancelAddBtn"),
  manualAddForm: document.getElementById("manualAddForm"),
  addType: document.getElementById("addType"),
  addDate: document.getElementById("addDate"),
  addDesc: document.getElementById("addDesc"),
  addCategory: document.getElementById("addCategory"),
  addBank: document.getElementById("addBank"),
  addAmount: document.getElementById("addAmount"),
  settingsModal: document.getElementById("settingsModal"),
  openSettingsBtn: document.getElementById("openSettingsBtn"),
  closeSettingsBtn: document.getElementById("closeSettingsBtn"),
  cancelSettingsBtn: document.getElementById("cancelSettingsBtn"),
  settingsForm: document.getElementById("settingsForm"),
  apiBaseInput: document.getElementById("apiBaseInput"),
  pinInput: document.getElementById("pinInput"),
  settingsStatus: document.getElementById("settingsStatus"),
  chartTooltip: document.getElementById("chartTooltip"),
};

function getCurrentMonthBangkok() {
  const now = new Date();
  const utcMs = now.getTime() + now.getTimezoneOffset() * 60000;
  const bkk = new Date(utcMs + 7 * 3600000);
  const y = bkk.getFullYear();
  const m = String(bkk.getMonth() + 1).padStart(2, "0");
  return `${y}-${m}`;
}

function getTodayBangkok() {
  const now = new Date();
  const utcMs = now.getTime() + now.getTimezoneOffset() * 60000;
  const bkk = new Date(utcMs + 7 * 3600000);
  return `${bkk.getFullYear()}-${String(bkk.getMonth() + 1).padStart(2, "0")}-${String(bkk.getDate()).padStart(2, "0")}`;
}

function shiftMonth(monthStr, delta) {
  const [y, m] = monthStr.split("-").map(Number);
  const d = new Date(y, m - 1 + delta, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

function formatThaiMonth(monthStr, short = false) {
  const [y, m] = monthStr.split("-").map(Number);
  const beYear = y + 543;
  if (short) {
    return `${THAI_MONTHS_SHORT[m - 1]} ${String(beYear).slice(-2)}`;
  }
  return `${THAI_MONTHS[m - 1]} ${beYear}`;
}

function formatBaht(num, decimals = 0) {
  const n = Number(num) || 0;
  const hasFraction = Math.abs(n % 1) > 0.001;
  return n.toLocaleString("th-TH", {
    minimumFractionDigits: hasFraction ? 2 : decimals,
    maximumFractionDigits: 2,
  });
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function apiUrl(path) {
  const base = state.apiBase.replace(/\/+$/, "");
  return `${base}${path}`;
}

function showPrivateGate(message = "") {
  if (message) {
    els.privateGateMsg.textContent = message;
  }
  els.privateGate.classList.remove("hidden");
  els.dashboardMain.classList.add("hidden");
}

function hidePrivateGate() {
  els.privateGate.classList.add("hidden");
  els.dashboardMain.classList.remove("hidden");
}

async function apiFetch(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (state.pin) {
    headers["X-Api-Key"] = state.pin;
  }
  if (state.ledger) {
    headers["X-Ledger-Id"] = state.ledger;
  }
  if (state.sig) {
    headers["X-Ledger-Sig"] = state.sig;
  }
  if (options.body && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }

  // Also attach ledger & sig in query string so proxies that filter custom X-* headers still pass them
  let fullUrl = apiUrl(path);
  if (state.ledger || state.sig) {
    const sep = fullUrl.includes("?") ? "&" : "?";
    const extra = new URLSearchParams();
    if (state.ledger && !fullUrl.includes("ledger=")) extra.set("ledger", state.ledger);
    if (state.sig && !fullUrl.includes("sig=")) extra.set("sig", state.sig);
    const qs = extra.toString();
    if (qs) fullUrl += `${sep}${qs}`;
  }

  const res = await fetch(fullUrl, { ...options, headers });
  if (res.status === 401) {
    openSettingsModal("ต้องใส่ Dashboard PIN ที่ถูกต้องเพื่อเข้าถึงข้อมูล");
    throw new Error("Unauthorized");
  }
  if (res.status === 403) {
    const err = await res.json().catch(() => ({}));
    const suffix = err.reason ? ` (${err.reason})` : "";
    showPrivateGate((err.error || "") + suffix);
    throw new Error("Forbidden");
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({ error: res.statusText }));
    throw new Error(err.error || `HTTP ${res.status}`);
  }
  return res.json();
}

async function loadMyProfile() {
  const profile = await apiFetch("/api/me");
  state.ownerName = profile.display_name || "สมุดส่วนตัว";
  els.ownerBadge.textContent = `👤 ${state.ownerName}`;
}

async function refreshAll() {
  els.monthLabel.textContent = formatThaiMonth(state.month);
  try {
    await loadMyProfile();
    hidePrivateGate();
    const monthParam = encodeURIComponent(state.month);
    const [summary, txResp] = await Promise.all([
      apiFetch(`/api/summary?month=${monthParam}`),
      apiFetch(`/api/transactions?month=${monthParam}`),
    ]);
    state.summary = summary;
    state.transactions = txResp.items || [];
    renderKPIs();
    renderBarChart();
    renderDonutChart();
    renderBankBreakdown();
    populateBankFilter();
    populateCategoryFilter();
    renderTable();
  } catch (err) {
    if (err.message !== "Unauthorized" && err.message !== "Forbidden") {
      showBotBanner(`ไม่สามารถโหลดข้อมูลได้: ${err.message}`, true);
    }
  }
}

function renderKPIs() {
  const s = state.summary;
  if (!s) return;

  const incCount = state.transactions.filter((x) => x.type === "income").length;
  const expCount = state.transactions.filter((x) => x.type === "expense").length;

  els.kpiIncome.textContent = `+${formatBaht(s.total_income)} ฿`;
  els.kpiIncomeSub.textContent = `${incCount} รายการรับเข้า`;

  els.kpiExpense.textContent = `-${formatBaht(s.total_expense)} ฿`;
  els.kpiExpenseSub.textContent = `${expCount} รายการจ่ายออก`;

  const netSign = s.net_balance > 0 ? "+" : "";
  els.kpiNet.textContent = `${netSign}${formatBaht(s.net_balance)} ฿`;
  els.kpiNet.className = `kpi-value ${s.net_balance >= 0 ? "text-income" : "text-expense"}`;
  els.kpiSavingsRate.textContent = `อัตราการออม ${s.savings_rate}%`;

  els.kpiAvgDaily.textContent = `${formatBaht(s.avg_daily_expense)} ฿`;
  els.kpiTxCount.textContent = `ทั้งหมด ${s.tx_count} รายการในเดือนนี้`;
}

/* Custom Responsive SVG Bar Chart */
function renderBarChart() {
  const s = state.summary;
  if (!s) return;

  const isDaily = state.chartMode === "daily";
  els.barChartSubtitle.textContent = isDaily
    ? `แสดงยอดรายรับและรายจ่ายแยกตามวัน (${formatThaiMonth(state.month)})`
    : "แนวโน้มรายรับ-รายจ่ายย้อนหลัง 6 เดือน";

  const series = isDaily
    ? (s.by_day || []).map((d) => ({
        label: String(d.day),
        title: `วันที่ ${d.date}`,
        income: d.income,
        expense: d.expense,
      }))
    : (s.by_month || []).map((m) => ({
        label: formatThaiMonth(m.month, true),
        title: formatThaiMonth(m.month),
        income: m.income,
        expense: m.expense,
      }));

  if (!series.length) {
    els.barChartContainer.innerHTML = `<div class="empty-state">ยังไม่มีข้อมูลสำหรับแสดงกราฟในเดือนนี้</div>`;
    return;
  }

  const width = Math.max(560, series.length * 46);
  const height = 250;
  const pad = { top: 18, right: 16, bottom: 34, left: 62 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;

  const maxVal = Math.max(
    100,
    ...series.flatMap((d) => [d.income, d.expense])
  );
  // Round nice ceiling
  const magnitude = Math.pow(10, Math.floor(Math.log10(maxVal)));
  const niceMax = Math.ceil(maxVal / (magnitude / 2)) * (magnitude / 2);

  const ticks = 4;
  let gridSvg = "";
  for (let i = 0; i <= ticks; i++) {
    const val = (niceMax / ticks) * i;
    const y = pad.top + plotH - (val / niceMax) * plotH;
    gridSvg += `
      <line x1="${pad.left}" y1="${y}" x2="${width - pad.right}" y2="${y}" stroke="#e8ebe6" stroke-dasharray="${i === 0 ? "" : "3,3"}" />
      <text x="${pad.left - 8}" y="${y + 4}" text-anchor="end" fill="#808f8a" font-size="11">${val >= 1000 ? `${(val / 1000).toFixed(val % 1000 === 0 ? 0 : 1)}k` : Math.round(val)}</text>
    `;
  }

  const step = plotW / series.length;
  const barW = Math.min(18, Math.max(6, step * 0.28));
  const gap = 3;

  let barsSvg = "";
  series.forEach((d, idx) => {
    const cx = pad.left + step * idx + step / 2;
    const incH = (d.income / niceMax) * plotH;
    const expH = (d.expense / niceMax) * plotH;
    const incY = pad.top + plotH - incH;
    const expY = pad.top + plotH - expH;

    barsSvg += `
      <g class="bar-group" data-tip="${escapeHtml(`${d.title} | รับ +${formatBaht(d.income)} ฿ | จ่าย -${formatBaht(d.expense)} ฿`)}">
        <rect x="${cx - barW - gap / 2}" y="${incY}" width="${barW}" height="${Math.max(incH, d.income > 0 ? 2 : 0)}" rx="3" fill="#0d8a5f" />
        <rect x="${cx + gap / 2}" y="${expY}" width="${barW}" height="${Math.max(expH, d.expense > 0 ? 2 : 0)}" rx="3" fill="#d6453a" />
        <rect x="${cx - step / 2}" y="${pad.top}" width="${step}" height="${plotH}" fill="transparent" />
        <text x="${cx}" y="${height - 12}" text-anchor="middle" fill="#5c6a66" font-size="11">${escapeHtml(d.label)}</text>
      </g>
    `;
  });

  els.barChartContainer.innerHTML = `
    <svg viewBox="0 0 ${width} ${height}" role="img" aria-label="กราฟแท่งรายรับและรายจ่าย">
      ${gridSvg}
      ${barsSvg}
    </svg>
  `;

  bindTooltips(els.barChartContainer);
}

/* Custom Interactive SVG Donut Chart */
function renderDonutChart() {
  const cats = state.summary?.expense_categories || [];
  const total = state.summary?.total_expense || 0;

  if (!cats.length || total <= 0) {
    els.donutChartContainer.innerHTML = `
      <svg viewBox="0 0 180 180">
        <circle cx="90" cy="90" r="64" fill="none" stroke="#ebeeea" stroke-width="22" />
        <text x="90" y="94" text-anchor="middle" fill="#808f8a" font-size="13">ไม่มีรายจ่าย</text>
      </svg>
    `;
    els.categoryBreakdownList.innerHTML = `<li class="empty-state" style="padding:12px">ยังไม่มีรายจ่ายในเดือนนี้</li>`;
    return;
  }

  const r = 64;
  const circ = 2 * Math.PI * r;
  let offset = 0;

  const segments = cats
    .map((c, idx) => {
      const color = CAT_COLORS[idx % CAT_COLORS.length];
      const frac = c.total / total;
      const dash = frac * circ;
      const seg = `
        <circle
          cx="90" cy="90" r="${r}"
          fill="none"
          stroke="${color}"
          stroke-width="${state.filterCategory === c.category ? 26 : 22}"
          stroke-dasharray="${dash} ${circ - dash}"
          stroke-dashoffset="${-offset}"
          transform="rotate(-90 90 90)"
          style="cursor:pointer; transition: stroke-width 0.15s ease;"
          data-cat="${escapeHtml(c.category)}"
          data-tip="${escapeHtml(`${c.category}: ${formatBaht(c.total)} ฿ (${c.pct}%)`)}"
        />
      `;
      offset += dash;
      return seg;
    })
    .join("");

  els.donutChartContainer.innerHTML = `
    <svg viewBox="0 0 180 180" role="img" aria-label="สัดส่วนรายจ่ายตามหมวดหมู่">
      ${segments}
      <text x="90" y="84" text-anchor="middle" fill="#808f8a" font-size="11">รายจ่ายรวม</text>
      <text x="90" y="105" text-anchor="middle" fill="#18211f" font-size="15" font-weight="700">${formatBaht(total)} ฿</text>
    </svg>
  `;

  els.donutChartContainer.querySelectorAll("circle[data-cat]").forEach((circle) => {
    circle.addEventListener("click", () => toggleCategoryFilter(circle.dataset.cat));
  });
  bindTooltips(els.donutChartContainer);

  els.categoryBreakdownList.innerHTML = cats
    .map((c, idx) => {
      const color = CAT_COLORS[idx % CAT_COLORS.length];
      const active = state.filterCategory === c.category ? "active" : "";
      return `
        <li class="cat-item ${active}" data-cat="${escapeHtml(c.category)}">
          <span class="cat-left">
            <span class="cat-swatch" style="background:${color}"></span>
            <span class="cat-name">${escapeHtml(c.category)}</span>
          </span>
          <span class="cat-right">
            ${formatBaht(c.total)} ฿<span class="cat-pct">${c.pct}%</span>
          </span>
        </li>
      `;
    })
    .join("");

  els.categoryBreakdownList.querySelectorAll(".cat-item").forEach((li) => {
    li.addEventListener("click", () => toggleCategoryFilter(li.dataset.cat));
  });
}

function renderBankBreakdown() {
  const banks = state.summary?.expense_by_bank || [];
  els.clearBankFilterBtn.classList.toggle("hidden", !state.filterBank);

  if (!banks.length) {
    els.bankBreakdownGrid.innerHTML = `<div class="empty-state" style="padding:18px;grid-column:1/-1">ยังไม่มีรายจ่ายแยกตามธนาคารในเดือนนี้ — ลองส่งรูปสลิปเข้าแชท LINE หรือพิมพ์ <strong>ค่ากาแฟ 75 kbank</strong></div>`;
    return;
  }

  els.bankBreakdownGrid.innerHTML = banks
    .map((b) => {
      const color = getBankColor(b.bank);
      const active = state.filterBank === b.bank ? "active" : "";
      return `
        <div class="bank-tile ${active}" data-bank="${escapeHtml(b.bank)}" role="button" tabindex="0">
          <div class="bank-tile-head">
            <span class="bank-label">
              <span class="bank-dot" style="background:${color}"></span>
              <span>${escapeHtml(b.bank)}</span>
            </span>
          </div>
          <div class="bank-amt">-${formatBaht(b.total)} ฿</div>
          <div class="bank-bar-track">
            <div class="bank-bar-fill" style="width:${Math.max(b.pct, 3)}%; background:${color}"></div>
          </div>
          <div class="bank-meta">
            <span>${b.count} รายการ</span>
            <span>${b.pct}%</span>
          </div>
        </div>
      `;
    })
    .join("");

  els.bankBreakdownGrid.querySelectorAll(".bank-tile").forEach((tile) => {
    tile.addEventListener("click", () => toggleBankFilter(tile.dataset.bank));
  });
}

function toggleBankFilter(bank) {
  state.filterBank = state.filterBank === bank ? "" : bank;
  els.bankFilter.value = state.filterBank;
  renderBankBreakdown();
  renderTable();
}

function populateBankFilter() {
  const uniqueBanks = [
    ...new Set(
      state.transactions.map((t) => (t.bank || "").trim() || "ไม่ระบุธนาคาร")
    ),
  ];
  const current = state.filterBank;
  els.bankFilter.innerHTML =
    `<option value="">ทุกธนาคาร</option>` +
    uniqueBanks.map((b) => `<option value="${escapeHtml(b)}">${escapeHtml(b)}</option>`).join("");
  if (uniqueBanks.includes(current)) {
    els.bankFilter.value = current;
  } else {
    state.filterBank = "";
  }
}

function toggleCategoryFilter(cat) {
  state.filterCategory = state.filterCategory === cat ? "" : cat;
  els.categoryFilter.value = state.filterCategory;
  renderDonutChart();
  renderTable();
}

function populateCategoryFilter() {
  const uniqueCats = [...new Set(state.transactions.map((t) => t.category))];
  const current = state.filterCategory;
  els.categoryFilter.innerHTML = `<option value="">ทุกหมวดหมู่</option>` +
    uniqueCats.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join("");
  if (uniqueCats.includes(current)) {
    els.categoryFilter.value = current;
  } else {
    state.filterCategory = "";
  }
}

function renderTable() {
  const q = state.search.trim().toLowerCase();
  const filtered = state.transactions.filter((tx) => {
    if (state.filterType && tx.type !== state.filterType) return false;
    if (state.filterCategory && tx.category !== state.filterCategory) return false;
    if (state.filterBank) {
      const txBank = (tx.bank || "").trim() || "ไม่ระบุธนาคาร";
      if (txBank !== state.filterBank) return false;
    }
    if (q) {
      const hay = `${tx.description} ${tx.category} ${tx.bank || ""} ${tx.raw_text}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const sumNet = filtered.reduce(
    (acc, tx) => acc + (tx.type === "income" ? tx.amount : -tx.amount),
    0
  );
  els.tableCountMeta.textContent = `แสดง ${filtered.length} จาก ${state.transactions.length} รายการ · สุทธิตามตัวกรอง ${sumNet >= 0 ? "+" : ""}${formatBaht(sumNet)} ฿`;

  if (!filtered.length) {
    els.txTableBody.innerHTML = `
      <tr>
        <td colspan="7" class="empty-state">ไม่พบรายการที่ตรงกับเงื่อนไข — ลองส่งรูปสลิปใน LINE หรือพิมพ์ <strong>ค่ากาแฟ 75 kbank</strong></td>
      </tr>
    `;
    return;
  }

  els.txTableBody.innerHTML = filtered
    .map((tx) => {
      const isInc = tx.type === "income";
      const timePart = (tx.created_at || "").slice(11, 16);
      const bankName = (tx.bank || "").trim();
      const bankCell = bankName
        ? `<span class="bank-pill"><span class="bank-dot" style="background:${getBankColor(bankName)}"></span>${escapeHtml(bankName)}</span>`
        : `<span style="color:var(--text-soft)">—</span>`;
      return `
        <tr>
          <td>
            <div class="date-main">${escapeHtml(tx.tx_date)}</div>
            <div class="date-time">${escapeHtml(timePart)} น.</div>
          </td>
          <td>
            <div class="desc-main">${escapeHtml(tx.description)}</div>
            ${tx.raw_text ? `<div class="desc-raw">${escapeHtml(tx.raw_text)}</div>` : ""}
          </td>
          <td>${bankCell}</td>
          <td><span class="badge badge-cat">${escapeHtml(tx.category)}</span></td>
          <td>
            <span class="badge ${isInc ? "badge-income" : "badge-expense"}">
              ${isInc ? "รายรับ" : "รายจ่าย"}
            </span>
          </td>
          <td class="col-amount ${isInc ? "text-income" : "text-expense"}">
            ${isInc ? "+" : "-"}${formatBaht(tx.amount, 2)}
          </td>
          <td class="col-action">
            <button type="button" class="del-btn" data-sk="${escapeHtml(tx.sk)}" title="ลบรายการ">ลบ</button>
          </td>
        </tr>
      `;
    })
    .join("");

  els.txTableBody.querySelectorAll(".del-btn").forEach((btn) => {
    btn.addEventListener("click", () => handleDelete(btn.dataset.sk));
  });
}

function bindTooltips(container) {
  container.querySelectorAll("[data-tip]").forEach((el) => {
    el.addEventListener("mousemove", (e) => {
      els.chartTooltip.textContent = el.dataset.tip;
      els.chartTooltip.classList.remove("hidden");
      els.chartTooltip.style.left = `${Math.min(e.clientX + 12, window.innerWidth - 240)}px`;
      els.chartTooltip.style.top = `${Math.max(e.clientY - 38, 8)}px`;
    });
    el.addEventListener("mouseleave", () => {
      els.chartTooltip.classList.add("hidden");
    });
  });
}

function showBotBanner(message, isError = false) {
  els.botReplyBanner.textContent = message;
  els.botReplyBanner.classList.toggle("reply-error", isError);
  els.botReplyBanner.classList.remove("hidden");
}

async function handleLineQuickSubmit(e) {
  e.preventDefault();
  const msg = els.lineQuickInput.value.trim();
  if (!msg) return;

  try {
    const res = await apiFetch("/api/transactions", {
      method: "POST",
      body: JSON.stringify({ message: msg, ledger: state.ledger || "default" }),
    });
    if (res.action === "ignored") {
      showBotBanner(`ข้อความ "${msg}" ถูกข้าม (ลองพิมพ์รายการตามด้วยจำนวนเงิน เช่น ค่าขนม 50 หรือ เงินเดือน 45000)`, true);
      return;
    }
    els.lineQuickInput.value = "";
    showBotBanner(res.reply || "ดำเนินการเรียบร้อย", false);
    if (res.action === "recorded" && res.transaction?.month && res.transaction.month !== state.month) {
      state.month = res.transaction.month;
    }
    await refreshAll();
  } catch (err) {
    if (err.message !== "Unauthorized") {
      showBotBanner(`บันทึกไม่สำเร็จ: ${err.message}`, true);
    }
  }
}

async function handleDelete(sk) {
  if (!confirm("ต้องการลบรายการนี้ใช่ไหมครับ?")) return;
  try {
    const ledgerParam = encodeURIComponent(state.ledger || "default");
    await apiFetch(`/api/transactions?ledger=${ledgerParam}&sk=${encodeURIComponent(sk)}`, { method: "DELETE" });
    await refreshAll();
  } catch (err) {
    if (err.message !== "Unauthorized") {
      showBotBanner(`ลบไม่สำเร็จ: ${err.message}`, true);
    }
  }
}

function syncAddCategories() {
  const list = els.addType.value === "income" ? INCOME_CATEGORIES : EXPENSE_CATEGORIES;
  els.addCategory.innerHTML = list.map((c) => `<option value="${c}">${c}</option>`).join("");
}

function openAddModal() {
  els.addDate.value = getTodayBangkok();
  els.addDesc.value = "";
  els.addBank.value = "";
  els.addAmount.value = "";
  syncAddCategories();
  els.addModal.classList.remove("hidden");
  els.addDesc.focus();
}

function closeAddModal() {
  els.addModal.classList.add("hidden");
}

function openSettingsModal(statusText = "") {
  els.apiBaseInput.value = state.apiBase;
  els.pinInput.value = state.pin;
  els.settingsStatus.textContent = statusText;
  els.settingsModal.classList.remove("hidden");
}

function closeSettingsModal() {
  els.settingsModal.classList.add("hidden");
}

async function handleManualAdd(e) {
  e.preventDefault();
  try {
    const payload = {
      ledger: state.ledger || "default",
      type: els.addType.value,
      tx_date: els.addDate.value,
      description: els.addDesc.value.trim(),
      category: els.addCategory.value,
      bank: els.addBank.value,
      amount: Number(els.addAmount.value),
    };
    const res = await apiFetch("/api/transactions", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    closeAddModal();
    if (res.transaction?.month) {
      state.month = res.transaction.month;
    }
    showBotBanner(`✅ เพิ่มรายการ "${payload.description}" จำนวน ${formatBaht(payload.amount, 2)} บาท เรียบร้อย`, false);
    await refreshAll();
  } catch (err) {
    if (err.message !== "Unauthorized") {
      alert(`เพิ่มรายการไม่สำเร็จ: ${err.message}`);
    }
  }
}

function handleExportCsv() {
  const params = new URLSearchParams({ month: state.month });
  if (state.ledger) params.set("ledger", state.ledger);
  if (state.sig) params.set("sig", state.sig);
  if (state.pin) params.set("token", state.pin);
  window.location.href = apiUrl(`/api/export?${params.toString()}`);
}

function initEvents() {
  els.prevMonthBtn.addEventListener("click", () => {
    state.month = shiftMonth(state.month, -1);
    refreshAll();
  });
  els.nextMonthBtn.addEventListener("click", () => {
    state.month = shiftMonth(state.month, 1);
    refreshAll();
  });

  els.lineQuickForm.addEventListener("submit", handleLineQuickSubmit);

  document.querySelectorAll(".chip[data-sample]").forEach((btn) => {
    btn.addEventListener("click", () => {
      els.lineQuickInput.value = btn.dataset.sample;
      els.lineQuickInput.focus();
    });
  });

  els.modeDailyBtn.addEventListener("click", () => {
    state.chartMode = "daily";
    els.modeDailyBtn.classList.add("active");
    els.modeMonthlyBtn.classList.remove("active");
    renderBarChart();
  });

  els.modeMonthlyBtn.addEventListener("click", () => {
    state.chartMode = "monthly";
    els.modeMonthlyBtn.classList.add("active");
    els.modeDailyBtn.classList.remove("active");
    renderBarChart();
  });

  document.querySelectorAll("[data-filter-type]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-filter-type]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.filterType = btn.dataset.filterType;
      renderTable();
    });
  });

  els.bankFilter.addEventListener("change", () => {
    state.filterBank = els.bankFilter.value;
    renderBankBreakdown();
    renderTable();
  });

  els.clearBankFilterBtn.addEventListener("click", () => {
    state.filterBank = "";
    els.bankFilter.value = "";
    renderBankBreakdown();
    renderTable();
  });

  els.categoryFilter.addEventListener("change", () => {
    state.filterCategory = els.categoryFilter.value;
    renderDonutChart();
    renderTable();
  });

  els.searchInput.addEventListener("input", () => {
    state.search = els.searchInput.value;
    renderTable();
  });

  els.exportCsvBtn.addEventListener("click", handleExportCsv);

  els.openAddModalBtn.addEventListener("click", openAddModal);
  els.closeAddModalBtn.addEventListener("click", closeAddModal);
  els.cancelAddBtn.addEventListener("click", closeAddModal);
  els.addType.addEventListener("change", syncAddCategories);
  els.manualAddForm.addEventListener("submit", handleManualAdd);

  els.openSettingsBtn.addEventListener("click", () => openSettingsModal());
  els.closeSettingsBtn.addEventListener("click", closeSettingsModal);
  els.cancelSettingsBtn.addEventListener("click", closeSettingsModal);
  els.settingsForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    state.apiBase = els.apiBaseInput.value.trim();
    state.pin = els.pinInput.value.trim();
    localStorage.setItem("expense_api_base", state.apiBase);
    localStorage.setItem("expense_dashboard_pin", state.pin);
    closeSettingsModal();
    await refreshAll();
  });

  // Capture personal signed credentials (?ledger=...&sig=...) from LINE bot link
  const urlParams = new URLSearchParams(window.location.search);
  if (urlParams.get("token")) {
    state.pin = urlParams.get("token");
    localStorage.setItem("expense_dashboard_pin", state.pin);
  }
  if (urlParams.get("ledger")) {
    state.ledger = urlParams.get("ledger");
    localStorage.setItem("expense_ledger_id", state.ledger);
  }
  if (urlParams.get("sig")) {
    state.sig = urlParams.get("sig");
    localStorage.setItem("expense_ledger_sig", state.sig);
  }
}

initEvents();
refreshAll();
