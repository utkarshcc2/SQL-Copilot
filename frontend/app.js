/* SQL Copilot — Frontend Controller (Warm Light BI Mode) */

(() => {
  "use strict";

  const SESSION_KEY = "sql_copilot_session_id";
  const DEMO_CHIPS = [
    "Monthly revenue trend",
    "Revenue by product category",
    "Top 5 customers by spend",
    "Top selling products",
    "Orders by payment method",
    "Low stock products",
  ];
  const CHART_PALETTE = [
    "#059669",
    "#0D9488",
    "#10B981",
    "#14B8A6",
    "#047857",
    "#0F766E",
    "#34D399",
    "#2DD4BF",
  ];

  const state = {
    sessionId: getOrCreateSessionId(),
    schema: null,
    lastResult: null,
    chartTypeOverride: null,
    chartInstance: null,
    mode: "offline",
    model: "rule-based-offline",
  };

  function getOrCreateSessionId() {
    let id = localStorage.getItem(SESSION_KEY);
    if (!id) {
      id = "sess_" + Math.random().toString(36).slice(2, 10);
      localStorage.setItem(SESSION_KEY, id);
    }
    return id;
  }

  // DOM refs
  const el = {
    sidebar: document.getElementById("sidebar"),
    sidebarToggle: document.getElementById("sidebar-toggle"),
    datasetPill: document.getElementById("dataset-pill"),
    uploadBtn: document.getElementById("upload-btn"),
    fileInput: document.getElementById("file-upload-input"),
    modeSwitcherBtn: document.getElementById("mode-switcher-btn"),
    modeDot: document.getElementById("mode-dot"),
    modeLabel: document.getElementById("mode-label"),
    schemaSummary: document.getElementById("schema-summary"),
    schemaTree: document.getElementById("schema-tree"),
    refreshSchemaBtn: document.getElementById("refresh-schema-btn"),
    demoBtn: document.getElementById("demo-btn"),
    resetBtn: document.getElementById("reset-btn"),
    askForm: document.getElementById("ask-form"),
    questionInput: document.getElementById("question-input"),
    askSubmitBtn: document.getElementById("ask-submit-btn"),
    promptChips: document.getElementById("prompt-chips"),
    statusBanner: document.getElementById("status-banner"),
    statusBannerText: document.getElementById("status-banner-text"),
    statusBannerClose: document.getElementById("status-banner-close"),
    sqlEditor: document.getElementById("sql-editor"),
    sqlExplanation: document.getElementById("sql-explanation"),
    copySqlBtn: document.getElementById("copy-sql-btn"),
    runSqlBtn: document.getElementById("run-sql-btn"),
    cacheBadge: document.getElementById("cache-badge"),
    repairedBadge: document.getElementById("repaired-badge"),
    timingBadge: document.getElementById("timing-badge"),
    chartTitle: document.getElementById("chart-title"),
    chartCanvas: document.getElementById("results-chart"),
    chartEmpty: document.getElementById("chart-empty"),
    chartSegButtons: document.querySelectorAll(".seg-btn"),
    resultsMeta: document.getElementById("results-meta"),
    exportCsvBtn: document.getElementById("export-csv-btn"),
    tableEmpty: document.getElementById("table-empty"),
    resultsTable: document.getElementById("results-table"),
    modeModal: document.getElementById("mode-modal"),
    modeModalClose: document.getElementById("mode-modal-close"),
    modeModalError: document.getElementById("mode-modal-error"),
    modeCancelBtn: document.getElementById("mode-cancel-btn"),
    modeForm: document.getElementById("mode-form"),
    modeSelect: document.getElementById("mode-select"),
    onlineFields: document.getElementById("online-fields"),
    apiKeyGroup: document.getElementById("api-key-group"),
    apiKeyInput: document.getElementById("api-key-input"),
    modelInput: document.getElementById("model-input"),
    baseUrlInput: document.getElementById("base-url-input"),
    dropOverlay: document.getElementById("drop-overlay"),
  };

  function showBanner(message, type = "error") {
    el.statusBannerText.textContent = message;
    el.statusBanner.className = `banner banner-${type}`;
    el.statusBanner.classList.remove("hidden");
  }

  function hideBanner() {
    el.statusBanner.classList.add("hidden");
  }

  function escapeHtml(text) {
    return String(text ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function isNumeric(val) {
    return typeof val === "number" && Number.isFinite(val);
  }

  function formatCell(val) {
    if (val === null || val === undefined) return "—";
    if (typeof val === "number") {
      return Number.isInteger(val) ? val.toLocaleString() : val.toLocaleString(undefined, { maximumFractionDigits: 2 });
    }
    return String(val);
  }

  async function apiFetch(url, options = {}) {
    const response = await fetch(url, options);
    if (!response.ok) {
      let detail = `Request failed (${response.status})`;
      try {
        const data = await response.json();
        if (data.detail) detail = data.detail;
      } catch {
        // Keep default detail
      }
      throw new Error(detail);
    }
    return response.json();
  }

  // Schema Explorer
  function renderSchema(schema) {
    state.schema = schema;
    el.datasetPill.textContent = schema.source_name || "Dataset";
    const totalRows = schema.tables.reduce((sum, t) => sum + (t.row_count || 0), 0);
    el.schemaSummary.textContent = `${schema.tables.length} table${schema.tables.length === 1 ? "" : "s"} · ${totalRows.toLocaleString()} rows`;

    el.schemaTree.innerHTML = "";
    schema.tables.forEach((table, idx) => {
      const container = document.createElement("div");
      container.className = idx < 2 ? "schema-table open" : "schema-table";

      const headerRow = document.createElement("div");
      headerRow.className = "schema-table-header";

      const headerBtn = document.createElement("button");
      headerBtn.type = "button";
      headerBtn.className = "schema-table-btn";
      headerBtn.innerHTML = `
        <span class="table-name-wrap">
          <span class="chevron">&#9654;</span>
          <span class="table-name">${escapeHtml(table.name)}</span>
        </span>
        <span class="row-count-badge">${table.row_count.toLocaleString()}</span>
      `;
      headerBtn.addEventListener("click", () => container.classList.toggle("open"));

      const previewBtn = document.createElement("button");
      previewBtn.type = "button";
      previewBtn.className = "table-preview-btn";
      previewBtn.title = `Preview rows from ${table.name}`;
      previewBtn.setAttribute("aria-label", `Preview rows from ${table.name}`);
      previewBtn.innerHTML = `
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" />
          <circle cx="12" cy="12" r="3" />
        </svg>
      `;
      previewBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        el.sqlEditor.value = `SELECT * FROM "${String(table.name).replace(/"/g, '""')}"\nLIMIT 25`;
        runDirectSQL();
      });

      headerRow.appendChild(headerBtn);
      headerRow.appendChild(previewBtn);

      const colsDiv = document.createElement("div");
      colsDiv.className = "schema-columns";
      const quoteIdent = (name) => `"${String(name).replace(/"/g, '""')}"`;

      table.columns.forEach((col) => {
        const badges = [];
        if (col.primary_key) {
          badges.push(`<span class="key-badge key-pk" title="Primary Key">PK</span>`);
        }
        if (col.foreign_key) {
          badges.push(
            `<span class="key-badge key-fk" title="Foreign Key → ${escapeHtml(col.foreign_key)}">FK</span>`
          );
        }
        const samples = Array.isArray(col.sample_values) ? col.sample_values : [];
        const topVals = Array.isArray(col.top_values) ? col.top_values : [];
        const isNumCol = /INT|REAL|FLOA|DOUB|NUM|DEC/i.test(col.data_type || "");
        const isDateCol =
          !isNumCol &&
          (/date|month|year|time/i.test(col.name) ||
            (col.min_value && /^\d{4}-\d{2}/.test(col.min_value)));

        const colWrap = document.createElement("div");
        colWrap.className = "schema-col-group";

        const colBtn = document.createElement("button");
        colBtn.type = "button";
        colBtn.className = "schema-col";
        colBtn.innerHTML = `
          <span class="col-left">
            <span class="col-chevron">&#9654;</span>
            <span class="col-name">${escapeHtml(col.name)}</span>
            ${badges.join("")}
          </span>
          <span class="col-type">${escapeHtml(col.data_type)}</span>
        `;
        colBtn.addEventListener("click", () => colWrap.classList.toggle("open"));

        const detailDiv = document.createElement("div");
        detailDiv.className = "col-subsection";

        // Stats pills (unique / nulls)
        const statPills = [];
        if (col.distinct_count !== null && col.distinct_count !== undefined) {
          statPills.push(`<span class="col-stat-pill">${col.distinct_count.toLocaleString()} unique</span>`);
        }
        if (col.null_count !== null && col.null_count !== undefined) {
          statPills.push(`<span class="col-stat-pill">${col.null_count.toLocaleString()} null${col.null_count === 1 ? "" : "s"}</span>`);
        }
        if (statPills.length > 0) {
          const pillsRow = document.createElement("div");
          pillsRow.className = "col-stat-pills";
          pillsRow.innerHTML = statPills.join("");
          detailDiv.appendChild(pillsRow);
        }

        if (isNumCol && (col.min_value !== null || col.max_value !== null)) {
          const grid = document.createElement("div");
          grid.className = "col-num-grid";
          grid.innerHTML = `
            <div class="col-num-cell"><span class="k">Min</span><span class="v">${escapeHtml(col.min_value ?? "—")}</span></div>
            <div class="col-num-cell"><span class="k">Avg</span><span class="v">${col.avg_value !== null && col.avg_value !== undefined ? escapeHtml(formatCell(col.avg_value)) : "—"}</span></div>
            <div class="col-num-cell"><span class="k">Max</span><span class="v">${escapeHtml(col.max_value ?? "—")}</span></div>
          `;
          detailDiv.appendChild(grid);
        } else if (isDateCol && col.min_value && col.max_value) {
          const rangeBox = document.createElement("div");
          rangeBox.className = "col-range-box";
          rangeBox.textContent = `${col.min_value} → ${col.max_value}`;
          detailDiv.appendChild(rangeBox);
        }

        if (topVals.length > 0) {
          const ol = document.createElement("ol");
          ol.className = "col-sample-list";
          const denom = table.row_count || 1;
          topVals.forEach((pair) => {
            const val = pair[0];
            const cnt = Number(pair[1] || 0);
            const pct = Math.max(4, Math.min(100, Math.round((cnt / denom) * 100)));
            const li = document.createElement("li");
            li.className = "col-top-item";
            li.innerHTML = `
              <span class="col-top-row">
                <span class="col-top-val" title="${escapeHtml(val)}">${escapeHtml(val)}</span>
                <span class="col-top-cnt">${cnt.toLocaleString()}</span>
              </span>
              <span class="col-top-bar"><span style="width:${pct}%"></span></span>
            `;
            ol.appendChild(li);
          });
          detailDiv.appendChild(ol);
        } else if (samples.length > 0) {
          const ol = document.createElement("ol");
          ol.className = "col-sample-list";
          samples.forEach((val) => {
            const li = document.createElement("li");
            li.textContent = val;
            ol.appendChild(li);
          });
          detailDiv.appendChild(ol);
        }

        const metaRow = document.createElement("div");
        metaRow.className = "col-meta-row";
        const isHighCardId =
          !isNumCol &&
          !isDateCol &&
          (col.primary_key ||
            /(?:^|_)id$/i.test(col.name) ||
            (table.row_count > 5 && col.distinct_count === table.row_count));
        const isUniqueText =
          !isNumCol &&
          !isDateCol &&
          !isHighCardId &&
          table.row_count > 5 &&
          col.distinct_count / table.row_count > 0.7;
        const metaText = col.foreign_key
          ? `FK → ${col.foreign_key}`
          : col.primary_key
            ? "Primary Key"
            : isHighCardId
              ? "Unique ID"
              : isNumCol
                ? "Numeric"
                : isDateCol
                  ? "Date / Time"
                  : isUniqueText
                    ? "Identifier"
                    : "Category";
        metaRow.innerHTML = `<span class="col-meta-line">${escapeHtml(metaText)}</span>`;

        const inspectBtn = document.createElement("button");
        inspectBtn.type = "button";
        inspectBtn.className = "col-inspect-btn";
        inspectBtn.textContent = isNumCol
          ? "Stats →"
          : isDateCol
            ? "Trend →"
            : isHighCardId
              ? "Sample →"
              : "Chart →";
        inspectBtn.title = `Run breakdown query for ${col.name}`;
        inspectBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          const qt = quoteIdent(table.name);
          const qc = quoteIdent(col.name);
          const sql = isNumCol
            ? `SELECT COUNT(${qc}) AS count, ROUND(MIN(${qc}), 2) AS min_val, ROUND(AVG(${qc}), 2) AS avg_val, ROUND(MAX(${qc}), 2) AS max_val, ROUND(SUM(${qc}), 2) AS sum_val\nFROM ${qt}`
            : isHighCardId
              ? `SELECT ${qc}\nFROM ${qt}\nLIMIT 20`
              : `SELECT ${qc}, COUNT(*) AS row_count\nFROM ${qt}\nGROUP BY ${qc}\nORDER BY ${isDateCol ? `${qc} ASC` : "row_count DESC"}\nLIMIT 20`;
          el.sqlEditor.value = sql;
          runDirectSQL();
        });
        metaRow.appendChild(inspectBtn);
        detailDiv.appendChild(metaRow);

        colWrap.appendChild(colBtn);
        colWrap.appendChild(detailDiv);
        colsDiv.appendChild(colWrap);
      });

      container.appendChild(headerRow);
      container.appendChild(colsDiv);
      el.schemaTree.appendChild(container);
    });

    renderPromptChips(schema);
  }

  function renderPromptChips(schema) {
    const names = new Set((schema.tables || []).map((t) => t.name.toLowerCase()));
    const isEcommerce =
      names.has("customers") && names.has("products") && names.has("orders") && names.has("order_items");

    let chips = DEMO_CHIPS;
    if (!isEcommerce && schema.tables && schema.tables.length > 0) {
      const first = schema.tables[0];
      const cols = first.columns || [];
      const isNum = (t) => /INT|REAL|FLOA|DOUB|NUM|DEC/i.test(t || "");
      const numCols = cols
        .filter((c) => isNum(c.data_type) && !c.primary_key && !/_id$/i.test(c.name))
        .map((c) => c.name);
      const dimHints = ["category", "region", "city", "department", "segment", "status", "payment", "product", "country", "state", "date", "month"];
      const dimCols = cols
        .filter((c) => !isNum(c.data_type) && c.name.toLowerCase() !== "id" && !/_id$|email|phone/i.test(c.name))
        .map((c) => c.name)
        .sort((a, b) => {
          const ai = dimHints.findIndex((h) => a.toLowerCase().includes(h));
          const bi = dimHints.findIndex((h) => b.toLowerCase().includes(h));
          return (ai === -1 ? 99 : ai) - (bi === -1 ? 99 : bi);
        });
      const metricHints = ["total_amount", "revenue", "sales", "total", "amount", "profit", "price", "value", "salary"];
      numCols.sort((a, b) => {
        const ai = metricHints.findIndex((h) => a.toLowerCase().includes(h));
        const bi = metricHints.findIndex((h) => b.toLowerCase().includes(h));
        return (ai === -1 ? 99 : ai) - (bi === -1 ? 99 : bi);
      });

      const smart = [];
      if (numCols.length > 0 && dimCols.length > 0) {
        dimCols.slice(0, 3).forEach((dim) => {
          smart.push(`Total ${numCols[0]} by ${dim}`);
        });
      }
      smart.push(`Show top 10 rows from ${first.name}`);
      smart.push(`How many rows are in ${first.name}?`);
      chips = smart.slice(0, 5);
    }

    el.promptChips.innerHTML = "";
    chips.forEach((promptText) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "chip";
      btn.textContent = promptText;
      btn.addEventListener("click", () => {
        el.questionInput.value = promptText;
        runNaturalLanguageQuery(promptText);
      });
      el.promptChips.appendChild(btn);
    });
    return chips;
  }

  // Results & Chart Rendering
  function renderQueryResult(result) {
    state.lastResult = result;
    state.chartTypeOverride = null;

    el.sqlEditor.value = result.sql || "";
    el.sqlExplanation.textContent = result.explanation || "Query executed successfully.";

    el.cacheBadge.classList.remove("hidden");
    el.cacheBadge.textContent = result.cache_hit ? "Cache Hit" : "Fresh";
    el.cacheBadge.className = result.cache_hit ? "badge badge-teal" : "badge badge-neutral";

    el.repairedBadge.classList.toggle("hidden", !result.repaired);

    el.timingBadge.classList.remove("hidden");
    el.timingBadge.textContent = `${Number(result.execution_ms || 0).toFixed(1)} ms`;

    renderTable(result);
    renderChart(result);
  }

  function renderTable(result) {
    const { columns, rows, row_count: rowCount, truncated } = result;
    if (!columns || columns.length === 0) {
      el.resultsTable.classList.add("hidden");
      el.tableEmpty.classList.remove("hidden");
      el.exportCsvBtn.disabled = true;
      el.resultsMeta.textContent = "0 rows returned";
      return;
    }

    const numericCols = new Set();
    columns.forEach((_, idx) => {
      const sample = rows.find((r) => r[idx] !== null && r[idx] !== undefined);
      if (sample && isNumeric(sample[idx])) numericCols.add(idx);
    });

    const thead = el.resultsTable.querySelector("thead");
    const tbody = el.resultsTable.querySelector("tbody");
    thead.innerHTML =
      "<tr>" +
      columns
        .map((c, i) => `<th class="${numericCols.has(i) ? "num" : ""}">${escapeHtml(c)}</th>`)
        .join("") +
      "</tr>";
    tbody.innerHTML = rows
      .map(
        (row) =>
          "<tr>" +
          columns
            .map((_, i) => `<td class="${numericCols.has(i) ? "num" : ""}">${escapeHtml(formatCell(row[i]))}</td>`)
            .join("") +
          "</tr>"
      )
      .join("");

    el.tableEmpty.classList.add("hidden");
    el.resultsTable.classList.remove("hidden");
    el.exportCsvBtn.disabled = rows.length === 0;
    el.resultsMeta.textContent = `${rowCount.toLocaleString()} row${rowCount === 1 ? "" : "s"}${
      truncated ? " (capped at limit)" : ""
    }`;
  }

  function renderChart(result) {
    if (state.chartInstance) {
      state.chartInstance.destroy();
      state.chartInstance = null;
    }

    const spec = result && result.chart;
    const isChartable = Boolean(spec && result.rows && result.rows.length >= 2);
    el.chartSegButtons.forEach((btn) => {
      btn.disabled = !isChartable;
    });
    if (!isChartable) {
      el.chartTitle.textContent = "Auto Chart";
      el.chartEmpty.classList.remove("hidden");
      el.chartCanvas.classList.add("hidden");
      return;
    }

    const activeType = state.chartTypeOverride || spec.chart_type;
    el.chartSegButtons.forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.chartType === activeType);
    });

    el.chartTitle.textContent = spec.title || "Auto Chart";
    el.chartEmpty.classList.add("hidden");
    el.chartCanvas.classList.remove("hidden");

    const labelIdx = result.columns.indexOf(spec.label_column);
    const labels = result.rows.map((r) => String(r[labelIdx] ?? ""));

    let datasets;
    if (activeType === "pie") {
      const valIdx = result.columns.indexOf(spec.value_columns[0]);
      datasets = [
        {
          label: spec.value_columns[0],
          data: result.rows.map((r) => Number(r[valIdx] ?? 0)),
          backgroundColor: labels.map((_, i) => CHART_PALETTE[i % CHART_PALETTE.length]),
          borderColor: "#FFFFFF",
          borderWidth: 2,
        },
      ];
    } else {
      datasets = spec.value_columns.map((colName, dsIdx) => {
        const valIdx = result.columns.indexOf(colName);
        const color = CHART_PALETTE[dsIdx % CHART_PALETTE.length];
        return {
          label: colName.replace(/_/g, " "),
          data: result.rows.map((r) => Number(r[valIdx] ?? 0)),
          backgroundColor: activeType === "line" ? "rgba(5, 150, 105, 0.14)" : color,
          borderColor: color,
          borderWidth: 2,
          borderRadius: activeType === "bar" ? 6 : 0,
          tension: 0.3,
          fill: activeType === "line",
        };
      });
    }

    if (typeof window.Chart !== "function") {
      el.chartTitle.textContent = spec.title || "Auto Chart";
      el.chartEmpty.textContent = "Chart.js could not load (check internet connection or reload).";
      el.chartEmpty.classList.remove("hidden");
      el.chartCanvas.classList.add("hidden");
      return;
    }

    state.chartInstance = new window.Chart(el.chartCanvas.getContext("2d"), {
      type: activeType,
      data: { labels, datasets },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: {
            display: activeType === "pie" || datasets.length > 1,
            position: "bottom",
            labels: {
              color: "#475569",
              font: { family: "Inter, sans-serif", size: 11 },
            },
          },
          tooltip: {
            backgroundColor: "#0F172A",
            titleColor: "#FFFFFF",
            bodyColor: "#F8FAFC",
            padding: 10,
            cornerRadius: 8,
          },
        },
        scales:
          activeType === "pie"
            ? {}
            : {
                x: {
                  grid: { display: false },
                  ticks: { color: "#64748B", font: { size: 11 } },
                },
                y: {
                  beginAtZero: true,
                  grid: { color: "#E2E8F0" },
                  ticks: { color: "#64748B", font: { size: 11 } },
                },
              },
      },
    });
  }

  // API Actions
  async function loadSchema() {
    try {
      const schema = await apiFetch(`/api/schema?session_id=${encodeURIComponent(state.sessionId)}`);
      renderSchema(schema);
    } catch (err) {
      showBanner(err.message, "error");
    }
  }

  async function loadMode() {
    try {
      const info = await apiFetch(`/api/mode?session_id=${encodeURIComponent(state.sessionId)}`);
      applyModeUI(info.mode, info.model);
    } catch {
      applyModeUI("offline", "rule-based-offline");
    }
  }

  function applyModeUI(mode, model) {
    state.mode = mode || "offline";
    state.model = model || "rule-based-offline";
    if (state.mode === "offline") {
      el.modeLabel.textContent = "Offline Mode";
      el.modeDot.className = "mode-dot mode-dot-offline";
    } else {
      const label = state.mode.charAt(0).toUpperCase() + state.mode.slice(1);
      el.modeLabel.textContent = `AI: ${label}`;
      el.modeDot.className = "mode-dot mode-dot-online";
    }
  }

  async function runNaturalLanguageQuery(question) {
    const trimmed = question.trim();
    if (!trimmed) return;
    hideBanner();
    el.askSubmitBtn.disabled = true;
    el.askSubmitBtn.textContent = "Thinking…";
    try {
      const result = await apiFetch("/api/query", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: state.sessionId, question: trimmed }),
      });
      renderQueryResult(result);
    } catch (err) {
      showBanner(err.message, "error");
    } finally {
      el.askSubmitBtn.disabled = false;
      el.askSubmitBtn.textContent = "Ask SQL Copilot";
    }
  }

  async function runDirectSQL() {
    const sql = el.sqlEditor.value.trim();
    if (!sql) return;
    hideBanner();
    el.runSqlBtn.disabled = true;
    el.runSqlBtn.textContent = "Running…";
    try {
      const result = await apiFetch("/api/execute", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: state.sessionId, sql }),
      });
      renderQueryResult(result);
    } catch (err) {
      showBanner(err.message, "error");
    } finally {
      el.runSqlBtn.disabled = false;
      el.runSqlBtn.textContent = "Run Edited SQL";
    }
  }

  async function uploadDataset(file) {
    if (!file) return;
    hideBanner();
    const formData = new FormData();
    formData.append("file", file);
    formData.append("session_id", state.sessionId);

    el.uploadBtn.disabled = true;
    try {
      const schema = await apiFetch("/api/ingest", {
        method: "POST",
        body: formData,
      });
      renderSchema(schema);
      showBanner(`Loaded "${file.name}" (${schema.tables.length} table(s)). Running initial analysis…`, "success");
      const firstChip = el.promptChips.querySelector(".chip");
      const autoQuestion = firstChip
        ? firstChip.textContent
        : schema.tables[0]
          ? `Summary of ${schema.tables[0].name}`
          : "";
      if (autoQuestion) {
        el.questionInput.value = autoQuestion;
        await runNaturalLanguageQuery(autoQuestion);
      }
    } catch (err) {
      showBanner(err.message, "error");
    } finally {
      el.uploadBtn.disabled = false;
      el.fileInput.value = "";
    }
  }

  function exportCSV() {
    const res = state.lastResult;
    if (!res || !res.columns || res.rows.length === 0) return;

    const escapeCsv = (val) => {
      const text = val === null || val === undefined ? "" : String(val);
      return /[",\n\r]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
    };
    const lines = [
      res.columns.map(escapeCsv).join(","),
      ...res.rows.map((row) => row.map(escapeCsv).join(",")),
    ];
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "sql_copilot_results.csv";
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  }

  // Modal helpers
  function syncOnlineFields() {
    const mode = el.modeSelect.value;
    const isOnline = mode !== "offline";
    el.onlineFields.classList.toggle("hidden", !isOnline);
    el.apiKeyGroup.classList.toggle("hidden", mode === "ollama");
  }

  function openModeModal() {
    el.modeSelect.value = state.mode;
    el.modeModalError.classList.add("hidden");
    el.modeModalError.textContent = "";
    syncOnlineFields();
    el.modeModal.classList.remove("hidden");
  }

  function closeModeModal() {
    el.modeModalError.classList.add("hidden");
    el.modeModal.classList.add("hidden");
  }

  function runFirstSmartChip() {
    const firstChip = el.promptChips.querySelector(".chip");
    const autoQuestion = firstChip
      ? firstChip.textContent
      : state.schema && state.schema.tables && state.schema.tables[0]
        ? `Summary of ${state.schema.tables[0].name}`
        : "";
    if (autoQuestion) {
      el.questionInput.value = autoQuestion;
      return runNaturalLanguageQuery(autoQuestion);
    }
    return Promise.resolve();
  }

  // Events
  el.sidebarToggle.addEventListener("click", () => el.sidebar.classList.toggle("open"));
  el.refreshSchemaBtn.addEventListener("click", loadSchema);
  el.uploadBtn.addEventListener("click", () => el.fileInput.click());
  el.fileInput.addEventListener("change", (e) => uploadDataset(e.target.files[0]));
  el.statusBannerClose.addEventListener("click", hideBanner);

  // Drag & Drop CSV / Excel / SQLite anywhere in window
  let dragDepth = 0;
  window.addEventListener("dragenter", (e) => {
    if (e.dataTransfer && Array.from(e.dataTransfer.types).includes("Files")) {
      e.preventDefault();
      dragDepth += 1;
      el.dropOverlay.classList.remove("hidden");
    }
  });
  window.addEventListener("dragover", (e) => {
    if (e.dataTransfer && Array.from(e.dataTransfer.types).includes("Files")) {
      e.preventDefault();
    }
  });
  window.addEventListener("dragleave", () => {
    dragDepth = Math.max(0, dragDepth - 1);
    if (dragDepth === 0) el.dropOverlay.classList.add("hidden");
  });
  window.addEventListener("drop", (e) => {
    dragDepth = 0;
    el.dropOverlay.classList.add("hidden");
    if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      e.preventDefault();
      uploadDataset(e.dataTransfer.files[0]);
    }
  });

  el.askForm.addEventListener("submit", (e) => {
    e.preventDefault();
    runNaturalLanguageQuery(el.questionInput.value);
  });

  el.runSqlBtn.addEventListener("click", runDirectSQL);
  el.sqlEditor.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      runDirectSQL();
    }
  });

  el.copySqlBtn.addEventListener("click", async () => {
    const sql = el.sqlEditor.value;
    if (!sql) return;
    try {
      await navigator.clipboard.writeText(sql);
      el.copySqlBtn.textContent = "Copied ✓";
      setTimeout(() => (el.copySqlBtn.textContent = "Copy"), 1500);
    } catch {
      showBanner("Could not copy to clipboard.", "error");
    }
  });

  el.exportCsvBtn.addEventListener("click", exportCSV);

  el.chartSegButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      state.chartTypeOverride = btn.dataset.chartType;
      if (state.lastResult) renderChart(state.lastResult);
    });
  });

  el.demoBtn.addEventListener("click", async () => {
    hideBanner();
    try {
      const schema = await apiFetch(`/api/demo?session_id=${encodeURIComponent(state.sessionId)}`, {
        method: "POST",
      });
      renderSchema(schema);
      await runFirstSmartChip();
      showBanner("Loaded built-in E-Commerce Demo DB.", "success");
    } catch (err) {
      showBanner(err.message, "error");
    }
  });

  el.resetBtn.addEventListener("click", async () => {
    hideBanner();
    try {
      const schema = await apiFetch(`/api/reset?session_id=${encodeURIComponent(state.sessionId)}`, {
        method: "POST",
      });
      renderSchema(schema);
      applyModeUI("offline", "rule-based-offline");
      await runFirstSmartChip();
      showBanner("Session reset to Demo DB and Offline Mode.", "success");
    } catch (err) {
      showBanner(err.message, "error");
    }
  });

  el.modeSwitcherBtn.addEventListener("click", openModeModal);
  el.modeModalClose.addEventListener("click", closeModeModal);
  el.modeCancelBtn.addEventListener("click", closeModeModal);
  el.modeModal.addEventListener("click", (e) => {
    if (e.target === el.modeModal) closeModeModal();
  });
  el.modeSelect.addEventListener("change", () => {
    el.modeModalError.classList.add("hidden");
    syncOnlineFields();
  });

  el.modeForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideBanner();
    el.modeModalError.classList.add("hidden");
    const payload = {
      mode: el.modeSelect.value,
      api_key: el.apiKeyInput.value.trim(),
      model: el.modelInput.value.trim(),
      base_url: el.baseUrlInput.value.trim(),
    };
    try {
      const info = await apiFetch(`/api/mode?session_id=${encodeURIComponent(state.sessionId)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      applyModeUI(info.mode, info.model);
      el.apiKeyInput.value = "";
      closeModeModal();
      showBanner(`Switched to ${info.mode} mode (${info.model}).`, "success");
    } catch (err) {
      el.modeModalError.textContent = err.message;
      el.modeModalError.classList.remove("hidden");
    }
  });

  // Initialize
  (async function init() {
    await Promise.all([loadSchema(), loadMode()]);
    await runFirstSmartChip();
  })();
})();
