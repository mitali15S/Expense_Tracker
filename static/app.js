(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const inrFmt = new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });

  const ALLOC_COLORS = [
    "#6366f1", "#10b981", "#06b6d4", "#f59e0b", "#ec4899", "#8b5cf6", "#14b8a6", "#f43f5e",
  ];

  const TAB_META = {
    overview: {
      title: "Overview",
      sub: "Your daily spending, pocket money, and portfolio at a glance",
    },
    expenses: {
      title: "Daily Expenses",
      sub: "Search, filter, edit, and manage every daily expense",
    },
    wallet: {
      title: "Wallet & Money In",
      sub: "Opening balance, monthly pocket money, and money received from others",
    },
    stocks: {
      title: "Stock Portfolio",
      sub: "Indian NSE & BSE holdings with real-time INR quotes",
    },
  };

  function fmtINR(value) {
    const num = Number(value || 0);
    return inrFmt.format(Number.isFinite(num) ? num : 0);
  }

  function fmtSignedINR(value) {
    const num = Number(value || 0);
    if (!Number.isFinite(num)) return fmtINR(0);
    return (num > 0 ? "+" : "") + inrFmt.format(num);
  }

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function initials(text) {
    const clean = String(text || "?").trim();
    if (!clean) return "?";
    const parts = clean.split(/\s+/);
    if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
    return clean.slice(0, 2).toUpperCase();
  }

  function todayISO() {
    const d = new Date();
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${y}-${m}-${day}`;
  }

  function currentMonthISO() {
    return todayISO().slice(0, 7);
  }

  function shiftMonth(ym, delta) {
    const [y, m] = ym.split("-").map(Number);
    const dt = new Date(y, m - 1 + delta, 1);
    return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}`;
  }

  function formatMonthLabel(ym) {
    const [y, m] = ym.split("-").map(Number);
    return new Date(y, m - 1, 1).toLocaleDateString("en-IN", {
      month: "long",
      year: "numeric",
    });
  }

  function formatDisplayDate(iso) {
    if (!iso) return "";
    const [y, m, d] = iso.split("-").map(Number);
    return new Date(y, m - 1, d).toLocaleDateString("en-IN", {
      day: "2-digit",
      month: "short",
      year: "numeric",
    });
  }

  function toast(message, type = "info") {
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = message;
    $("toastContainer").appendChild(el);
    setTimeout(() => el.remove(), 3400);
  }

  async function api(url, options = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json" },
      ...options,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.error || `Request failed (${res.status})`);
    }
    return data;
  }

  const state = {
    month: currentMonthISO(),
    activeTab: "overview",
    dashboard: null,
    expenses: [],
    received: [],
    pmCredits: [],
    stocksData: { holdings: [], summary: null },
    stockView: "lots",
    autoRefreshTimer: null,
  };

  // ==================== THEME ====================
  function initTheme() {
    const saved = localStorage.getItem("budgetly_theme") || "dark";
    applyTheme(saved);
    $("btnThemeToggle").addEventListener("click", () => {
      const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
      applyTheme(next);
      localStorage.setItem("budgetly_theme", next);
    });
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    $("iconSun").classList.toggle("hidden", theme === "light");
    $("iconMoon").classList.toggle("hidden", theme === "dark");
  }

  // ==================== NAVIGATION & MONTH ====================
  function switchTab(tab) {
    state.activeTab = tab;
    const meta = TAB_META[tab] || TAB_META.overview;
    $("pageTitle").textContent = meta.title;
    $("pageSub").textContent = meta.sub;

    document.querySelectorAll("[data-tab]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.tab === tab);
    });
    document.querySelectorAll(".tab-panel").forEach((panel) => {
      panel.classList.toggle("active", panel.id === `tab-${tab}`);
    });
    if (tab === "expenses") loadExpenses();
    if (tab === "wallet") loadWalletTab();
    if (tab === "stocks") loadStocks(false);
  }

  function updateMonthUI() {
    $("monthLabel").textContent = formatMonthLabel(state.month);
  }

  // ==================== MODAL ====================
  function openModal(title, htmlContent) {
    $("modalTitle").textContent = title;
    $("modalBody").innerHTML = htmlContent;
    $("modalBackdrop").classList.remove("hidden");
  }

  function closeModal() {
    $("modalBackdrop").classList.add("hidden");
    $("modalBody").innerHTML = "";
  }

  // ==================== DASHBOARD & CHART ====================
  async function loadDashboard() {
    const data = await api(`/api/dashboard?month=${encodeURIComponent(state.month)}`);
    state.dashboard = data;
    renderDashboard(data);
  }

  function renderDashboard(d) {
    $("sideWalletBalance").textContent = fmtINR(d.wallet_balance);
    $("kpiWalletBalance").textContent = fmtINR(d.wallet_balance);
    $("kpiOpeningVal").textContent = fmtINR(d.opening_balance);
    $("heroAllIn").textContent = fmtINR(d.total_all_time_in);
    $("heroAllOut").textContent = fmtINR(d.total_all_time_expenses);

    $("kpiTodayDate").textContent = formatDisplayDate(d.today);
    $("kpiTodaySpend").textContent = fmtINR(d.today_spend);
    $("kpiTodayVsAvg").textContent = d.avg_daily_spend > 0
      ? (d.today_spend <= d.avg_daily_spend ? "Below daily average" : "Above daily average")
      : "Logged today";

    $("kpiMonthSpend").textContent = fmtINR(d.month_spend);
    $("kpiMonthCount").textContent = `${d.month_expense_count} ${d.month_expense_count === 1 ? "entry" : "entries"}`;
    $("navExpCount").textContent = d.month_expense_count;
    $("kpiAvgDaily").textContent = fmtINR(d.avg_daily_spend);

    $("kpiMonthIn").textContent = fmtINR(d.month_total_in);
    $("kpiMonthInBreakdown").textContent =
      `Pocket: ${fmtINR(d.month_pocket_money)} • Received: ${fmtINR(d.month_money_received)}`;
    const netEl = $("kpiMonthNet");
    netEl.textContent = `Net ${fmtSignedINR(d.month_net)}`;
    netEl.className = `stat-chip ${d.month_net >= 0 ? "positive" : "danger"}`;

    // Cashflow ratio bar
    const ratio = d.month_total_in > 0 ? Math.round((d.month_spend / d.month_total_in) * 100) : (d.month_spend > 0 ? 100 : 0);
    const fill = $("cashflowProgressFill");
    fill.style.width = `${Math.min(100, ratio)}%`;
    fill.classList.toggle("over", ratio > 90);
    $("cashflowRatioText").textContent = d.month_total_in > 0
      ? `Spent ${ratio}% of ${fmtINR(d.month_total_in)} added this month`
      : (d.month_spend > 0 ? `Spent ${fmtINR(d.month_spend)} (using carried-forward balance)` : "No spending recorded yet this month");

    $("chartSubtitle").textContent = `Daily expenses for ${formatMonthLabel(d.month)}`;
    renderDailyChart(d.daily_spend, d.today, d.avg_daily_spend);
    renderRecentActivity(d.recent_activity);

    // Sync Wallet tab inputs & sidebar pocket money status
    $("openingBalanceInput").value = d.settings.opening_balance;
    $("pmAmount").value = d.settings.pocket_money_amount;
    $("pmDay").value = d.settings.pocket_money_day;
    $("pmEnabled").checked = Boolean(d.settings.pocket_money_enabled);

    const pmPill = $("pmStatusPill");
    if (d.current_month_pm_status && d.current_month_pm_status.status === "credited") {
      pmPill.textContent = `Credited ${fmtINR(d.current_month_pm_status.amount)} on ${formatDisplayDate(d.current_month_pm_status.credit_date)}`;
      pmPill.className = "status-pill ok";
      $("sidePmStatus").textContent = `Pocket money: Credited (${fmtINR(d.current_month_pm_status.amount)})`;
    } else if (d.settings.pocket_money_enabled) {
      pmPill.textContent = `Scheduled for day ${d.settings.pocket_money_day}`;
      pmPill.className = "status-pill";
      $("sidePmStatus").textContent = `Pocket money: Day ${d.settings.pocket_money_day} (${fmtINR(d.settings.pocket_money_amount)})`;
    } else {
      pmPill.textContent = "Auto-credit Off";
      pmPill.className = "status-pill";
      $("sidePmStatus").textContent = "Pocket money auto-credit off";
    }

    $("walletEquationText").innerHTML =
      `<strong>Wallet Formula:</strong> Opening (${fmtINR(d.opening_balance)}) + Total In (${fmtINR(d.total_all_time_in - d.opening_balance)}) − All Expenses (${fmtINR(d.total_all_time_expenses)}) = <strong>${fmtINR(d.wallet_balance)}</strong>`;
  }

  function renderDailyChart(days, todayStr, avgDaily) {
    const wrap = $("dailyChartWrap");
    if (!days || !days.length) {
      wrap.innerHTML = `<div class="muted">No days to display.</div>`;
      return;
    }

    const peakDay = days.reduce((best, cur) => (cur.total > best.total ? cur : best), days[0]);
    $("chartPeakPill").textContent = peakDay.total > 0
      ? `Peak: ${fmtINR(peakDay.total)} (${formatDisplayDate(peakDay.date).slice(0, 6)})`
      : "Peak: ₹0";

    const maxVal = Math.max(...days.map((d) => d.total), avgDaily || 0, 100);
    const width = 760;
    const height = 220;
    const padLeft = 52;
    const padRight = 12;
    const padTop = 16;
    const padBottom = 28;
    const chartW = width - padLeft - padRight;
    const chartH = height - padTop - padBottom;
    const step = chartW / days.length;
    const barW = Math.max(6, Math.min(18, step * 0.66));

    const defs = `
      <defs>
        <linearGradient id="barGrad" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#818cf8"/>
          <stop offset="100%" stop-color="#4f46e5"/>
        </linearGradient>
      </defs>
    `;

    const gridLines = [0, 0.5, 1].map((ratio) => {
      const y = padTop + chartH * (1 - ratio);
      const val = Math.round(maxVal * ratio);
      return `
        <line x1="${padLeft}" y1="${y}" x2="${width - padRight}" y2="${y}" stroke="var(--border)" stroke-dasharray="3 3" />
        <text x="${padLeft - 8}" y="${y + 4}" text-anchor="end" font-size="10" fill="var(--text-muted)">₹${val >= 1000 ? (val / 1000).toFixed(1) + "k" : val}</text>
      `;
    }).join("");

    const avgLine = avgDaily > 0 ? (() => {
      const y = padTop + chartH * (1 - Math.min(1, avgDaily / maxVal));
      return `<line x1="${padLeft}" y1="${y.toFixed(1)}" x2="${width - padRight}" y2="${y.toFixed(1)}" stroke="var(--positive)" stroke-width="1.4" stroke-dasharray="5 4" opacity="0.7" />`;
    })() : "";

    const bars = days.map((item, idx) => {
      const barH = item.total > 0 ? Math.max(4, (item.total / maxVal) * chartH) : 3;
      const x = padLeft + idx * step + (step - barW) / 2;
      const y = padTop + chartH - barH;
      const cls = [
        "chart-bar",
        item.date === todayStr ? "is-today" : "",
        item.total === 0 ? "is-zero" : "",
      ].filter(Boolean).join(" ");

      const showTick = item.day === 1 || item.day % 5 === 0 || item.day === days.length;
      const tick = showTick
        ? `<text x="${x + barW / 2}" y="${height - 8}" text-anchor="middle" font-size="10" fill="var(--text-muted)">${item.day}</text>`
        : "";

      return `
        <rect class="${cls}" x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${barH.toFixed(1)}" rx="4"
          data-date="${item.date}" data-total="${item.total}"></rect>
        ${tick}
      `;
    }).join("");

    wrap.innerHTML = `<svg viewBox="0 0 ${width} ${height}" preserveAspectRatio="none">${defs}${gridLines}${avgLine}${bars}</svg>`;

    wrap.querySelectorAll(".chart-bar").forEach((bar) => {
      bar.addEventListener("mouseenter", () => {
        const dt = formatDisplayDate(bar.dataset.date);
        const amt = fmtINR(bar.dataset.total);
        $("chartReadout").textContent = `${dt}: ${amt}`;
      });
    });
  }

  function renderRecentActivity(items) {
    const list = $("recentActivityList");
    if (!items || !items.length) {
      list.innerHTML = `<div class="muted" style="padding:12px 0;">No activity yet. Add your first daily expense or money received above!</div>`;
      return;
    }

    const iconUp = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 19V5M5 12l7-7 7 7"/></svg>`;
    const iconDown = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 5v14M19 12l-7 7-7-7"/></svg>`;

    list.innerHTML = items.map((item) => {
      const isExpense = item.kind === "expense";
      const badgeCls = isExpense ? "expense" : "income";
      const amtCls = isExpense ? "text-danger" : "text-positive";
      const signed = isExpense ? `−${fmtINR(item.amount)}` : `+${fmtINR(item.amount)}`;
      const subParts = [formatDisplayDate(item.date)];
      if (item.kind === "received" && item.subtitle) subParts.push(`Occasion: ${item.subtitle}`);
      if (item.kind === "pocket_money") subParts.push("Monthly Pocket Money");
      if (item.notes) subParts.push(item.notes);

      return `
        <div class="activity-item">
          <div class="activity-left">
            <div class="activity-badge ${badgeCls}">${isExpense ? iconUp : iconDown}</div>
            <div style="min-width:0;">
              <div class="activity-title">${esc(item.title)}</div>
              <div class="activity-meta">${esc(subParts.join(" • "))}</div>
            </div>
          </div>
          <div class="activity-amount ${amtCls}">${signed}</div>
        </div>
      `;
    }).join("");
  }

  // ==================== EXPENSES ====================
  async function loadExpenses() {
    const allMonths = $("expAllMonths").checked;
    const params = new URLSearchParams();
    if (!allMonths && !$("expFrom").value && !$("expTo").value) {
      params.set("month", state.month);
    }
    if ($("expSearch").value.trim()) params.set("search", $("expSearch").value.trim());
    if ($("expFrom").value) params.set("date_from", $("expFrom").value);
    if ($("expTo").value) params.set("date_to", $("expTo").value);
    params.set("sort", $("expSort").value);

    const data = await api(`/api/expenses?${params.toString()}`);
    state.expenses = data.items;
    $("expensesFilterSummary").textContent = `${data.count} ${data.count === 1 ? "expense" : "expenses"} • Total ${fmtINR(data.total)}`;
    renderExpensesTable(data.items);
  }

  function renderExpensesTable(items) {
    const tbody = $("expensesTableBody");
    if (!items.length) {
      tbody.innerHTML = `<tr class="empty-row"><td colspan="5">No expenses found for this filter.</td></tr>`;
      return;
    }
    tbody.innerHTML = items.map((e) => `
      <tr>
        <td>${esc(formatDisplayDate(e.date))}</td>
        <td><strong>${esc(e.name)}</strong></td>
        <td class="muted">${esc(e.notes || "—")}</td>
        <td class="num text-danger"><strong>−${fmtINR(e.amount)}</strong></td>
        <td class="actions">
          <button class="btn-ghost btn-xs" data-edit-exp="${e.id}">Edit</button>
          <button class="btn-danger btn-xs" data-del-exp="${e.id}">Delete</button>
        </td>
      </tr>
    `).join("");

    tbody.querySelectorAll("[data-edit-exp]").forEach((btn) => {
      btn.addEventListener("click", () => openExpenseModal(items.find((x) => x.id === Number(btn.dataset.editExp))));
    });
    tbody.querySelectorAll("[data-del-exp]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!confirm("Delete this expense?")) return;
        try {
          await api(`/api/expenses/${btn.dataset.delExp}`, { method: "DELETE" });
          toast("Expense deleted", "success");
          await refreshWalletViews();
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
  }

  function openExpenseModal(existing = null) {
    const isEdit = Boolean(existing);
    openModal(isEdit ? "Edit Expense" : "Log Daily Expense", `
      <form id="modalExpenseForm" class="form-stack">
        <div class="form-row-2">
          <div class="field">
            <label for="mExpAmount">Amount (₹) *</label>
            <input type="number" id="mExpAmount" step="0.01" min="0.01" value="${isEdit ? esc(existing.amount) : ""}" required />
          </div>
          <div class="field">
            <label for="mExpDate">Date *</label>
            <input type="date" id="mExpDate" value="${isEdit ? esc(existing.date) : todayISO()}" required />
          </div>
        </div>
        <div class="field">
          <label for="mExpName">Name *</label>
          <input type="text" id="mExpName" maxlength="120" value="${isEdit ? esc(existing.name) : ""}" required />
        </div>
        <div class="field">
          <label for="mExpNotes">Notes</label>
          <input type="text" id="mExpNotes" maxlength="500" value="${isEdit ? esc(existing.notes) : ""}" />
        </div>
        <button type="submit" class="btn-primary btn-full">${isEdit ? "Update Expense" : "Save Expense"}</button>
      </form>
    `);

    $("modalExpenseForm").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const payload = {
        amount: $("mExpAmount").value,
        date: $("mExpDate").value,
        name: $("mExpName").value,
        notes: $("mExpNotes").value,
      };
      try {
        if (isEdit) {
          await api(`/api/expenses/${existing.id}`, { method: "PUT", body: JSON.stringify(payload) });
          toast("Expense updated", "success");
        } else {
          await api("/api/expenses", { method: "POST", body: JSON.stringify(payload) });
          toast("Expense added", "success");
        }
        closeModal();
        await refreshWalletViews();
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  // ==================== WALLET & MONEY RECEIVED ====================
  async function loadWalletTab() {
    const [creditsData, recData] = await Promise.all([
      api("/api/pocket-money/credits"),
      api(`/api/money-received?${new URLSearchParams({
        ...( $("recAllMonths").checked ? {} : { month: state.month } ),
        ...( $("recSearch").value.trim() ? { search: $("recSearch").value.trim() } : {} ),
      }).toString()}`),
    ]);
    state.pmCredits = creditsData.items;
    state.received = recData.items;
    renderPocketMoneyCredits(creditsData.items);
    $("receivedSummary").textContent = `${recData.count} ${recData.count === 1 ? "entry" : "entries"} • Total ${fmtINR(recData.total)}`;
    renderReceivedTable(recData.items);
  }

  function renderPocketMoneyCredits(items) {
    const tbody = $("pmCreditsBody");
    if (!items.length) {
      tbody.innerHTML = `<tr class="empty-row"><td colspan="5">No pocket money credits recorded yet.</td></tr>`;
      return;
    }
    tbody.innerHTML = items.map((c) => `
      <tr>
        <td><strong>${esc(formatMonthLabel(c.year_month))}</strong></td>
        <td>${esc(formatDisplayDate(c.credit_date))}</td>
        <td class="muted">${esc(c.notes || "—")}</td>
        <td class="num text-positive"><strong>+${fmtINR(c.amount)}</strong></td>
        <td class="actions">
          <button class="btn-danger btn-xs" data-del-pm="${c.id}">Remove</button>
        </td>
      </tr>
    `).join("");

    tbody.querySelectorAll("[data-del-pm]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!confirm("Remove this pocket money credit?")) return;
        try {
          await api(`/api/pocket-money/credits/${btn.dataset.delPm}`, { method: "DELETE" });
          toast("Pocket money credit removed", "success");
          await refreshWalletViews();
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
  }

  function renderReceivedTable(items) {
    const tbody = $("receivedTableBody");
    if (!items.length) {
      tbody.innerHTML = `<tr class="empty-row"><td colspan="6">No money received entries yet.</td></tr>`;
      return;
    }
    tbody.innerHTML = items.map((r) => `
      <tr>
        <td>${esc(formatDisplayDate(r.date))}</td>
        <td>
          <div class="person-cell">
            <span class="avatar-circle">${esc(initials(r.from_whom))}</span>
            <strong>${esc(r.from_whom)}</strong>
          </div>
        </td>
        <td><span class="occasion-pill">${esc(r.occasion)}</span></td>
        <td class="muted">${esc(r.notes || "—")}</td>
        <td class="num text-positive"><strong>+${fmtINR(r.amount)}</strong></td>
        <td class="actions">
          <button class="btn-ghost btn-xs" data-edit-rec="${r.id}">Edit</button>
          <button class="btn-danger btn-xs" data-del-rec="${r.id}">Delete</button>
        </td>
      </tr>
    `).join("");

    tbody.querySelectorAll("[data-edit-rec]").forEach((btn) => {
      btn.addEventListener("click", () => openReceivedModal(items.find((x) => x.id === Number(btn.dataset.editRec))));
    });
    tbody.querySelectorAll("[data-del-rec]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!confirm("Delete this money received entry?")) return;
        try {
          await api(`/api/money-received/${btn.dataset.delRec}`, { method: "DELETE" });
          toast("Entry deleted", "success");
          await refreshWalletViews();
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
  }

  function openReceivedModal(existing = null) {
    const isEdit = Boolean(existing);
    openModal(isEdit ? "Edit Money Received" : "Add Money Received", `
      <form id="modalReceivedForm" class="form-stack">
        <div class="form-row-2">
          <div class="field">
            <label for="mRecAmount">Amount (₹) *</label>
            <input type="number" id="mRecAmount" step="0.01" min="0.01" value="${isEdit ? esc(existing.amount) : ""}" required />
          </div>
          <div class="field">
            <label for="mRecDate">Date *</label>
            <input type="date" id="mRecDate" value="${isEdit ? esc(existing.date) : todayISO()}" required />
          </div>
        </div>
        <div class="form-row-2">
          <div class="field">
            <label for="mRecFrom">From Whom *</label>
            <input type="text" id="mRecFrom" maxlength="100" value="${isEdit ? esc(existing.from_whom) : ""}" required />
          </div>
          <div class="field">
            <label for="mRecOccasion">Occasion *</label>
            <input type="text" id="mRecOccasion" maxlength="120" value="${isEdit ? esc(existing.occasion) : ""}" required />
          </div>
        </div>
        <div class="field">
          <label for="mRecNotes">Notes</label>
          <input type="text" id="mRecNotes" maxlength="500" value="${isEdit ? esc(existing.notes) : ""}" />
        </div>
        <button type="submit" class="btn-success btn-full">${isEdit ? "Update Entry" : "Add Money to Wallet"}</button>
      </form>
    `);

    $("modalReceivedForm").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const payload = {
        amount: $("mRecAmount").value,
        date: $("mRecDate").value,
        from_whom: $("mRecFrom").value,
        occasion: $("mRecOccasion").value,
        notes: $("mRecNotes").value,
      };
      try {
        if (isEdit) {
          await api(`/api/money-received/${existing.id}`, { method: "PUT", body: JSON.stringify(payload) });
          toast("Entry updated", "success");
        } else {
          await api("/api/money-received", { method: "POST", body: JSON.stringify(payload) });
          toast("Money added to wallet", "success");
        }
        closeModal();
        await refreshWalletViews();
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  // ==================== STOCK PORTFOLIO (NSE / BSE) ====================
  async function loadStocks(forceRefresh = false) {
    const spinner = $("refreshSpinner");
    spinner.classList.remove("hidden");
    $("btnRefreshStocks").disabled = true;
    try {
      const data = await api(`/api/stocks?refresh=${forceRefresh ? "1" : "0"}`);
      state.stocksData = data;
      renderStocksSummary(data.summary);
      renderAllocation(data.holdings);
      renderStocksTable();
    } catch (err) {
      toast(err.message, "error");
    } finally {
      spinner.classList.add("hidden");
      $("btnRefreshStocks").disabled = false;
    }
  }

  function renderStocksSummary(s) {
    if (!s) return;
    $("stocksLastUpdated").textContent = `Updated ${s.last_updated}`;
    $("stockTotalInvested").textContent = fmtINR(s.total_invested);
    $("stockHoldingsCount").textContent = `${s.count} ${s.count === 1 ? "entry" : "entries"}`;
    $("navStockCount").textContent = s.count > 0 ? String(s.count) : "NSE";
    $("stockTotalCurrent").textContent = fmtINR(s.total_current_value);

    if (s.count === 0) {
      $("stockLiveStatus").textContent = "Add your first NSE/BSE stock below";
    } else if (s.error_count > 0) {
      $("stockLiveStatus").textContent = `${s.live_count} live • ${s.error_count} unavailable`;
    } else {
      $("stockLiveStatus").textContent = `${s.live_count} live quotes fetched`;
    }

    const pnlEl = $("stockTotalPnl");
    pnlEl.textContent = fmtSignedINR(s.total_pnl);
    pnlEl.className = `stat-val ${s.total_pnl >= 0 ? "text-positive" : "text-danger"}`;
    const pnlPctEl = $("stockTotalPnlPct");
    pnlPctEl.textContent = `${s.total_pnl_pct >= 0 ? "+" : ""}${s.total_pnl_pct.toFixed(2)}%`;
    pnlPctEl.className = `stat-chip ${s.total_pnl >= 0 ? "positive" : "danger"}`;

    const dayEl = $("stockDayPnl");
    dayEl.textContent = fmtSignedINR(s.total_day_change);
    dayEl.className = `stat-val ${s.total_day_change >= 0 ? "text-positive" : "text-danger"}`;
    const dayPctEl = $("stockDayPnlPct");
    dayPctEl.textContent = `${s.total_day_change_pct >= 0 ? "+" : ""}${s.total_day_change_pct.toFixed(2)}%`;
    dayPctEl.className = `stat-chip ${s.total_day_change >= 0 ? "positive" : "danger"}`;

    // Sync Overview stock KPI card
    $("kpiStockCurrent").textContent = fmtINR(s.total_current_value);
    const ovPct = $("kpiStockPnlPct");
    ovPct.textContent = `${s.total_pnl_pct >= 0 ? "+" : ""}${s.total_pnl_pct.toFixed(2)}%`;
    ovPct.className = `stat-chip ${s.total_pnl >= 0 ? "positive" : "danger"}`;
    $("kpiStockPnlVal").textContent = `P&L: ${fmtSignedINR(s.total_pnl)} • Separate`;
  }

  function renderAllocation(holdings) {
    const card = $("allocationCard");
    if (!holdings || !holdings.length) {
      card.classList.add("hidden");
      return;
    }

    const bySym = new Map();
    let grandTotal = 0;
    for (const h of holdings) {
      const val = h.current_value !== null ? Number(h.current_value) : Number(h.invested);
      grandTotal += val;
      bySym.set(h.symbol, (bySym.get(h.symbol) || 0) + val);
    }
    if (grandTotal <= 0) {
      card.classList.add("hidden");
      return;
    }

    card.classList.remove("hidden");
    const sorted = Array.from(bySym.entries()).sort((a, b) => b[1] - a[1]);

    $("allocBar").innerHTML = sorted.map(([sym, val], idx) => {
      const pct = (val / grandTotal) * 100;
      const color = ALLOC_COLORS[idx % ALLOC_COLORS.length];
      return `<div class="alloc-seg" style="width:${pct.toFixed(2)}%;background:${color};" title="${esc(sym)}: ${pct.toFixed(1)}%"></div>`;
    }).join("");

    $("allocLegend").innerHTML = sorted.map(([sym, val], idx) => {
      const pct = (val / grandTotal) * 100;
      const color = ALLOC_COLORS[idx % ALLOC_COLORS.length];
      return `
        <span class="alloc-item">
          <span class="alloc-swatch" style="background:${color};"></span>
          <strong>${esc(sym)}</strong> ${pct.toFixed(1)}%
        </span>
      `;
    }).join("");
  }

  function renderStocksTable() {
    const thead = $("stocksTableHead");
    const tbody = $("stocksTableBody");
    const holdings = state.stocksData.holdings || [];

    if (state.stockView === "grouped") {
      thead.innerHTML = `
        <tr>
          <th>Stock</th>
          <th class="num">Total Qty</th>
          <th class="num">Avg Buy</th>
          <th class="num">Live Price</th>
          <th class="num">Invested</th>
          <th class="num">Current Value</th>
          <th class="num">Total P&amp;L</th>
        </tr>
      `;
      if (!holdings.length) {
        tbody.innerHTML = `<tr class="empty-row"><td colspan="7">No stock holdings yet.</td></tr>`;
        return;
      }

      const map = new Map();
      for (const h of holdings) {
        const key = h.yahoo_symbol;
        if (!map.has(key)) {
          map.set(key, {
            symbol: h.symbol,
            exchange: h.exchange,
            company_name: h.company_name,
            qty: 0,
            invested: 0,
            live_price: h.live_price,
            day_change_pct: h.day_change_pct,
            quote_error: h.quote_error,
          });
        }
        const g = map.get(key);
        g.qty += Number(h.quantity);
        g.invested += Number(h.invested);
      }

      tbody.innerHTML = Array.from(map.values()).map((g) => {
        const avgBuy = g.qty > 0 ? g.invested / g.qty : 0;
        const hasLive = g.live_price !== null;
        const curVal = hasLive ? g.qty * g.live_price : null;
        const pnl = hasLive ? curVal - g.invested : null;
        const pnlPct = hasLive && g.invested > 0 ? (pnl / g.invested) * 100 : null;
        const pnlCls = pnl !== null ? (pnl >= 0 ? "text-positive" : "text-danger") : "";

        return `
          <tr>
            <td>
              <div class="stock-cell-flex">
                <span class="avatar-circle">${esc(g.symbol.slice(0, 2))}</span>
                <div>
                  <div class="stock-sym-row">${esc(g.symbol)} <span class="exch-badge">${esc(g.exchange)}</span></div>
                  <span class="muted" style="font-size:12px;">${esc(g.company_name)}</span>
                </div>
              </div>
            </td>
            <td class="num">${g.qty}</td>
            <td class="num">${fmtINR(avgBuy)}</td>
            <td class="num">
              ${hasLive ? `<strong>${fmtINR(g.live_price)}</strong><div class="${g.day_change_pct >= 0 ? "text-positive" : "text-danger"}" style="font-size:11.5px;">${g.day_change_pct >= 0 ? "+" : ""}${g.day_change_pct.toFixed(2)}% today</div>` : `<span class="muted" title="${esc(g.quote_error || "")}">Unavailable</span>`}
            </td>
            <td class="num">${fmtINR(g.invested)}</td>
            <td class="num">${hasLive ? fmtINR(curVal) : "—"}</td>
            <td class="num ${pnlCls}">
              ${pnl !== null ? `<strong>${fmtSignedINR(pnl)}</strong><div style="font-size:11.5px;">${pnlPct >= 0 ? "+" : ""}${pnlPct.toFixed(2)}%</div>` : "—"}
            </td>
          </tr>
        `;
      }).join("");
      return;
    }

    thead.innerHTML = `
      <tr>
        <th>Stock</th>
        <th>Buy Date</th>
        <th class="num">Qty</th>
        <th class="num">Buy Price</th>
        <th class="num">Live Price</th>
        <th class="num">Invested</th>
        <th class="num">Current Value</th>
        <th class="num">P&amp;L</th>
        <th>Notes</th>
        <th class="actions">Actions</th>
      </tr>
    `;

    if (!holdings.length) {
      tbody.innerHTML = `<tr class="empty-row"><td colspan="10">No stock entries yet. Add your NSE/BSE shares above!</td></tr>`;
      return;
    }

    tbody.innerHTML = holdings.map((h) => {
      const hasLive = h.live_price !== null;
      const pnlCls = h.pnl !== null ? (h.pnl >= 0 ? "text-positive" : "text-danger") : "";
      return `
        <tr>
          <td>
            <div class="stock-cell-flex">
              <span class="avatar-circle">${esc(h.symbol.slice(0, 2))}</span>
              <div>
                <div class="stock-sym-row">${esc(h.symbol)} <span class="exch-badge">${esc(h.exchange)}</span></div>
                <span class="muted" style="font-size:12px;">${esc(h.company_name)}</span>
              </div>
            </div>
          </td>
          <td>${esc(formatDisplayDate(h.buy_date))}</td>
          <td class="num">${h.quantity}</td>
          <td class="num">${fmtINR(h.buy_price)}</td>
          <td class="num">
            ${hasLive ? `<strong>${fmtINR(h.live_price)}</strong><div class="${h.day_change_pct >= 0 ? "text-positive" : "text-danger"}" style="font-size:11.5px;">${h.day_change_pct >= 0 ? "+" : ""}${h.day_change_pct.toFixed(2)}% today</div>` : `<span class="muted" title="${esc(h.quote_error || "")}">Unavailable</span>`}
          </td>
          <td class="num">${fmtINR(h.invested)}</td>
          <td class="num">${hasLive ? fmtINR(h.current_value) : "—"}</td>
          <td class="num ${pnlCls}">
            ${h.pnl !== null ? `<strong>${fmtSignedINR(h.pnl)}</strong><div style="font-size:11.5px;">${h.pnl_pct >= 0 ? "+" : ""}${h.pnl_pct.toFixed(2)}%</div>` : "—"}
          </td>
          <td class="muted">${esc(h.notes || "—")}</td>
          <td class="actions">
            <button class="btn-ghost btn-xs" data-edit-stk="${h.id}">Edit</button>
            <button class="btn-danger btn-xs" data-del-stk="${h.id}">Delete</button>
          </td>
        </tr>
      `;
    }).join("");

    tbody.querySelectorAll("[data-edit-stk]").forEach((btn) => {
      btn.addEventListener("click", () => openStockModal(holdings.find((x) => x.id === Number(btn.dataset.editStk))));
    });
    tbody.querySelectorAll("[data-del-stk]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!confirm("Delete this stock entry?")) return;
        try {
          await api(`/api/stocks/${btn.dataset.delStk}`, { method: "DELETE" });
          toast("Stock entry deleted", "success");
          await loadStocks(false);
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
  }

  function openStockModal(existing) {
    openModal(`Edit ${existing.symbol} (${existing.exchange})`, `
      <form id="modalStockForm" class="form-stack">
        <div class="form-row-2">
          <div class="field">
            <label for="mStkSymbol">Symbol *</label>
            <input type="text" id="mStkSymbol" value="${esc(existing.symbol)}" required />
          </div>
          <div class="field">
            <label for="mStkExch">Exchange *</label>
            <select id="mStkExch">
              <option value="NSE" ${existing.exchange === "NSE" ? "selected" : ""}>NSE (.NS)</option>
              <option value="BSE" ${existing.exchange === "BSE" ? "selected" : ""}>BSE (.BO)</option>
            </select>
          </div>
        </div>
        <div class="form-row-2">
          <div class="field">
            <label for="mStkQty">Quantity *</label>
            <input type="number" id="mStkQty" step="0.01" min="0.01" value="${esc(existing.quantity)}" required />
          </div>
          <div class="field">
            <label for="mStkPrice">Buy Price (₹) *</label>
            <input type="number" id="mStkPrice" step="0.01" min="0.01" value="${esc(existing.buy_price)}" required />
          </div>
        </div>
        <div class="field">
          <label for="mStkDate">Buy Date *</label>
          <input type="date" id="mStkDate" value="${esc(existing.buy_date)}" required />
        </div>
        <div class="field">
          <label for="mStkNotes">Notes</label>
          <input type="text" id="mStkNotes" maxlength="500" value="${esc(existing.notes)}" />
        </div>
        <button type="submit" class="btn-primary btn-full">Update Share Entry</button>
      </form>
    `);

    $("modalStockForm").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      try {
        await api(`/api/stocks/${existing.id}`, {
          method: "PUT",
          body: JSON.stringify({
            symbol: $("mStkSymbol").value,
            exchange: $("mStkExch").value,
            quantity: $("mStkQty").value,
            buy_price: $("mStkPrice").value,
            buy_date: $("mStkDate").value,
            notes: $("mStkNotes").value,
          }),
        });
        toast("Stock entry updated", "success");
        closeModal();
        await loadStocks(false);
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  function setStockExchangeUI(exch) {
    $("stkExchange").value = exch;
    $("stkExchangeToggle").querySelectorAll(".seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.exch === exch);
    });
  }

  // ==================== REFRESH HELPERS ====================
  async function refreshWalletViews() {
    await loadDashboard();
    if (state.activeTab === "expenses") await loadExpenses();
    if (state.activeTab === "wallet") await loadWalletTab();
  }

  // ==================== EVENT WIRING ====================
  function bindEvents() {
    document.querySelectorAll("[data-tab]").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });
    document.querySelectorAll("[data-nav]").forEach((el) => {
      el.addEventListener("click", () => switchTab(el.dataset.nav));
    });
    $("cardGoStocks").addEventListener("click", () => switchTab("stocks"));
    $("btnHeaderAddExpense").addEventListener("click", () => openExpenseModal(null));
    $("btnQuickOpening").addEventListener("click", () => {
      switchTab("wallet");
      setTimeout(() => $("openingBalanceInput").focus(), 60);
    });

    $("btnDesktopShortcut").addEventListener("click", async () => {
      try {
        const res = await api("/api/desktop-shortcut", { method: "POST", body: "{}" });
        toast(`Desktop icon added: ${res.path}`, "success");
      } catch (err) {
        toast(err.message, "error");
      }
    });

    // Month switcher
    $("btnPrevMonth").addEventListener("click", async () => {
      state.month = shiftMonth(state.month, -1);
      updateMonthUI();
      await refreshWalletViews();
    });
    $("btnNextMonth").addEventListener("click", async () => {
      state.month = shiftMonth(state.month, 1);
      updateMonthUI();
      await refreshWalletViews();
    });
    $("btnTodayMonth").addEventListener("click", async () => {
      state.month = currentMonthISO();
      updateMonthUI();
      await refreshWalletViews();
    });

    // Quick entry mode toggle
    $("quickEntrySwitch").querySelectorAll(".seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        $("quickEntrySwitch").querySelectorAll(".seg-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        const isExp = btn.dataset.mode === "expense";
        $("quickExpenseForm").classList.toggle("hidden", !isExp);
        $("quickReceivedForm").classList.toggle("hidden", isExp);
      });
    });

    // Quick Expense Form
    $("quickExpenseForm").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      try {
        await api("/api/expenses", {
          method: "POST",
          body: JSON.stringify({
            amount: $("expAmount").value,
            name: $("expName").value,
            date: $("expDate").value,
            notes: $("expNotes").value,
          }),
        });
        $("expAmount").value = "";
        $("expName").value = "";
        $("expNotes").value = "";
        toast("Expense saved", "success");
        await refreshWalletViews();
      } catch (err) {
        toast(err.message, "error");
      }
    });

    // Quick Money Received Form
    $("quickReceivedForm").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      try {
        await api("/api/money-received", {
          method: "POST",
          body: JSON.stringify({
            amount: $("recAmount").value,
            from_whom: $("recFrom").value,
            occasion: $("recOccasion").value,
            date: $("recDate").value,
            notes: $("recNotes").value,
          }),
        });
        $("recAmount").value = "";
        $("recFrom").value = "";
        $("recOccasion").value = "";
        $("recNotes").value = "";
        toast("Money added to wallet", "success");
        await refreshWalletViews();
      } catch (err) {
        toast(err.message, "error");
      }
    });

    // Expenses Tab filters
    let expDebounce = null;
    $("expSearch").addEventListener("input", () => {
      clearTimeout(expDebounce);
      expDebounce = setTimeout(loadExpenses, 220);
    });
    ["expFrom", "expTo", "expSort", "expAllMonths"].forEach((id) => {
      $(id).addEventListener("change", loadExpenses);
    });
    $("btnResetExpFilters").addEventListener("click", () => {
      $("expSearch").value = "";
      $("expFrom").value = "";
      $("expTo").value = "";
      $("expSort").value = "date_desc";
      $("expAllMonths").checked = false;
      loadExpenses();
    });
    $("btnOpenAddExpense").addEventListener("click", () => openExpenseModal(null));

    // Wallet Tab
    $("openingBalanceForm").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      try {
        await api("/api/settings/opening-balance", {
          method: "PUT",
          body: JSON.stringify({ opening_balance: $("openingBalanceInput").value }),
        });
        toast("Opening balance updated", "success");
        await refreshWalletViews();
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $("pocketMoneyForm").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      try {
        await api("/api/settings/pocket-money", {
          method: "PUT",
          body: JSON.stringify({
            amount: $("pmAmount").value,
            day: $("pmDay").value,
            enabled: $("pmEnabled").checked,
          }),
        });
        toast("Pocket money settings saved", "success");
        await refreshWalletViews();
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $("btnCreditNow").addEventListener("click", async () => {
      try {
        await api("/api/pocket-money/credit-now", { method: "POST", body: "{}" });
        toast("Pocket money credited for this month", "success");
        await refreshWalletViews();
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $("btnOpenAddReceived").addEventListener("click", () => openReceivedModal(null));
    let recDebounce = null;
    $("recSearch").addEventListener("input", () => {
      clearTimeout(recDebounce);
      recDebounce = setTimeout(loadWalletTab, 220);
    });
    $("recAllMonths").addEventListener("change", loadWalletTab);

    // Stocks Tab
    $("stkExchangeToggle").querySelectorAll(".seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => setStockExchangeUI(btn.dataset.exch));
    });

    $("stockViewSwitch").querySelectorAll(".seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        $("stockViewSwitch").querySelectorAll(".seg-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.stockView = btn.dataset.view;
        renderStocksTable();
      });
    });

    // Stock autocomplete search
    let stkDebounce = null;
    $("stkSymbol").addEventListener("input", () => {
      $("stkCompanyName").value = "";
      clearTimeout(stkDebounce);
      const q = $("stkSymbol").value.trim();
      if (q.length < 2) {
        $("stkSuggestions").classList.add("hidden");
        return;
      }
      stkDebounce = setTimeout(async () => {
        try {
          const data = await api(`/api/stocks/search?q=${encodeURIComponent(q)}`);
          const box = $("stkSuggestions");
          if (!data.results || !data.results.length) {
            box.classList.add("hidden");
            return;
          }
          box.innerHTML = data.results.map((item) => `
            <div class="autocomplete-item" data-sym="${esc(item.symbol)}" data-exch="${esc(item.exchange)}" data-name="${esc(item.name)}">
              <span><strong>${esc(item.symbol)}</strong> <span class="muted">${esc(item.name)}</span></span>
              <span class="exch-badge">${esc(item.exchange)}</span>
            </div>
          `).join("");
          box.classList.remove("hidden");
          box.querySelectorAll(".autocomplete-item").forEach((el) => {
            el.addEventListener("click", () => {
              $("stkSymbol").value = el.dataset.sym;
              $("stkCompanyName").value = el.dataset.name;
              setStockExchangeUI(el.dataset.exch);
              box.classList.add("hidden");
            });
          });
        } catch {
          $("stkSuggestions").classList.add("hidden");
        }
      }, 280);
    });

    document.addEventListener("click", (ev) => {
      if (!ev.target.closest(".autocomplete-wrap")) {
        $("stkSuggestions").classList.add("hidden");
      }
    });

    $("btnFetchSpotPrice").addEventListener("click", async () => {
      const sym = $("stkSymbol").value.trim();
      const exch = $("stkExchange").value;
      if (!sym) {
        toast("Enter a stock symbol first", "error");
        return;
      }
      try {
        const quote = await api(
          `/api/stocks/quote?symbol=${encodeURIComponent(sym)}&exchange=${encodeURIComponent(exch)}`
        );
        if (!quote.ok) {
          toast(quote.error || "Could not fetch quote", "error");
          return;
        }
        $("stkBuyPrice").value = quote.live_price;
        if (quote.company_name) $("stkCompanyName").value = quote.company_name;
        toast(`${quote.yahoo_symbol}: ${fmtINR(quote.live_price)}`, "success");
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $("addStockForm").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      try {
        await api("/api/stocks", {
          method: "POST",
          body: JSON.stringify({
            symbol: $("stkSymbol").value,
            exchange: $("stkExchange").value,
            company_name: $("stkCompanyName").value,
            quantity: $("stkQty").value,
            buy_price: $("stkBuyPrice").value,
            buy_date: $("stkBuyDate").value,
            notes: $("stkNotes").value,
          }),
        });
        $("stkSymbol").value = "";
        $("stkCompanyName").value = "";
        $("stkQty").value = "";
        $("stkBuyPrice").value = "";
        $("stkNotes").value = "";
        toast("Share entry added", "success");
        await loadStocks(true);
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $("btnRefreshStocks").addEventListener("click", () => loadStocks(true));

    $("stockAutoRefresh").addEventListener("change", () => {
      clearInterval(state.autoRefreshTimer);
      state.autoRefreshTimer = null;
      if ($("stockAutoRefresh").checked) {
        state.autoRefreshTimer = setInterval(() => {
          if (state.activeTab === "stocks") loadStocks(true);
        }, 60000);
        toast("Live price auto-refresh enabled (60s)", "info");
      }
    });

    $("btnCloseModal").addEventListener("click", closeModal);
    $("modalBackdrop").addEventListener("click", (ev) => {
      if (ev.target === $("modalBackdrop")) closeModal();
    });
    document.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape") closeModal();
    });
  }

  // ==================== INIT ====================
  async function init() {
    initTheme();
    const today = todayISO();
    $("expDate").value = today;
    $("recDate").value = today;
    $("stkBuyDate").value = today;
    updateMonthUI();
    bindEvents();

    try {
      await Promise.all([loadDashboard(), loadStocks(false)]);
    } catch (err) {
      toast(err.message, "error");
    }
  }

  init();
})();
