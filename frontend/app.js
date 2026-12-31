/* LINE + AWS Expense Tracker Frontend Dashboard (expense.nuengkrub.com) */

const THAI_MONTHS = [
  "มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน",
  "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม",
];

const THAI_MONTHS_SHORT = [
  "ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.",
  "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค.",
];

const THAI_WEEKDAYS_SHORT = ["อา.", "จ.", "อ.", "พ.", "พฤ.", "ศ.", "ส."];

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

const DEFAULT_EXPENSE_CATEGORIES = [
  "อาหาร",
  "เครื่องดื่มและขนม",
  "เดินทาง",
  "ครอบครัว",
  "บิลและที่อยู่อาศัย",
  "สุขภาพ",
  "ช้อปปิ้ง",
  "รายจ่ายทั่วไป",
];

const DEFAULT_INCOME_CATEGORIES = [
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

function defaultSettings() {
  return {
    budgets: { monthly_total: 0, categories: {} },
    custom_categories: [],
    custom_rules: [],
    notifications: { daily_summary: true, monthly_summary: true },
  };
}

const state = {
  ledger: localStorage.getItem("expense_ledger_id") || "",
  sig: localStorage.getItem("expense_ledger_sig") || "",
  ownerName: "",
  view: "monthly", // "daily" | "monthly" | "yearly"
  date: getTodayBangkok(),
  month: getCurrentMonthBangkok(),
  year: getCurrentMonthBangkok().slice(0, 4),
  chartMode: "daily", // "daily" | "monthly"
  filterType: "",
  filterCategory: "",
  filterBank: "",
  search: "",
  daily: null,
  summary: null,
  yearly: null,
  transactions: [],
  settings: defaultSettings(),
  draftSettings: defaultSettings(),
  apiBase: localStorage.getItem("expense_api_base") || "",
  pin: localStorage.getItem("expense_dashboard_pin") || "",
};

const els = {
  ownerBadge: document.getElementById("ownerBadge"),
  privateGate: document.getElementById("privateGate"),
  privateGateMsg: document.getElementById("privateGateMsg"),
  dailyMain: document.getElementById("dailyMain"),
  dashboardMain: document.getElementById("dashboardMain"),
  yearlyMain: document.getElementById("yearlyMain"),
  viewDailyBtn: document.getElementById("viewDailyBtn"),
  viewMonthlyBtn: document.getElementById("viewMonthlyBtn"),
  viewYearlyBtn: document.getElementById("viewYearlyBtn"),
  dayPickerWrap: document.getElementById("dayPickerWrap"),
  monthPickerWrap: document.getElementById("monthPickerWrap"),
  yearPickerWrap: document.getElementById("yearPickerWrap"),
  dayLabel: document.getElementById("dayLabel"),
  prevDayBtn: document.getElementById("prevDayBtn"),
  nextDayBtn: document.getElementById("nextDayBtn"),
  monthLabel: document.getElementById("monthLabel"),
  prevMonthBtn: document.getElementById("prevMonthBtn"),
  nextMonthBtn: document.getElementById("nextMonthBtn"),
  yearLabel: document.getElementById("yearLabel"),
  prevYearBtn: document.getElementById("prevYearBtn"),
  nextYearBtn: document.getElementById("nextYearBtn"),
  // Daily view
  dailyTodayBtn: document.getElementById("dailyTodayBtn"),
  dailyYesterdayBtn: document.getElementById("dailyYesterdayBtn"),
  dailyDateInput: document.getElementById("dailyDateInput"),
  dailyQuickAddBtn: document.getElementById("dailyQuickAddBtn"),
  exportDailyCsvBtn: document.getElementById("exportDailyCsvBtn"),
  dailyReplyBanner: document.getElementById("dailyReplyBanner"),
  dKpiIncome: document.getElementById("dKpiIncome"),
  dKpiIncomeSub: document.getElementById("dKpiIncomeSub"),
  dKpiExpense: document.getElementById("dKpiExpense"),
  dKpiExpenseSub: document.getElementById("dKpiExpenseSub"),
  dKpiNet: document.getElementById("dKpiNet"),
  dKpiNetSub: document.getElementById("dKpiNetSub"),
  dKpiCount: document.getElementById("dKpiCount"),
  dKpiDateSub: document.getElementById("dKpiDateSub"),
  dailyDonutChart: document.getElementById("dailyDonutChart"),
  dailyCatList: document.getElementById("dailyCatList"),
  dailyBankGrid: document.getElementById("dailyBankGrid"),
  dailyTableTitle: document.getElementById("dailyTableTitle"),
  dailyTableMeta: document.getElementById("dailyTableMeta"),
  dailyTxTableBody: document.getElementById("dailyTxTableBody"),
  backToMonthBtn: document.getElementById("backToMonthBtn"),
  // Monthly view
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
  budgetProgressWrap: document.getElementById("budgetProgressWrap"),
  editBudgetQuickBtn: document.getElementById("editBudgetQuickBtn"),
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
  // Yearly
  yKpiIncome: document.getElementById("yKpiIncome"),
  yKpiExpense: document.getElementById("yKpiExpense"),
  yKpiNet: document.getElementById("yKpiNet"),
  yKpiSavings: document.getElementById("yKpiSavings"),
  yKpiAvgMonth: document.getElementById("yKpiAvgMonth"),
  yKpiCount: document.getElementById("yKpiCount"),
  yearlyBarChart: document.getElementById("yearlyBarChart"),
  yearlyDonutChart: document.getElementById("yearlyDonutChart"),
  yearlyCatList: document.getElementById("yearlyCatList"),
  yearlyBankGrid: document.getElementById("yearlyBankGrid"),
  yearlyMonthTableBody: document.getElementById("yearlyMonthTableBody"),
  exportYearlyCsvBtn: document.getElementById("exportYearlyCsvBtn"),
  // Add / Edit modal
  addModal: document.getElementById("addModal"),
  addModalTitle: document.getElementById("addModalTitle"),
  editSkInput: document.getElementById("editSkInput"),
  saveTxSubmitBtn: document.getElementById("saveTxSubmitBtn"),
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
  // Prefs modal (Budgets + Custom Categories / Rules)
  openPrefsBtn: document.getElementById("openPrefsBtn"),
  prefsModal: document.getElementById("prefsModal"),
  closePrefsBtn: document.getElementById("closePrefsBtn"),
  cancelPrefsBtn: document.getElementById("cancelPrefsBtn"),
  savePrefsBtn: document.getElementById("savePrefsBtn"),
  tabBudgetsBtn: document.getElementById("tabBudgetsBtn"),
  tabRulesBtn: document.getElementById("tabRulesBtn"),
  tabNotifBtn: document.getElementById("tabNotifBtn"),
  prefsBudgetsPane: document.getElementById("prefsBudgetsPane"),
  prefsRulesPane: document.getElementById("prefsRulesPane"),
  prefsNotifPane: document.getElementById("prefsNotifPane"),
  notifDailyCheckbox: document.getElementById("notifDailyCheckbox"),
  notifMonthlyCheckbox: document.getElementById("notifMonthlyCheckbox"),
  monthlyBudgetInput: document.getElementById("monthlyBudgetInput"),
  newCatBudgetSelect: document.getElementById("newCatBudgetSelect"),
  newCatBudgetAmount: document.getElementById("newCatBudgetAmount"),
  addCatBudgetBtn: document.getElementById("addCatBudgetBtn"),
  catBudgetConfigList: document.getElementById("catBudgetConfigList"),
  newCustomCatName: document.getElementById("newCustomCatName"),
  newCustomCatType: document.getElementById("newCustomCatType"),
  addCustomCatBtn: document.getElementById("addCustomCatBtn"),
  customCatList: document.getElementById("customCatList"),
  newRuleKeyword: document.getElementById("newRuleKeyword"),
  newRuleType: document.getElementById("newRuleType"),
  newRuleCategory: document.getElementById("newRuleCategory"),
  addRuleBtn: document.getElementById("addRuleBtn"),
  customRuleList: document.getElementById("customRuleList"),
  // Settings / PIN modal
  settingsModal: document.getElementById("settingsModal"),
  openSettingsBtn: document.getElementById("openSettingsBtn"),
  closeSettingsBtn: document.getElementById("closeSettingsBtn"),
  cancelSettingsBtn: document.getElementById("cancelSettingsBtn"),
  settingsForm: document.getElementById("settingsForm"),
  apiBaseInput: document.getElementById("apiBaseInput"),
  pinInput: document.getElementById("pinInput"),
  copyPersonalLinkBtn: document.getElementById("copyPersonalLinkBtn"),
  settingsStatus: document.getElementById("settingsStatus"),
  chartTooltip: document.getElementById("chartTooltip"),
};

function getCurrentMonthBangkok() {
  const now = new Date();
  const utcMs = now.getTime() + now.getTimezoneOffset() * 60000;
  const bkk = new Date(utcMs + 7 * 3600000);
  return `${bkk.getFullYear()}-${String(bkk.getMonth() + 1).padStart(2, "0")}`;
}

function getTodayBangkok() {
  const now = new Date();
  const utcMs = now.getTime() + now.getTimezoneOffset() * 60000;
  const bkk = new Date(utcMs + 7 * 3600000);
  return `${bkk.getFullYear()}-${String(bkk.getMonth() + 1).padStart(2, "0")}-${String(bkk.getDate()).padStart(2, "0")}`;
}

function shiftDate(dateStr, deltaDays) {
  const [y, m, day] = dateStr.split("-").map(Number);
  const d = new Date(y, m - 1, day + deltaDays);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function formatThaiDate(dateStr, full = false) {
  const [y, m, day] = dateStr.split("-").map(Number);
  const d = new Date(y, m - 1, day);
  const dow = THAI_WEEKDAYS_SHORT[d.getDay()];
  const beYear = y + 543;
  const monthText = full ? THAI_MONTHS[m - 1] : THAI_MONTHS_SHORT[m - 1];
  return `${dow} ${day} ${monthText} ${beYear}`;
}

function shiftMonth(monthStr, delta) {
  const [y, m] = monthStr.split("-").map(Number);
  const d = new Date(y, m - 1 + delta, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

function formatThaiMonth(monthStr, short = false) {
  const [y, m] = monthStr.split("-").map(Number);
  const beYear = y + 543;
  return short ? `${THAI_MONTHS_SHORT[m - 1]} ${String(beYear).slice(-2)}` : `${THAI_MONTHS[m - 1]} ${beYear}`;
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

function getCategoriesForType(txType, settingsSource = state.settings) {
  const base = txType === "income" ? [...DEFAULT_INCOME_CATEGORIES] : [...DEFAULT_EXPENSE_CATEGORIES];
  const customs = (settingsSource?.custom_categories || [])
    .filter((c) => c.type === txType)
    .map((c) => c.name);
  for (const name of customs) {
    if (name && !base.includes(name)) base.push(name);
  }
  return base;
}

function apiUrl(path) {
  const base = state.apiBase.replace(/\/+$/, "");
  return `${base}${path}`;
}

function showPrivateGate(message = "") {
  if (message) els.privateGateMsg.textContent = message;
  els.privateGate.classList.remove("hidden");
  els.dailyMain.classList.add("hidden");
  els.dashboardMain.classList.add("hidden");
  els.yearlyMain.classList.add("hidden");
}

function syncActiveViewVisibility() {
  els.privateGate.classList.add("hidden");
  const isDaily = state.view === "daily";
  const isMonthly = state.view === "monthly";
  const isYearly = state.view === "yearly";

  els.dailyMain.classList.toggle("hidden", !isDaily);
  els.dashboardMain.classList.toggle("hidden", !isMonthly);
  els.yearlyMain.classList.toggle("hidden", !isYearly);

  els.dayPickerWrap.classList.toggle("hidden", !isDaily);
  els.monthPickerWrap.classList.toggle("hidden", !isMonthly);
  els.yearPickerWrap.classList.toggle("hidden", !isYearly);

  els.viewDailyBtn.classList.toggle("active", isDaily);
  els.viewDailyBtn.setAttribute("aria-selected", String(isDaily));
  els.viewMonthlyBtn.classList.toggle("active", isMonthly);
  els.viewMonthlyBtn.setAttribute("aria-selected", String(isMonthly));
  els.viewYearlyBtn.classList.toggle("active", isYearly);
  els.viewYearlyBtn.setAttribute("aria-selected", String(isYearly));
}

function openDailyView(dateStr) {
  if (dateStr && /^\d{4}-\d{2}-\d{2}$/.test(dateStr)) {
    state.date = dateStr;
    state.month = dateStr.slice(0, 7);
    state.year = dateStr.slice(0, 4);
  }
  state.view = "daily";
  refreshAll();
}

async function apiFetch(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (state.pin) headers["X-Api-Key"] = state.pin;
  if (state.ledger) headers["X-Ledger-Id"] = state.ledger;
  if (state.sig) headers["X-Ledger-Sig"] = state.sig;
  if (options.body && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }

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
  els.dayLabel.textContent = formatThaiDate(state.date);
  els.dailyDateInput.value = state.date;
  els.monthLabel.textContent = formatThaiMonth(state.month);
  els.yearLabel.textContent = `ปี พ.ศ. ${Number(state.year) + 543}`;
  try {
    await loadMyProfile();
    syncActiveViewVisibility();

    if (state.view === "daily") {
      const [daily, settings] = await Promise.all([
        apiFetch(`/api/daily?date=${encodeURIComponent(state.date)}`),
        apiFetch("/api/settings"),
      ]);
      state.daily = daily;
      state.settings = settings || defaultSettings();
      renderDailyView();
      return;
    }

    if (state.view === "yearly") {
      const [yearly, settings] = await Promise.all([
        apiFetch(`/api/yearly?year=${encodeURIComponent(state.year)}`),
        apiFetch("/api/settings"),
      ]);
      state.yearly = yearly;
      state.settings = settings || defaultSettings();
      renderYearlyView();
      return;
    }

    const monthParam = encodeURIComponent(state.month);
    const [summary, txResp] = await Promise.all([
      apiFetch(`/api/summary?month=${monthParam}`),
      apiFetch(`/api/transactions?month=${monthParam}`),
    ]);
    state.summary = summary;
    state.settings = summary.settings || defaultSettings();
    state.transactions = txResp.items || [];
    renderKPIs();
    renderBudgetProgress();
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

/* ---------------- MONTHLY RENDERERS ---------------- */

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

function renderBudgetProgress() {
  const bs = state.summary?.budget_status;
  const cards = [];
  if (bs?.overall) {
    cards.push({ title: "งบรวมทั้งเดือน", ...bs.overall });
  }
  for (const c of bs?.categories || []) {
    cards.push({ title: c.category, ...c });
  }

  if (!cards.length) {
    els.budgetProgressWrap.innerHTML = `<div class="empty-state" style="padding:14px;grid-column:1/-1">ยังไม่ได้ตั้งงบประมาณเดือนนี้ — กดปุ่ม <strong>ตั้งค่างบประมาณ</strong> เพื่อกำหนดงบและรับแจ้งเตือนใน LINE</div>`;
    return;
  }

  els.budgetProgressWrap.innerHTML = cards
    .map((item) => {
      const statusCls = item.status === "exceeded" ? "status-exceeded" : item.status === "warning" ? "status-warning" : "";
      const widthPct = Math.min(100, Math.max(item.pct, item.spent > 0 ? 3 : 0));
      const remLabel =
        item.remaining >= 0
          ? `เหลือ ${formatBaht(item.remaining)} ฿`
          : `เกินงบ ${formatBaht(Math.abs(item.remaining))} ฿`;
      return `
        <div class="budget-item ${statusCls}">
          <div class="budget-head">
            <span>${escapeHtml(item.title)}</span>
            <span class="budget-pct">${item.pct}%</span>
          </div>
          <div class="budget-bar-track">
            <div class="budget-bar-fill" style="width:${widthPct}%"></div>
          </div>
          <div class="budget-nums">
            <span>ใช้ไป ${formatBaht(item.spent)} / ${formatBaht(item.limit)} ฿</span>
            <span>${remLabel}</span>
          </div>
        </div>
      `;
    })
    .join("");
}

function renderSvgBarChart(containerEl, series, onBarClick = null) {
  if (!series.length) {
    containerEl.innerHTML = `<div class="empty-state">ยังไม่มีข้อมูลสำหรับแสดงกราฟ</div>`;
    return;
  }

  const width = Math.max(560, series.length * 46);
  const height = 250;
  const pad = { top: 18, right: 16, bottom: 34, left: 62 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;

  const maxVal = Math.max(100, ...series.flatMap((d) => [d.income, d.expense]));
  const magnitude = Math.pow(10, Math.floor(Math.log10(maxVal)));
  const niceMax = Math.ceil(maxVal / (magnitude / 2)) * (magnitude / 2);

  let gridSvg = "";
  for (let i = 0; i <= 4; i++) {
    const val = (niceMax / 4) * i;
    const y = pad.top + plotH - (val / niceMax) * plotH;
    gridSvg += `
      <line x1="${pad.left}" y1="${y}" x2="${width - pad.right}" y2="${y}" stroke="#e8ebe6" stroke-dasharray="${i === 0 ? "" : "3,3"}" />
      <text x="${pad.left - 8}" y="${y + 4}" text-anchor="end" fill="#808f8a" font-size="11">${val >= 1000 ? `${(val / 1000).toFixed(val % 1000 === 0 ? 0 : 1)}k` : Math.round(val)}</text>
    `;
  }

  const step = plotW / series.length;
  const barW = Math.min(18, Math.max(6, step * 0.28));
  const gap = 3;
  const clickableCls = onBarClick ? " clickable" : "";

  let barsSvg = "";
  series.forEach((d, idx) => {
    const cx = pad.left + step * idx + step / 2;
    const incH = (d.income / niceMax) * plotH;
    const expH = (d.expense / niceMax) * plotH;
    const incY = pad.top + plotH - incH;
    const expY = pad.top + plotH - expH;
    const tipSuffix = onBarClick ? " (แตะเพื่อดูรายละเอียด)" : "";

    barsSvg += `
      <g class="bar-group${clickableCls}" data-bar-idx="${idx}" data-tip="${escapeHtml(`${d.title} | รับ +${formatBaht(d.income)} ฿ | จ่าย -${formatBaht(d.expense)} ฿${tipSuffix}`)}">
        <rect x="${cx - barW - gap / 2}" y="${incY}" width="${barW}" height="${Math.max(incH, d.income > 0 ? 2 : 0)}" rx="3" fill="#0d8a5f" />
        <rect x="${cx + gap / 2}" y="${expY}" width="${barW}" height="${Math.max(expH, d.expense > 0 ? 2 : 0)}" rx="3" fill="#d6453a" />
        <rect x="${cx - step / 2}" y="${pad.top}" width="${step}" height="${plotH + 22}" fill="transparent" />
        <text x="${cx}" y="${height - 12}" text-anchor="middle" fill="#5c6a66" font-size="11">${escapeHtml(d.label)}</text>
      </g>
    `;
  });

  containerEl.innerHTML = `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="กราฟแท่งรายรับและรายจ่าย">${gridSvg}${barsSvg}</svg>`;
  bindTooltips(containerEl);

  if (onBarClick) {
    containerEl.querySelectorAll(".bar-group[data-bar-idx]").forEach((group) => {
      group.addEventListener("click", () => {
        const idx = Number(group.dataset.barIdx);
        if (!Number.isNaN(idx) && series[idx]) {
          els.chartTooltip.classList.add("hidden");
          onBarClick(series[idx]);
        }
      });
    });
  }
}

function renderBarChart() {
  const s = state.summary;
  if (!s) return;
  const isDaily = state.chartMode === "daily";
  els.barChartSubtitle.textContent = isDaily
    ? `แสดงยอดรายรับและรายจ่ายแยกตามวัน (${formatThaiMonth(state.month)}) · แตะแท่งวันเพื่อดูรายละเอียดประจำวัน`
    : "แนวโน้มรายรับ-รายจ่ายย้อนหลัง 6 เดือน · แตะแท่งเดือนเพื่อสลับดูเดือนนั้น";

  const series = isDaily
    ? (s.by_day || []).map((d) => ({ label: String(d.day), title: `วันที่ ${d.date}`, date: d.date, income: d.income, expense: d.expense }))
    : (s.by_month || []).map((m) => ({ label: formatThaiMonth(m.month, true), title: formatThaiMonth(m.month), month: m.month, income: m.income, expense: m.expense }));

  renderSvgBarChart(els.barChartContainer, series, (datum) => {
    if (isDaily && datum.date) {
      openDailyView(datum.date);
    } else if (!isDaily && datum.month) {
      state.month = datum.month;
      refreshAll();
    }
  });
}

function renderSvgDonut(donutEl, listEl, cats, total, activeCat, onSelect) {
  if (!cats.length || total <= 0) {
    donutEl.innerHTML = `
      <svg viewBox="0 0 180 180">
        <circle cx="90" cy="90" r="64" fill="none" stroke="#ebeeea" stroke-width="22" />
        <text x="90" y="94" text-anchor="middle" fill="#808f8a" font-size="13">ไม่มีรายจ่าย</text>
      </svg>
    `;
    listEl.innerHTML = `<li class="empty-state" style="padding:12px">ยังไม่มีรายจ่าย</li>`;
    return;
  }

  const r = 64;
  const circ = 2 * Math.PI * r;
  let offset = 0;

  const segments = cats
    .map((c, idx) => {
      const color = CAT_COLORS[idx % CAT_COLORS.length];
      const dash = (c.total / total) * circ;
      const seg = `
        <circle
          cx="90" cy="90" r="${r}"
          fill="none"
          stroke="${color}"
          stroke-width="${activeCat === c.category ? 26 : 22}"
          stroke-dasharray="${dash} ${circ - dash}"
          stroke-dashoffset="${-offset}"
          transform="rotate(-90 90 90)"
          style="${onSelect ? "cursor:pointer;" : ""} transition: stroke-width 0.15s ease;"
          data-cat="${escapeHtml(c.category)}"
          data-tip="${escapeHtml(`${c.category}: ${formatBaht(c.total)} ฿ (${c.pct}%)`)}"
        />
      `;
      offset += dash;
      return seg;
    })
    .join("");

  donutEl.innerHTML = `
    <svg viewBox="0 0 180 180" role="img" aria-label="สัดส่วนรายจ่ายตามหมวดหมู่">
      ${segments}
      <text x="90" y="84" text-anchor="middle" fill="#808f8a" font-size="11">รายจ่ายรวม</text>
      <text x="90" y="105" text-anchor="middle" fill="#18211f" font-size="15" font-weight="700">${formatBaht(total)} ฿</text>
    </svg>
  `;

  if (onSelect) {
    donutEl.querySelectorAll("circle[data-cat]").forEach((circle) => {
      circle.addEventListener("click", () => onSelect(circle.dataset.cat));
    });
  }
  bindTooltips(donutEl);

  listEl.innerHTML = cats
    .map((c, idx) => {
      const color = CAT_COLORS[idx % CAT_COLORS.length];
      const active = activeCat === c.category ? "active" : "";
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

  if (onSelect) {
    listEl.querySelectorAll(".cat-item").forEach((li) => {
      li.addEventListener("click", () => onSelect(li.dataset.cat));
    });
  }
}

function renderDonutChart() {
  renderSvgDonut(
    els.donutChartContainer,
    els.categoryBreakdownList,
    state.summary?.expense_categories || [],
    state.summary?.total_expense || 0,
    state.filterCategory,
    toggleCategoryFilter
  );
}

function renderBankCards(containerEl, banks, activeBank, onSelect) {
  if (!banks.length) {
    containerEl.innerHTML = `<div class="empty-state" style="padding:18px;grid-column:1/-1">ยังไม่มีรายจ่ายแยกตามธนาคาร — ลองส่งรูปสลิปเข้าแชท LINE หรือพิมพ์ <strong>ค่ากาแฟ 75 kbank</strong></div>`;
    return;
  }

  containerEl.innerHTML = banks
    .map((b) => {
      const color = getBankColor(b.bank);
      const active = activeBank === b.bank ? "active" : "";
      return `
        <div class="bank-tile ${active}" data-bank="${escapeHtml(b.bank)}" ${onSelect ? 'role="button" tabindex="0"' : ""}>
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

  if (onSelect) {
    containerEl.querySelectorAll(".bank-tile").forEach((tile) => {
      tile.addEventListener("click", () => onSelect(tile.dataset.bank));
    });
  }
}

function renderBankBreakdown() {
  els.clearBankFilterBtn.classList.toggle("hidden", !state.filterBank);
  renderBankCards(
    els.bankBreakdownGrid,
    state.summary?.expense_by_bank || [],
    state.filterBank,
    toggleBankFilter
  );
}

function toggleBankFilter(bank) {
  state.filterBank = state.filterBank === bank ? "" : bank;
  els.bankFilter.value = state.filterBank;
  renderBankBreakdown();
  renderTable();
}

function populateBankFilter() {
  const uniqueBanks = [...new Set(state.transactions.map((t) => (t.bank || "").trim() || "ไม่ระบุธนาคาร"))];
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
  els.categoryFilter.innerHTML =
    `<option value="">ทุกหมวดหมู่</option>` +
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

  const sumNet = filtered.reduce((acc, tx) => acc + (tx.type === "income" ? tx.amount : -tx.amount), 0);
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
            <button type="button" class="date-jump-btn" data-jump-date="${escapeHtml(tx.tx_date)}" title="ดูรายละเอียดประจำวันที่ ${escapeHtml(tx.tx_date)}">${escapeHtml(tx.tx_date)}</button>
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
            <div class="action-group">
              <button type="button" class="edit-btn" data-edit-sk="${escapeHtml(tx.sk)}" title="แก้ไขรายการ">แก้</button>
              <button type="button" class="del-btn" data-sk="${escapeHtml(tx.sk)}" title="ลบรายการ">ลบ</button>
            </div>
          </td>
        </tr>
      `;
    })
    .join("");

  els.txTableBody.querySelectorAll(".date-jump-btn").forEach((btn) => {
    btn.addEventListener("click", () => openDailyView(btn.dataset.jumpDate));
  });

  els.txTableBody.querySelectorAll(".edit-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const tx = state.transactions.find((t) => t.sk === btn.dataset.editSk);
      if (tx) openEditModal(tx);
    });
  });

  els.txTableBody.querySelectorAll(".del-btn").forEach((btn) => {
    btn.addEventListener("click", () => handleDelete(btn.dataset.sk));
  });
}

/* ---------------- DAILY VIEW RENDERER ---------------- */

function renderDailyView() {
  const d = state.daily;
  if (!d) return;
  const items = d.items || [];
  const incCount = items.filter((x) => x.type === "income").length;
  const expCount = items.filter((x) => x.type === "expense").length;
  const fullDate = formatThaiDate(d.date, true);

  els.dKpiIncome.textContent = `+${formatBaht(d.total_income)} ฿`;
  els.dKpiIncomeSub.textContent = `${incCount} รายการรับเข้า`;

  els.dKpiExpense.textContent = `-${formatBaht(d.total_expense)} ฿`;
  els.dKpiExpenseSub.textContent = `${expCount} รายการจ่ายออก`;

  const netSign = d.net_balance > 0 ? "+" : "";
  els.dKpiNet.textContent = `${netSign}${formatBaht(d.net_balance)} ฿`;
  els.dKpiNet.className = `kpi-value ${d.net_balance >= 0 ? "text-income" : "text-expense"}`;
  els.dKpiNetSub.textContent = d.net_balance >= 0 ? "คงเหลือเป็นบวก" : "รายจ่ายมากกว่ารายรับ";

  els.dKpiCount.textContent = `${d.tx_count} รายการ`;
  els.dKpiDateSub.textContent = fullDate;

  els.dailyTableTitle.textContent = `รายการประจำวัน (${fullDate})`;
  els.dailyTableMeta.textContent = items.length
    ? `ทั้งหมด ${items.length} รายการ · รับ +${formatBaht(d.total_income)} ฿ · จ่าย -${formatBaht(d.total_expense)} ฿`
    : `ยังไม่มีรายการบันทึกในวันที่ ${fullDate}`;

  renderSvgDonut(
    els.dailyDonutChart,
    els.dailyCatList,
    d.expense_categories || [],
    d.total_expense || 0,
    "",
    null
  );

  renderBankCards(els.dailyBankGrid, d.expense_by_bank || [], "", null);

  if (!items.length) {
    els.dailyTxTableBody.innerHTML = `
      <tr>
        <td colspan="7" class="empty-state">
          ยังไม่มีรายการในวันที่ ${escapeHtml(fullDate)} — กดปุ่ม <strong>+ เพิ่มรายการวันนี้</strong> ด้านบน หรือส่งข้อความ/สลิปใน LINE ได้เลยครับ
        </td>
      </tr>
    `;
    return;
  }

  els.dailyTxTableBody.innerHTML = items
    .map((tx) => {
      const isInc = tx.type === "income";
      const timePart = (tx.created_at || "").slice(11, 16) || "--:--";
      const bankName = (tx.bank || "").trim();
      const bankCell = bankName
        ? `<span class="bank-pill"><span class="bank-dot" style="background:${getBankColor(bankName)}"></span>${escapeHtml(bankName)}</span>`
        : `<span style="color:var(--text-soft)">—</span>`;
      return `
        <tr>
          <td>
            <div class="date-main">${escapeHtml(timePart)} น.</div>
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
            <div class="action-group">
              <button type="button" class="edit-btn" data-daily-edit-sk="${escapeHtml(tx.sk)}" title="แก้ไขรายการ">แก้</button>
              <button type="button" class="del-btn" data-daily-del-sk="${escapeHtml(tx.sk)}" title="ลบรายการ">ลบ</button>
            </div>
          </td>
        </tr>
      `;
    })
    .join("");

  els.dailyTxTableBody.querySelectorAll("[data-daily-edit-sk]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const tx = items.find((t) => t.sk === btn.dataset.dailyEditSk);
      if (tx) openEditModal(tx);
    });
  });

  els.dailyTxTableBody.querySelectorAll("[data-daily-del-sk]").forEach((btn) => {
    btn.addEventListener("click", () => handleDelete(btn.dataset.dailyDelSk));
  });
}

/* ---------------- YEARLY VIEW RENDERER ---------------- */

function renderYearlyView() {
  const y = state.yearly;
  if (!y) return;

  els.yKpiIncome.textContent = `+${formatBaht(y.total_income)} ฿`;
  els.yKpiExpense.textContent = `-${formatBaht(y.total_expense)} ฿`;
  const netSign = y.net_balance > 0 ? "+" : "";
  els.yKpiNet.textContent = `${netSign}${formatBaht(y.net_balance)} ฿`;
  els.yKpiNet.className = `kpi-value ${y.net_balance >= 0 ? "text-income" : "text-expense"}`;
  els.yKpiSavings.textContent = `อัตราการออมทั้งปี ${y.savings_rate}%`;
  els.yKpiAvgMonth.textContent = `${formatBaht(y.avg_monthly_expense)} ฿`;
  els.yKpiCount.textContent = `ทั้งหมด ${y.tx_count} รายการในปีนี้`;

  const series = (y.months || []).map((m) => ({
    label: THAI_MONTHS_SHORT[Number(m.month.slice(5, 7)) - 1],
    title: formatThaiMonth(m.month),
    month: m.month,
    income: m.income,
    expense: m.expense,
  }));
  renderSvgBarChart(els.yearlyBarChart, series, (datum) => {
    if (datum.month) {
      state.month = datum.month;
      state.view = "monthly";
      refreshAll();
    }
  });

  renderSvgDonut(
    els.yearlyDonutChart,
    els.yearlyCatList,
    y.expense_categories || [],
    y.total_expense || 0,
    "",
    null
  );

  renderBankCards(els.yearlyBankGrid, y.expense_by_bank || [], "", null);

  els.yearlyMonthTableBody.innerHTML = (y.months || [])
    .map((m) => {
      const netCls = m.net >= 0 ? "text-income" : "text-expense";
      const netPrefix = m.net > 0 ? "+" : "";
      return `
        <tr class="clickable-row" data-jump-month="${escapeHtml(m.month)}">
          <td class="date-main">${escapeHtml(formatThaiMonth(m.month))}</td>
          <td class="col-amount text-income">+${formatBaht(m.income, 2)}</td>
          <td class="col-amount text-expense">-${formatBaht(m.expense, 2)}</td>
          <td class="col-amount ${netCls}">${netPrefix}${formatBaht(m.net, 2)}</td>
          <td class="col-action">${m.tx_count}</td>
        </tr>
      `;
    })
    .join("");

  els.yearlyMonthTableBody.querySelectorAll("tr[data-jump-month]").forEach((row) => {
    row.addEventListener("click", () => {
      state.month = row.dataset.jumpMonth;
      state.view = "monthly";
      refreshAll();
    });
  });
}

/* ---------------- TOOLTIPS & INTERACTIONS ---------------- */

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
  const targets = [els.botReplyBanner, els.dailyReplyBanner].filter(Boolean);
  for (const el of targets) {
    el.textContent = message;
    el.classList.toggle("reply-error", isError);
    el.classList.remove("hidden");
  }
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
      showBotBanner(`ข้อความ "${msg}" ถูกข้าม (ลองพิมพ์รายการตามด้วยจำนวนเงิน เช่น ค่าขนม 50 หรือ กาแฟ 75 kbank)`, true);
      return;
    }
    els.lineQuickInput.value = "";
    els.lineQuickInput.rows = 1;
    showBotBanner(res.reply || "ดำเนินการเรียบร้อย", false);
    if (res.action === "recorded" && res.transaction?.month && res.transaction.month !== state.month) {
      state.month = res.transaction.month;
    }
    await refreshAll();
  } catch (err) {
    if (err.message !== "Unauthorized" && err.message !== "Forbidden") {
      showBotBanner(`บันทึกไม่สำเร็จ: ${err.message}`, true);
    }
  }
}

async function handleDelete(sk) {
  if (!confirm("ต้องการลบรายการนี้ใช่ไหมครับ?")) return;
  try {
    await apiFetch(`/api/transactions?sk=${encodeURIComponent(sk)}`, { method: "DELETE" });
    await refreshAll();
  } catch (err) {
    if (err.message !== "Unauthorized" && err.message !== "Forbidden") {
      showBotBanner(`ลบไม่สำเร็จ: ${err.message}`, true);
    }
  }
}

/* ---------------- ADD / EDIT TRANSACTION MODAL ---------------- */

function syncAddCategories(selectedValue = "") {
  const list = getCategoriesForType(els.addType.value);
  if (selectedValue && !list.includes(selectedValue)) {
    list.push(selectedValue);
  }
  els.addCategory.innerHTML = list.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join("");
  if (selectedValue) els.addCategory.value = selectedValue;
}

function openAddModal(defaultDate = null) {
  els.editSkInput.value = "";
  els.addModalTitle.textContent = "เพิ่มรายการใหม่";
  els.saveTxSubmitBtn.textContent = "บันทึกรายการ";
  els.addType.value = "expense";
  els.addDate.value =
    typeof defaultDate === "string" && /^\d{4}-\d{2}-\d{2}$/.test(defaultDate)
      ? defaultDate
      : state.view === "daily"
      ? state.date
      : getTodayBangkok();
  els.addDesc.value = "";
  els.addBank.value = "";
  els.addAmount.value = "";
  syncAddCategories();
  els.addModal.classList.remove("hidden");
  els.addDesc.focus();
}

function openEditModal(tx) {
  els.editSkInput.value = tx.sk;
  els.addModalTitle.textContent = "แก้ไขรายการ";
  els.saveTxSubmitBtn.textContent = "บันทึกการแก้ไข";
  els.addType.value = tx.type || "expense";
  els.addDate.value = tx.tx_date || getTodayBangkok();
  els.addDesc.value = tx.description || "";
  els.addAmount.value = tx.amount ?? "";
  syncAddCategories(tx.category || "");

  const bankVal = (tx.bank || "").trim();
  if (bankVal && ![...els.addBank.options].some((o) => o.value === bankVal)) {
    const opt = document.createElement("option");
    opt.value = bankVal;
    opt.textContent = bankVal;
    els.addBank.appendChild(opt);
  }
  els.addBank.value = bankVal;

  els.addModal.classList.remove("hidden");
  els.addDesc.focus();
}

function closeAddModal() {
  els.addModal.classList.add("hidden");
}

async function handleManualAddOrEdit(e) {
  e.preventDefault();
  const editSk = els.editSkInput.value.trim();
  const isEdit = Boolean(editSk);
  try {
    const payload = {
      type: els.addType.value,
      tx_date: els.addDate.value,
      description: els.addDesc.value.trim(),
      category: els.addCategory.value,
      bank: els.addBank.value,
      amount: Number(els.addAmount.value),
    };
    if (isEdit) {
      payload.sk = editSk;
    }

    const res = await apiFetch("/api/transactions", {
      method: isEdit ? "PUT" : "POST",
      body: JSON.stringify(payload),
    });
    closeAddModal();
    if (res.transaction?.tx_date && state.view === "daily") {
      state.date = res.transaction.tx_date;
      state.month = res.transaction.month;
      state.year = res.transaction.tx_date.slice(0, 4);
    } else if (res.transaction?.month && state.view === "monthly") {
      state.month = res.transaction.month;
    }
    showBotBanner(
      isEdit
        ? `✏️ แก้ไขรายการ "${payload.description}" (${formatBaht(payload.amount, 2)} ฿) เรียบร้อย`
        : `✅ เพิ่มรายการ "${payload.description}" จำนวน ${formatBaht(payload.amount, 2)} ฿ เรียบร้อย`,
      false
    );
    await refreshAll();
  } catch (err) {
    if (err.message !== "Unauthorized" && err.message !== "Forbidden") {
      alert(`${isEdit ? "แก้ไข" : "เพิ่ม"}รายการไม่สำเร็จ: ${err.message}`);
    }
  }
}

/* ---------------- BUDGETS & CUSTOM RULES MODAL ---------------- */

function switchPrefsTab(tab) {
  const isBudgets = tab === "budgets";
  const isRules = tab === "rules";
  const isNotif = tab === "notif";
  els.tabBudgetsBtn.classList.toggle("active", isBudgets);
  els.tabRulesBtn.classList.toggle("active", isRules);
  els.tabNotifBtn.classList.toggle("active", isNotif);
  els.prefsBudgetsPane.classList.toggle("hidden", !isBudgets);
  els.prefsRulesPane.classList.toggle("hidden", !isRules);
  els.prefsNotifPane.classList.toggle("hidden", !isNotif);
}

function syncPrefsDropdowns() {
  const expCats = getCategoriesForType("expense", state.draftSettings);
  els.newCatBudgetSelect.innerHTML = expCats
    .map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`)
    .join("");

  const ruleCats = getCategoriesForType(els.newRuleType.value, state.draftSettings);
  els.newRuleCategory.innerHTML = ruleCats
    .map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`)
    .join("");
}

function renderPrefsModalContent() {
  const d = state.draftSettings;
  els.monthlyBudgetInput.value = d.budgets.monthly_total > 0 ? d.budgets.monthly_total : "";
  const notif = d.notifications || { daily_summary: true, monthly_summary: true };
  els.notifDailyCheckbox.checked = notif.daily_summary !== false;
  els.notifMonthlyCheckbox.checked = notif.monthly_summary !== false;
  syncPrefsDropdowns();

  // Category budgets list
  const catBudgetEntries = Object.entries(d.budgets.categories || {});
  els.catBudgetConfigList.innerHTML = catBudgetEntries.length
    ? catBudgetEntries
        .map(
          ([cat, amt]) => `
            <li class="prefs-list-item">
              <span><strong>${escapeHtml(cat)}</strong> · งบ ${formatBaht(amt)} ฿/เดือน</span>
              <button type="button" class="del-btn" data-rm-cat-budget="${escapeHtml(cat)}">ลบ</button>
            </li>
          `
        )
        .join("")
    : `<li class="helper-text">ยังไม่ได้ตั้งงบแยกตามหมวด</li>`;

  els.catBudgetConfigList.querySelectorAll("[data-rm-cat-budget]").forEach((btn) => {
    btn.addEventListener("click", () => {
      delete state.draftSettings.budgets.categories[btn.dataset.rmCatBudget];
      renderPrefsModalContent();
    });
  });

  // Custom categories list
  const customs = d.custom_categories || [];
  els.customCatList.innerHTML = customs.length
    ? customs
        .map(
          (c, idx) => `
            <li class="prefs-list-item">
              <span><strong>${escapeHtml(c.name)}</strong> (${c.type === "income" ? "รายรับ" : "รายจ่าย"})</span>
              <button type="button" class="del-btn" data-rm-custom-cat="${idx}">ลบ</button>
            </li>
          `
        )
        .join("")
    : `<li class="helper-text">ยังไม่มีหมวดหมู่ที่สร้างเอง</li>`;

  els.customCatList.querySelectorAll("[data-rm-custom-cat]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.draftSettings.custom_categories.splice(Number(btn.dataset.rmCustomCat), 1);
      renderPrefsModalContent();
    });
  });

  // Custom keyword rules list
  const rules = d.custom_rules || [];
  els.customRuleList.innerHTML = rules.length
    ? rules
        .map(
          (r, idx) => `
            <li class="prefs-list-item">
              <span>คำว่า <strong>"${escapeHtml(r.keyword)}"</strong> → ${escapeHtml(r.category)} (${r.type === "income" ? "รายรับ" : "รายจ่าย"})</span>
              <button type="button" class="del-btn" data-rm-rule="${idx}">ลบ</button>
            </li>
          `
        )
        .join("")
    : `<li class="helper-text">ยังไม่มีกฎจับคำศัพท์เพิ่มเติม</li>`;

  els.customRuleList.querySelectorAll("[data-rm-rule]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.draftSettings.custom_rules.splice(Number(btn.dataset.rmRule), 1);
      renderPrefsModalContent();
    });
  });
}

function openPrefsModal(initialTab = "budgets") {
  state.draftSettings = JSON.parse(JSON.stringify(state.settings || defaultSettings()));
  if (!state.draftSettings.notifications) {
    state.draftSettings.notifications = { daily_summary: true, monthly_summary: true };
  }
  switchPrefsTab(initialTab);
  renderPrefsModalContent();
  els.prefsModal.classList.remove("hidden");
}

function closePrefsModal() {
  els.prefsModal.classList.add("hidden");
}

async function handleSavePrefs() {
  const totalVal = Number(els.monthlyBudgetInput.value || 0);
  state.draftSettings.budgets.monthly_total = totalVal > 0 ? totalVal : 0;
  state.draftSettings.notifications = {
    daily_summary: Boolean(els.notifDailyCheckbox.checked),
    monthly_summary: Boolean(els.notifMonthlyCheckbox.checked),
  };
  try {
    const saved = await apiFetch("/api/settings", {
      method: "PUT",
      body: JSON.stringify(state.draftSettings),
    });
    state.settings = saved;
    closePrefsModal();
    showBotBanner("✅ บันทึกงบประมาณ กฎหมวดหมู่ และการแจ้งเตือนเรียบร้อยแล้วครับ!", false);
    await refreshAll();
  } catch (err) {
    if (err.message !== "Unauthorized" && err.message !== "Forbidden") {
      alert(`บันทึกการตั้งค่าไม่สำเร็จ: ${err.message}`);
    }
  }
}

/* ---------------- CONNECTION / PIN MODAL & EXPORT ---------------- */

function openSettingsModal(statusText = "") {
  els.apiBaseInput.value = state.apiBase;
  els.pinInput.value = state.pin;
  els.settingsStatus.textContent = statusText;
  els.settingsModal.classList.remove("hidden");
}

function closeSettingsModal() {
  els.settingsModal.classList.add("hidden");
}

function handleExportCsv(mode = state.view) {
  const params = new URLSearchParams();
  if (mode === "daily") {
    params.set("date", state.date);
  } else if (mode === "yearly") {
    params.set("year", state.year);
  } else {
    params.set("month", state.month);
  }
  if (state.ledger) params.set("ledger", state.ledger);
  if (state.sig) params.set("sig", state.sig);
  if (state.pin) params.set("token", state.pin);
  window.location.href = apiUrl(`/api/export?${params.toString()}`);
}

/* ---------------- INIT EVENTS ---------------- */

function initEvents() {
  els.viewDailyBtn.addEventListener("click", () => {
    state.view = "daily";
    refreshAll();
  });
  els.viewMonthlyBtn.addEventListener("click", () => {
    state.view = "monthly";
    refreshAll();
  });
  els.viewYearlyBtn.addEventListener("click", () => {
    state.view = "yearly";
    state.year = state.month.slice(0, 4);
    refreshAll();
  });

  els.prevDayBtn.addEventListener("click", () => {
    openDailyView(shiftDate(state.date, -1));
  });
  els.nextDayBtn.addEventListener("click", () => {
    openDailyView(shiftDate(state.date, 1));
  });
  els.dailyTodayBtn.addEventListener("click", () => {
    openDailyView(getTodayBangkok());
  });
  els.dailyYesterdayBtn.addEventListener("click", () => {
    openDailyView(shiftDate(getTodayBangkok(), -1));
  });
  els.dailyDateInput.addEventListener("change", () => {
    if (els.dailyDateInput.value) {
      openDailyView(els.dailyDateInput.value);
    }
  });
  els.dailyQuickAddBtn.addEventListener("click", () => openAddModal(state.date));
  els.backToMonthBtn.addEventListener("click", () => {
    state.month = state.date.slice(0, 7);
    state.view = "monthly";
    refreshAll();
  });

  els.prevMonthBtn.addEventListener("click", () => {
    state.month = shiftMonth(state.month, -1);
    refreshAll();
  });
  els.nextMonthBtn.addEventListener("click", () => {
    state.month = shiftMonth(state.month, 1);
    refreshAll();
  });

  els.prevYearBtn.addEventListener("click", () => {
    state.year = String(Number(state.year) - 1);
    refreshAll();
  });
  els.nextYearBtn.addEventListener("click", () => {
    state.year = String(Number(state.year) + 1);
    refreshAll();
  });

  els.lineQuickForm.addEventListener("submit", handleLineQuickSubmit);
  els.lineQuickInput.addEventListener("input", () => {
    const lines = els.lineQuickInput.value.split("\n").length;
    els.lineQuickInput.rows = Math.min(5, Math.max(1, lines));
  });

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

  els.exportCsvBtn.addEventListener("click", () => handleExportCsv(state.view));
  els.exportDailyCsvBtn.addEventListener("click", () => handleExportCsv("daily"));
  els.exportYearlyCsvBtn.addEventListener("click", () => handleExportCsv("yearly"));

  // Add / Edit modal
  els.openAddModalBtn.addEventListener("click", () => openAddModal());
  els.closeAddModalBtn.addEventListener("click", closeAddModal);
  els.cancelAddBtn.addEventListener("click", closeAddModal);
  els.addType.addEventListener("change", () => syncAddCategories());
  els.manualAddForm.addEventListener("submit", handleManualAddOrEdit);

  // Prefs modal (Budgets + Rules)
  els.openPrefsBtn.addEventListener("click", () => openPrefsModal("budgets"));
  els.editBudgetQuickBtn.addEventListener("click", () => openPrefsModal("budgets"));
  els.closePrefsBtn.addEventListener("click", closePrefsModal);
  els.cancelPrefsBtn.addEventListener("click", closePrefsModal);
  els.savePrefsBtn.addEventListener("click", handleSavePrefs);
  els.tabBudgetsBtn.addEventListener("click", () => switchPrefsTab("budgets"));
  els.tabRulesBtn.addEventListener("click", () => switchPrefsTab("rules"));
  els.tabNotifBtn.addEventListener("click", () => switchPrefsTab("notif"));
  els.newRuleType.addEventListener("change", syncPrefsDropdowns);

  els.addCatBudgetBtn.addEventListener("click", () => {
    const cat = els.newCatBudgetSelect.value;
    const amt = Number(els.newCatBudgetAmount.value);
    if (!cat || !(amt > 0)) return;
    state.draftSettings.budgets.categories[cat] = amt;
    els.newCatBudgetAmount.value = "";
    renderPrefsModalContent();
  });

  els.addCustomCatBtn.addEventListener("click", () => {
    const name = els.newCustomCatName.value.trim();
    const type = els.newCustomCatType.value;
    if (!name) return;
    const exists = state.draftSettings.custom_categories.some((c) => c.name === name && c.type === type);
    if (!exists) {
      state.draftSettings.custom_categories.push({ name, type });
    }
    els.newCustomCatName.value = "";
    renderPrefsModalContent();
  });

  els.addRuleBtn.addEventListener("click", () => {
    const keyword = els.newRuleKeyword.value.trim();
    const type = els.newRuleType.value;
    const category = els.newRuleCategory.value;
    if (!keyword || !category) return;
    state.draftSettings.custom_rules = state.draftSettings.custom_rules.filter(
      (r) => r.keyword.toLowerCase() !== keyword.toLowerCase()
    );
    state.draftSettings.custom_rules.push({ keyword, type, category });
    els.newRuleKeyword.value = "";
    renderPrefsModalContent();
  });

  // Settings / PIN modal
  els.openSettingsBtn.addEventListener("click", () => openSettingsModal());
  els.closeSettingsBtn.addEventListener("click", closeSettingsModal);
  els.cancelSettingsBtn.addEventListener("click", closeSettingsModal);
  els.copyPersonalLinkBtn.addEventListener("click", async () => {
    const base = window.location.origin + window.location.pathname;
    const params = new URLSearchParams();
    if (state.ledger) params.set("ledger", state.ledger);
    if (state.sig) params.set("sig", state.sig);
    const personalUrl = params.toString() ? `${base}?${params.toString()}` : base;
    try {
      await navigator.clipboard.writeText(personalUrl);
      els.settingsStatus.textContent = "✅ คัดลอกลิงก์ส่วนตัวแล้ว นำไปวางใน Safari แล้วกด 'เพิ่มไปยังหน้าจอโฮม' ได้เลยครับ";
    } catch {
      window.prompt("คัดลอกลิงก์ส่วนตัวนี้ไปเปิดใน Safari:", personalUrl);
    }
  });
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
  const initialDate = urlParams.get("date");
  if (initialDate && /^\d{4}-\d{2}-\d{2}$/.test(initialDate)) {
    state.date = initialDate;
    state.month = initialDate.slice(0, 7);
    state.year = initialDate.slice(0, 4);
  }
  const initialView = urlParams.get("view");
  if (initialView === "daily" || initialView === "monthly" || initialView === "yearly") {
    state.view = initialView;
  }
}

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("sw.js").catch(() => undefined);
  });
}

initEvents();
refreshAll();
