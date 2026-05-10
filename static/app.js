/* Day 8. Ledger.
   Vanilla JS, no frameworks. CSRF double-submit, AbortController on
   form submit so a second click cancels the first. Renders a single-
   column flow: hero number, donut + progress-bar split, ledger lists.
*/
"use strict";

(() => {

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  // Per-category fill colour. Vivid, chart-friendly, mapped to the
  // matplotlib palette in chart.py so the inline SVG donut and the
  // server-rendered PNG agree.
  const CAT_COLOURS = {
    "Housing":        "#60A5FA",
    "Bills":          "#4DA8FF",
    "Food":           "#22D3A0",
    "Transport":      "#A3E635",
    "Entertainment":  "#FCD34D",
    "Subscriptions":  "#FFA660",
    "Shopping":       "#FF6B7A",
    "Savings":        "#94A3B8",
    "Income":         "#10B981",
    "Health":         "#B58CFF",
    "Travel":         "#5EEAD4",
    "Personal Care":  "#FF85C5",
    "Cash":           "#9CA3AF",
    "Fees":           "#DC2626",
    "Transfers":      "#6B7280",
    "Uncategorised":  "#475569",
  };

  // Tiny SVG icon for each category. The icons are inline so we
  // don't pull anything from a CDN; they pick up `currentColor` so
  // the per-category colour applies automatically.
  const CAT_ICONS = {
    "Housing":       '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 12l9-9 9 9"/><path d="M5 10v10h14V10"/></svg>',
    "Bills":         '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M9 13h6M9 17h4"/></svg>',
    "Food":          '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 11h18l-1 9H4z"/><path d="M12 2v6M9 4v4M15 4v4"/></svg>',
    "Transport":     '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="3" width="16" height="14" rx="2"/><path d="M8 21l-2-4M16 21l2-4M4 11h16"/><circle cx="8" cy="13" r="1.2"/><circle cx="16" cy="13" r="1.2"/></svg>',
    "Entertainment": '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polygon points="6 4 20 12 6 20 6 4"/></svg>',
    "Subscriptions": '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>',
    "Shopping":      '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 8h14l-1.4 11H6.4z"/><path d="M9 8a3 3 0 1 1 6 0"/></svg>',
    "Savings":       '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M19 5H5a2 2 0 0 0-2 2v3l2 1v6a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-6l2-1V7a2 2 0 0 0-2-2z"/><circle cx="16" cy="11" r="1.2"/></svg>',
    "Income":        '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 19V5"/><path d="M5 12l7-7 7 7"/></svg>',
    "Health":        '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 21s-7-4.5-7-11a5 5 0 0 1 9-3 5 5 0 0 1 9 3c0 6.5-7 11-7 11z" transform="translate(-2 0)"/></svg>',
    "Travel":        '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12l9-3 11 3-11 3-9-3z"/><path d="M11 9l1.5-5M11 15l1.5 5"/></svg>',
    "Personal Care": '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="9" r="4"/><path d="M5 21c0-4 3-7 7-7s7 3 7 7"/></svg>',
    "Cash":          '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="6" width="20" height="12" rx="2"/><circle cx="12" cy="12" r="2.4"/></svg>',
    "Fees":          '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 8v4M12 16h.01"/></svg>',
    "Transfers":     '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M16 3l4 4-4 4M8 21l-4-4 4-4M20 7H8M4 17h12"/></svg>',
    "Uncategorised": '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M9.5 9a2.5 2.5 0 1 1 5 0c0 1.7-2.5 2-2.5 4M12 17h.01"/></svg>',
  };

  // ───── helpers ────────────────────────────────────────────────────

  function show(el) {
    if (!el) return;
    el.classList.remove("hidden");
    el.removeAttribute("hidden");
  }
  function hide(el) {
    if (!el) return;
    el.classList.add("hidden");
    el.setAttribute("hidden", "");
  }

  function csrfToken() {
    const m = document.cookie.match(/(?:^|;\s*)csrf_token=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : "";
  }

  function gbp(n, opts = {}) {
    if (n === null || n === undefined || n === "" || isNaN(n)) return "£-";
    const v = Number(n);
    const sign = v < 0 ? "-" : "";
    const abs = Math.abs(v);
    const fmt = abs >= 100 || opts.exact
      ? abs.toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
      : abs.toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    return `${sign}£${fmt}`;
  }

  function gbpShort(n) {
    if (n === null || n === undefined || isNaN(n)) return "£-";
    const v = Number(n);
    const sign = v < 0 ? "-" : "";
    const abs = Math.abs(v);
    if (abs >= 1000) return `${sign}£${(abs / 1000).toFixed(1)}k`;
    return `${sign}£${abs.toFixed(0)}`;
  }

  function pct(n) {
    if (n === null || n === undefined || isNaN(n)) return "-";
    return `${(Number(n) * 100).toFixed(1)}%`;
  }

  function escapeHtml(s) {
    if (s === null || s === undefined) return "";
    return String(s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function setStatus(msg, kind = "") {
    const el = $("#run-status");
    el.textContent = msg || "";
    el.className = "run-status" + (kind ? " " + kind : "");
  }

  // Smoothly count a number from `start` to `end` over `duration` ms
  // and feed each frame into `format(value)` -> string. Used for the
  // hero "money spent" reveal so the number rolls up rather than just
  // popping into place.
  function animateNumber(el, start, end, duration, format) {
    if (!el) return;
    const t0 = performance.now();
    function frame(now) {
      const t = Math.min((now - t0) / duration, 1);
      // ease-out cubic
      const eased = 1 - Math.pow(1 - t, 3);
      const value = start + (end - start) * eased;
      el.textContent = format(value);
      if (t < 1) requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  }

  // Initials avatar background. Hashes the merchant name to pick a
  // colour from the same palette as the chart, so a merchant always
  // gets the same colour. Returns {bg, fg, initials}.
  function avatarFor(merchant) {
    const m = (merchant || "").trim();
    const initials = m.split(/[\s.\-_*]+/)
      .filter(Boolean)
      .slice(0, 2)
      .map(p => p[0])
      .join("")
      .toUpperCase()
      .slice(0, 2) || "?";
    let h = 0;
    for (let i = 0; i < m.length; i++) h = (h * 31 + m.charCodeAt(i)) >>> 0;
    const palette = [
      "#FF6B7A", "#FFA660", "#FCD34D", "#22D3A0", "#4DA8FF",
      "#B58CFF", "#FF85C5", "#5EEAD4", "#A3E635", "#10B981",
    ];
    return { bg: palette[h % palette.length], initials };
  }

  // ───── source toggle ─────────────────────────────────────────────

  function refreshSourceCards() {
    const v = (document.querySelector('input[name="source"]:checked') || {}).value || "samples";
    if (v === "samples") {
      show($("#sample-card"));
      hide($("#upload-card"));
    } else {
      hide($("#sample-card"));
      show($("#upload-card"));
    }
  }
  $$('input[name="source"]').forEach(r => r.addEventListener("change", refreshSourceCards));
  refreshSourceCards();

  // ───── drag and drop ─────────────────────────────────────────────

  function fmtBytes(n) {
    if (n < 1024) return `${n}B`;
    if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)}KB`;
    return `${(n / 1024 / 1024).toFixed(2)}MB`;
  }

  function setUploadFile(file) {
    if (!file) return;
    if (!/\.(csv|pdf)$/i.test(file.name)) {
      setStatus(`only .csv or .pdf files are supported (got ${file.name})`, "error");
      return;
    }
    // Switch the source toggle to "upload" so the form picks the file up.
    const uploadRadio = document.querySelector('input[name="source"][value="upload"]');
    if (uploadRadio) {
      uploadRadio.checked = true;
      refreshSourceCards();
    }
    // Assign the dropped file to the hidden input via DataTransfer.
    const fileInput = $("#file-input");
    if (fileInput) {
      const dt = new DataTransfer();
      dt.items.add(file);
      fileInput.files = dt.files;
    }
    // Update dropzone label to show the picked file.
    const dz = $("#dropzone");
    const dzText = $("#dz-text");
    if (dz && dzText) {
      dz.classList.add("has-file");
      dzText.textContent = `${file.name}  ·  ${fmtBytes(file.size)}`;
    }
    setStatus(`ready: ${file.name}`, "ok");
  }

  // Inline dropzone events
  const dropzone = $("#dropzone");
  if (dropzone) {
    ["dragenter", "dragover"].forEach(evt => {
      dropzone.addEventListener(evt, e => {
        e.preventDefault();
        e.stopPropagation();
        dropzone.classList.add("dragover");
      });
    });
    ["dragleave", "dragend"].forEach(evt => {
      dropzone.addEventListener(evt, e => {
        e.preventDefault();
        e.stopPropagation();
        dropzone.classList.remove("dragover");
      });
    });
    dropzone.addEventListener("drop", e => {
      e.preventDefault();
      e.stopPropagation();
      dropzone.classList.remove("dragover");
      const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
      if (file) setUploadFile(file);
    });
    // When the user picks a file via the file picker
    const fileInput = $("#file-input");
    if (fileInput) {
      fileInput.addEventListener("change", () => {
        const file = fileInput.files && fileInput.files[0];
        if (file) setUploadFile(file);
      });
    }
  }

  // Full-page drag overlay - fires on dragenter at the body level so
  // the user can drop anywhere on the page (not just on the dropzone).
  const overlay = $("#page-drop-overlay");
  let dragDepth = 0;
  if (overlay) {
    window.addEventListener("dragenter", e => {
      // Only treat it as a real file drag (DataTransfer types contains "Files")
      if (!e.dataTransfer || !Array.from(e.dataTransfer.types || []).includes("Files")) return;
      dragDepth++;
      overlay.classList.add("active");
      overlay.removeAttribute("hidden");
    });
    window.addEventListener("dragover", e => {
      if (!e.dataTransfer || !Array.from(e.dataTransfer.types || []).includes("Files")) return;
      e.preventDefault();
    });
    window.addEventListener("dragleave", () => {
      dragDepth = Math.max(0, dragDepth - 1);
      if (dragDepth === 0) {
        overlay.classList.remove("active");
        overlay.setAttribute("hidden", "");
      }
    });
    window.addEventListener("drop", e => {
      e.preventDefault();
      dragDepth = 0;
      overlay.classList.remove("active");
      overlay.setAttribute("hidden", "");
      const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
      if (file) setUploadFile(file);
    });
  }

  // ───── form submit ───────────────────────────────────────────────

  let inflight = null;

  $("#analyse-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (inflight) inflight.abort();
    const ctrl = new AbortController();
    inflight = ctrl;

    setStatus("running...", "");
    const fd = new FormData();
    const source = (document.querySelector('input[name="source"]:checked') || {}).value || "samples";
    if (source === "samples") {
      fd.append("sample_id", $("#sample-select").value);
    } else {
      const file = $("#file-input").files[0];
      if (!file) {
        setStatus("pick a CSV first", "error");
        return;
      }
      fd.append("file", file);
    }
    const label = $("#account-label").value.trim();
    if (label) fd.append("account_label", label);
    if ($("#skip-ai").checked) fd.append("skip_ai", "true");

    try {
      const resp = await fetch("/api/analyse", {
        method: "POST",
        body: fd,
        headers: { "X-CSRF-Token": csrfToken() },
        signal: ctrl.signal,
      });
      const body = await resp.json();
      if (!resp.ok) {
        setStatus(body.error || "analysis failed", "error");
        return;
      }
      setStatus(`done. ${body.headline.transaction_count} transactions in ${body.elapsed_ms}ms`, "ok");
      render(body);
      refreshPulse();
    } catch (err) {
      if (err.name === "AbortError") return;
      setStatus(`error: ${err.message || err}`, "error");
    } finally {
      inflight = null;
    }
  });

  // ───── render ─────────────────────────────────────────────────────

  let currentRunId = null;
  let currentTransactions = [];
  let currentCategoriesEnum = [];

  function render(body) {
    currentRunId = body.run_id;
    currentTransactions = body.transactions || [];
    currentCategoriesEnum = body.categories_enum || [];

    hide($("#empty-state"));
    show($("#result"));

    // Warnings
    const warningsList = $("#warnings-list");
    warningsList.innerHTML = "";
    const allWarnings = (body.warnings || []).concat((body.categorise_stats || {}).warnings || []);
    if (allWarnings.length) {
      allWarnings.forEach(w => {
        const li = document.createElement("li");
        li.textContent = w;
        warningsList.appendChild(li);
      });
      show($("#warnings-card"));
    } else {
      hide($("#warnings-card"));
    }

    // Hero meta
    const md = body.metadata;
    const cs = body.categorise_stats || {};
    $("#hero-account").textContent = md.account_label || "statement";
    $("#hero-period").textContent = `${md.period_start}  →  ${md.period_end}`;
    $("#hero-bank").textContent = (md.bank || "generic").toLowerCase();
    $("#hero-elapsed").textContent = `${body.elapsed_ms}ms`;

    // Hero hero - animated counter on the big number
    const h = body.headline;
    animateNumber(
      $("#hero-num"), 0, h.total_outflow, 900,
      v => gbp(v),
    );
    // Progress bar shows outflow as a proportion of inflow (capped at 110%)
    const ratio = h.total_inflow > 0 ? Math.min(h.total_outflow / h.total_inflow, 1.10) : 1;
    // Defer one frame so the CSS transition kicks in.
    setTimeout(() => { $("#hero-fill").style.width = `${ratio * 100}%`; }, 60);

    animateNumber($("#kpi-inflow"), 0, h.total_inflow, 800, v => gbp(v));
    animateNumber($("#kpi-net"), 0, h.net, 800, v => gbp(v));
    $("#kpi-savings").textContent = h.savings_rate === null ? "n/a" : pct(h.savings_rate);
    $("#kpi-aicost").textContent = `USD ${(cs.ai_cost_usd || 0).toFixed(5)}`;
    const mix = `${cs.rule_count || 0}r  ${cs.ai_count || 0}a  ${cs.income_count || 0}d  ${cs.uncategorised_count || 0}?`;
    $("#kpi-mix").textContent = mix;

    // Inline-SVG donut chart (replaces server-rendered PNG in the UI;
    // PNG is still produced on disk for Excel embedding and download).
    renderDonut(body);

    if (body.downloads.trend_png && (body.monthly || []).length >= 2) {
      $("#trend-img").src = `/api/charts/${body.run_id}/trend.png?cb=${Date.now()}`;
      show($("#trend-card"));
    } else {
      hide($("#trend-card"));
    }

    renderCategoryBars(body);
    renderTopList(body);
    renderRecurringList(body);
    renderClarifyList(body);
    renderTransactionsList(currentTransactions);
    renderDownloads(body);
  }

  // ───── progress-bar category renderer ────────────────────────────

  function renderCategoryBars(body) {
    const list = $("#cats-list");
    list.innerHTML = "";

    const spend = (body.buckets || []).filter(b =>
      !["Income", "Transfers", "Savings"].includes(b.category) && b.outflow_total > 0
    );
    const totalSpend = spend.reduce((sum, b) => sum + b.outflow_total, 0);
    spend.sort((a, b) => b.outflow_total - a.outflow_total);

    spend.forEach((b, i) => {
      const pctOfTotal = totalSpend > 0 ? (b.outflow_total / totalSpend) * 100 : 0;
      const colour = CAT_COLOURS[b.category] || "#94A3B8";
      const icon = CAT_ICONS[b.category] || "";
      const row = document.createElement("div");
      row.className = "bar-row";
      row.innerHTML = `
        <div class="bar-icon" style="color: ${colour}; border-color: ${colour}40;">${icon}</div>
        <div class="bar-cat">${escapeHtml(b.category.toLowerCase())}</div>
        <div class="bar-track">
          <div class="bar-fill" data-target="${pctOfTotal.toFixed(1)}" style="background: linear-gradient(90deg, ${colour}, ${colour}cc); color: ${colour};"></div>
        </div>
        <div class="bar-amt">${gbp(b.outflow_total)}<span class="bar-pct">${pctOfTotal.toFixed(0)}%</span></div>
      `;
      list.appendChild(row);
      // Animate the bar on next paint, with a per-row stagger.
      requestAnimationFrame(() => {
        setTimeout(() => {
          const fill = row.querySelector(".bar-fill");
          if (fill) fill.style.width = `${pctOfTotal.toFixed(1)}%`;
        }, 60 * i);
      });
    });

    // Inflow buckets in a smaller block underneath
    const inflowBuckets = (body.buckets || []).filter(b =>
      ["Income", "Savings", "Transfers"].includes(b.category) && (b.inflow_total > 0 || b.outflow_total > 0)
    );
    if (inflowBuckets.length) {
      const sep = document.createElement("div");
      sep.style.cssText = "margin-top: 14px; padding-top: 14px; border-top: 1px dashed var(--line);";
      list.appendChild(sep);
      inflowBuckets.forEach(b => {
        const amt = b.inflow_total > 0 ? b.inflow_total : b.outflow_total;
        const colour = CAT_COLOURS[b.category] || "#94A3B8";
        const icon = CAT_ICONS[b.category] || "";
        const row = document.createElement("div");
        row.className = "bar-row";
        row.innerHTML = `
          <div class="bar-icon" style="color: ${colour}; border-color: ${colour}40;">${icon}</div>
          <div class="bar-cat">${escapeHtml(b.category.toLowerCase())}</div>
          <div class="bar-track" style="opacity: 0.5;">
            <div class="bar-fill" style="width: 25%; background: ${colour};"></div>
          </div>
          <div class="bar-amt">${gbp(amt)}<span class="bar-pct">${b.transaction_count}x</span></div>
        `;
        list.appendChild(row);
      });
    }

    $("#cats-meta").textContent = `${spend.length} active categories`;
  }

  // ───── inline SVG donut chart ─────────────────────────────────────

  function renderDonut(body) {
    const svg = $("#donut-svg");
    if (!svg) return;
    // Clear existing slices but keep the track circle.
    Array.from(svg.querySelectorAll("circle:not(.donut-track)")).forEach(c => c.remove());

    const spend = (body.buckets || []).filter(b =>
      !["Income", "Transfers", "Savings"].includes(b.category) && b.outflow_total > 0
    );
    const total = spend.reduce((sum, b) => sum + b.outflow_total, 0);
    spend.sort((a, b) => b.outflow_total - a.outflow_total);

    // Update centre label
    animateNumber($("#donut-total"), 0, total, 900, v => gbpShort(v));

    // Each circle uses stroke-dasharray to draw a slice. We use the
    // circumference (2πr) and let dasharray = "<arclen> <gap>".
    // Stagger animation by setting initial dashoffset.
    const r = 78;
    const C = 2 * Math.PI * r;
    let cumulative = 0;
    const ns = "http://www.w3.org/2000/svg";
    const legend = $("#donut-legend");
    legend.innerHTML = "";

    spend.forEach((b, i) => {
      const fraction = total > 0 ? b.outflow_total / total : 0;
      const arcLen = C * fraction;
      const gap = C - arcLen;
      const colour = CAT_COLOURS[b.category] || "#94A3B8";

      const circle = document.createElementNS(ns, "circle");
      circle.setAttribute("cx", "100");
      circle.setAttribute("cy", "100");
      circle.setAttribute("r", String(r));
      circle.setAttribute("stroke", colour);
      circle.setAttribute("stroke-width", "22");
      circle.setAttribute("stroke-linecap", "butt");
      circle.setAttribute("transform", `rotate(${(cumulative / total) * 360 - 90} 100 100)`);
      circle.setAttribute("stroke-dasharray", `0 ${C}`);
      svg.appendChild(circle);
      // Animate to the actual arc length on next paint, staggered.
      const delay = 60 * i;
      setTimeout(() => {
        circle.style.transition = "stroke-dasharray 0.9s cubic-bezier(0.16, 1, 0.3, 1)";
        circle.setAttribute("stroke-dasharray", `${arcLen} ${gap}`);
      }, delay);
      cumulative += b.outflow_total;

      // Legend row
      const lrow = document.createElement("div");
      lrow.className = "donut-legend-row";
      lrow.innerHTML = `
        <span class="donut-swatch" style="background: ${colour};"></span>
        <span>${escapeHtml(b.category.toLowerCase())}</span>
        <span style="color: var(--fg-3); margin-left: auto;">${(fraction * 100).toFixed(0)}%</span>
      `;
      legend.appendChild(lrow);
    });
  }

  // ───── ledger row builders ────────────────────────────────────────

  function ledgerRowHtml(t) {
    const cls = t.amount >= 0 ? "lr-amt" : "lr-amt in";
    const dateShort = (t.date || "").slice(5);  // MM-DD
    const colour = CAT_COLOURS[t.category] || "#94A3B8";
    const av = avatarFor(t.merchant);
    return `
      <li class="ledger-row">
        <div class="lr-avatar" style="background: ${av.bg};">${escapeHtml(av.initials)}</div>
        <div class="lr-date">${escapeHtml(dateShort)}</div>
        <div class="lr-merchant">
          <div class="lr-name">${escapeHtml(t.merchant)}</div>
          <div class="lr-desc">${escapeHtml((t.description || "").slice(0, 60))}</div>
        </div>
        <div class="${cls}">${gbp(t.amount)}</div>
        <div class="lr-cat" style="color: ${colour}; background: ${colour}1A; border: 1px solid ${colour}40;">${escapeHtml(t.category.toLowerCase())}</div>
      </li>`;
  }

  function renderTopList(body) {
    const list = $("#top-list");
    list.innerHTML = "";
    (body.top_spend || []).forEach(t => {
      list.insertAdjacentHTML("beforeend", ledgerRowHtml(t));
    });
  }

  function renderTransactionsList(txns) {
    const list = $("#tx-list");
    list.innerHTML = "";
    txns.forEach(t => {
      list.insertAdjacentHTML("beforeend", ledgerRowHtml(t));
    });
  }

  $("#tx-filter").addEventListener("input", (ev) => {
    const q = ev.target.value.trim().toLowerCase();
    if (!q) {
      renderTransactionsList(currentTransactions);
      return;
    }
    const filtered = currentTransactions.filter(t =>
      (t.description || "").toLowerCase().includes(q) ||
      (t.merchant || "").toLowerCase().includes(q) ||
      (t.category || "").toLowerCase().includes(q)
    );
    renderTransactionsList(filtered);
  });

  // ───── recurring renderer ────────────────────────────────────────

  function renderRecurringList(body) {
    const list = $("#recur-list");
    list.innerHTML = "";
    const recurring = body.recurring || [];
    if (!recurring.length) {
      hide($("#recur-card"));
      return;
    }
    recurring.forEach(r => {
      const row = document.createElement("li");
      row.className = "recur-row";
      row.innerHTML = `
        <div>
          <div class="recur-merchant">${escapeHtml(r.merchant)}</div>
          <div class="recur-cadence">${escapeHtml(r.category.toLowerCase())} · last ${escapeHtml(r.last_seen)}</div>
        </div>
        <div class="recur-amt">${gbp(r.typical_amount)}</div>
        <div class="recur-occ">${r.occurrences}× / ~${r.avg_gap_days}d</div>
        <div></div>
      `;
      list.appendChild(row);
    });
    show($("#recur-card"));
  }

  // ───── clarify renderer ──────────────────────────────────────────

  function renderClarifyList(body) {
    const list = $("#clarify-list");
    list.innerHTML = "";
    const items = (body.categorise_stats || {}).ai_clarifications || [];
    if (!items.length) {
      hide($("#clarify-card"));
      return;
    }
    items.forEach(c => {
      const row = document.createElement("li");
      row.className = "clarify-row";
      row.innerHTML = `
        <div>
          <div class="clarify-merchant">${escapeHtml(c.merchant)}</div>
          <div class="clarify-reason">${escapeHtml(c.reason || "")}</div>
        </div>
        <span class="clarify-conf">${(c.confidence || 0).toFixed(2)}</span>
        ${categorySelectHtml(c.merchant, c.category)}
      `;
      list.appendChild(row);
    });
    show($("#clarify-card"));
  }

  function categorySelectHtml(merchant, current) {
    const opts = currentCategoriesEnum.map(cat =>
      `<option value="${escapeHtml(cat)}"${cat === current ? " selected" : ""}>${escapeHtml(cat.toLowerCase())}</option>`
    ).join("");
    return `<select class="cat-select" data-merchant="${escapeHtml(merchant)}">${opts}</select>`;
  }

  // Override dropdown handler (delegated)
  document.addEventListener("change", async (ev) => {
    const sel = ev.target.closest(".cat-select");
    if (!sel) return;
    const merchant = sel.dataset.merchant;
    const category = sel.value;
    if (!currentRunId || !merchant || !category) return;
    const fd = new FormData();
    fd.append("run_id", currentRunId);
    fd.append("merchant", merchant);
    fd.append("category", category);
    setStatus(`relabelling ${merchant} → ${category.toLowerCase()}`, "");
    try {
      const resp = await fetch("/api/override", {
        method: "POST",
        body: fd,
        headers: { "X-CSRF-Token": csrfToken() },
      });
      const body = await resp.json();
      if (!resp.ok) {
        setStatus(body.error || "override failed", "error");
        return;
      }
      setStatus(`relabelled ${body.updated} rows`, "ok");
      currentTransactions.forEach(t => {
        if (t.merchant === merchant) {
          t.category = category;
          t.category_source = "user";
          t.confidence = 1.0;
        }
      });
      // Refresh categories from updated buckets, plus the donut.
      const refreshBody = {
        buckets: body.buckets || [],
        headline: { biggest_category: "" },
      };
      renderCategoryBars(refreshBody);
      renderDonut(refreshBody);
      renderTransactionsList(currentTransactions);
    } catch (err) {
      setStatus(`error: ${err.message || err}`, "error");
    }
  });

  // ───── downloads ─────────────────────────────────────────────────

  function renderDownloads(body) {
    const dl = body.downloads || {};
    $("#dl-xlsx").href = dl.xlsx ? `/api/download/${encodeURIComponent(dl.xlsx)}` : "#";
    $("#dl-tx").href = dl.transactions_csv ? `/api/download/${encodeURIComponent(dl.transactions_csv)}` : "#";
    $("#dl-cat").href = dl.categories_csv ? `/api/download/${encodeURIComponent(dl.categories_csv)}` : "#";
    $("#dl-pie").href = dl.pie_png ? `/api/charts/${body.run_id}/pie.png` : "#";
    if (dl.trend_png && (body.monthly || []).length >= 2) {
      $("#dl-trend").href = `/api/charts/${body.run_id}/trend.png`;
      show($("#dl-trend"));
    } else {
      hide($("#dl-trend"));
    }
  }

  // ───── pulse card refresh ────────────────────────────────────────

  async function refreshPulse() {
    try {
      const r = await fetch("/api/status");
      const body = await r.json();
      const c = body.cost_log || {};
      if (c.runs > 0) {
        $("#pulse-num").textContent = `${c.runs} run${c.runs === 1 ? "" : "s"}`;
        $("#pulse-sub").textContent = `USD ${(c.cost_usd_total || 0).toFixed(4)} total · last ${c.last_run_at?.slice(0, 16) || "-"}`;
      }
    } catch {
      // ignore
    }
  }
  refreshPulse();

})();
