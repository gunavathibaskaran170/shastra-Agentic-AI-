"use strict";

const state = {
  orders: [],
  ordersPage: 1,
  ordersPerPage: 10,
  logs: [],
  metricsHistory: [],
  baseline: null,
  eventSource: null,
  reconnectAttempts: 0,
};

const STAGE_ORDER = ["ingest", "validate", "transform", "calculate_revenue", "store"];

const els = {
  sseBadge: document.getElementById("sse-badge"),
  sseText: document.getElementById("sse-status-text"),
  lastEventTs: document.getElementById("last-event-ts"),
  faultSelect: document.getElementById("fault-select"),
  orderCountInput: document.getElementById("order-count-input"),
  btnStart: document.getElementById("btn-start"),
  btnStop: document.getElementById("btn-stop"),
  feedback: document.getElementById("control-feedback"),
  activeFaultBadge: document.getElementById("active-fault-badge"),
  stagesContainer: document.getElementById("pipeline-stages"),
  anomalyBadge: document.getElementById("anomaly-severity-badge"),
  anomalyBody: document.getElementById("anomaly-body"),
  incidentBadge: document.getElementById("incident-status-badge"),
  incidentBody: document.getElementById("incident-body"),
  ordersTbody: document.getElementById("orders-tbody"),
  ordersPageInfo: document.getElementById("orders-page-info"),
  ordersPrev: document.getElementById("orders-prev"),
  ordersNext: document.getElementById("orders-next"),
  logTerminal: document.getElementById("log-terminal"),
  logLevelFilter: document.getElementById("log-level-filter"),
  logAutoscroll: document.getElementById("log-autoscroll"),
};

function setConnectionState(status) {
  els.sseBadge.className = `sse-badge ${status.toLowerCase()}`;
  els.sseText.textContent = status;
}

function updateTimestamp(ts) {
  if (ts) els.lastEventTs.textContent = ts;
}

function renderStatus(status) {
  document.getElementById("kpi-received").textContent = status.orders_received ?? 0;
  document.getElementById("kpi-processed").textContent = status.orders_processed ?? 0;
  document.getElementById("kpi-failed").textContent = status.failed_orders ?? 0;
  document.getElementById("kpi-revenue").textContent = `$${Number(status.total_revenue || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  document.getElementById("kpi-latency").textContent = `${Number(status.processing_latency_ms || 0).toFixed(1)} ms`;
  document.getElementById("kpi-throughput").textContent = `${Number(status.pipeline_throughput || 0).toFixed(1)} /s`;
  document.getElementById("kpi-status").textContent = status.running ? "RUNNING" : (status.last_status || "IDLE");
  document.getElementById("kpi-incidents").textContent = status.incidents_detected ?? 0;

  els.btnStart.disabled = Boolean(status.running);
  els.btnStop.disabled = !status.running;
  els.activeFaultBadge.textContent = `MODE: ${status.canonical_fault || "NORMAL"}`;
  updateTimestamp(status.last_event_timestamp);

  if (status.stages) {
    renderStages(status.stages);
  }
}

function renderStages(stages) {
  els.stagesContainer.innerHTML = STAGE_ORDER.map((key) => {
    const s = stages[key] || { label: key, status: "IDLE", processed: 0, failed: 0, duration_ms: 0 };
    return `
      <div class="stage-card ${s.status}">
        <div class="stage-top">
          <span>${s.label}</span>
          <span class="stage-status">${s.status}</span>
        </div>
        <div class="stage-stats">
          <span>OK: <strong>${s.processed}</strong></span>
          <span>Fail: <strong>${s.failed}</strong></span>
          <span>${Number(s.duration_ms || 0).toFixed(1)} ms</span>
        </div>
      </div>
    `;
  }).join("");
}

function renderDetection(det) {
  if (!det) return;
  els.anomalyBadge.textContent = det.severity || "NORMAL";
  els.anomalyBadge.className = `tag ${det.severity || "NORMAL"}`;
  els.anomalyBody.innerHTML = `
    <span class="kv-key">Anomaly Status</span><span class="kv-val">${det.anomaly_detected ? "DETECTED" : "NORMAL"}</span>
    <span class="kv-key">Anomaly Type</span><span class="kv-val">${det.anomaly_type || "NORMAL"}</span>
    <span class="kv-key">Affected Stage</span><span class="kv-val">${(det.anomalous_stages || []).join(", ") || "None"}</span>
    <span class="kv-key">Affected Metric</span><span class="kv-val">${det.affected_metric || "—"}</span>
    <span class="kv-key">Observed / Baseline</span><span class="kv-val mono">${det.observed_value ?? "—"} / ${det.baseline_value ?? "—"}</span>
    <span class="kv-key">Threshold</span><span class="kv-val mono">${det.threshold ?? "—"}</span>
    <span class="kv-key">Explanation</span><span class="kv-val">${det.explanation || "—"}</span>
  `;
}

function renderIncident(signal) {
  if (!signal) {
    els.incidentBadge.textContent = "NO ACTIVE SIGNAL";
    els.incidentBadge.className = "tag";
    els.incidentBody.innerHTML = `<div class="empty-state">No incident signal in <code>outputs/incidents/signal.json</code>.</div>`;
    return;
  }
  els.incidentBadge.textContent = signal.severity_hint || "OPEN";
  els.incidentBadge.className = `tag ${signal.severity_hint || "HIGH"}`;
  els.incidentBody.innerHTML = `
    <span class="kv-key">Incident ID</span><span class="kv-val mono">${signal.incident_id}</span>
    <span class="kv-key">Timestamp</span><span class="kv-val mono">${signal.timestamp}</span>
    <span class="kv-key">Severity</span><span class="kv-val">${signal.severity_hint}</span>
    <span class="kv-key">Anomaly Type</span><span class="kv-val">${signal.anomaly_type || signal.signal_type}</span>
    <span class="kv-key">Affected Stage</span><span class="kv-val">${signal.pipeline_stage || signal.stage}</span>
    <span class="kv-key">Description</span><span class="kv-val">${signal.description || "—"}</span>
    <span class="kv-key">Evidence</span><span class="kv-val mono">${(signal.data_sources || []).join(", ")}</span>
  `;
}

function renderOrders() {
  const totalPages = Math.max(1, Math.ceil(state.orders.length / state.ordersPerPage));
  state.ordersPage = Math.min(state.ordersPage, totalPages);
  const start = (state.ordersPage - 1) * state.ordersPerPage;
  const slice = state.orders.slice().reverse().slice(start, start + state.ordersPerPage);

  els.ordersPageInfo.textContent = `Page ${state.ordersPage} / ${totalPages}`;
  if (slice.length === 0) {
    els.ordersTbody.innerHTML = `<tr><td colspan="7" class="empty-state">Waiting for orders...</td></tr>`;
    return;
  }
  els.ordersTbody.innerHTML = slice.map((o) => `
    <tr>
      <td class="mono">${o.order_id ?? "—"}</td>
      <td class="mono">${o.customer_id ?? "—"}</td>
      <td class="mono">${o.product_id ?? "—"}</td>
      <td>${o.quantity ?? "—"}</td>
      <td class="mono">$${Number(o.total_amount || 0).toFixed(2)}</td>
      <td>${o.order_status ?? "PROCESSED"}</td>
      <td class="mono">${o.order_timestamp || o.created_at || "—"}</td>
    </tr>
  `).join("");
}

function renderLogs() {
  const filter = els.logLevelFilter.value;
  const filtered = state.logs.filter((l) => filter === "ALL" || (l.log_level || l.level) === filter).slice(-120);
  if (filtered.length === 0) {
    els.logTerminal.innerHTML = `<div class="empty-state">No logs matching filter (${filter}).</div>`;
    return;
  }
  els.logTerminal.innerHTML = filtered.map((l) => {
    const lvl = l.log_level || l.level || "INFO";
    const msg = l.description || l.message || "";
    return `
      <div class="log-line">
        <span class="log-ts">${l.timestamp}</span>
        <span class="log-lvl ${lvl}">[${lvl}]</span>
        <span>${msg}</span>
      </div>
    `;
  }).join("");
  if (els.logAutoscroll.checked) {
    els.logTerminal.scrollTop = els.logTerminal.scrollHeight;
  }
}

function drawChart(canvasId, values, baselineValue) {
  const canvas = document.getElementById(canvasId);
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const w = canvas.clientWidth || 260;
  const h = canvas.height;
  canvas.width = w;
  ctx.clearRect(0, 0, w, h);

  const pts = values.slice(-20);
  const maxVal = Math.max(1, ...pts, baselineValue || 0) * 1.15;

  // Grid line
  ctx.strokeStyle = "#2E2E38";
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(0, h - 18);
  ctx.lineTo(w, h - 18);
  ctx.stroke();

  // Baseline dashed line
  if (baselineValue !== null && baselineValue !== undefined) {
    const by = h - 18 - ((baselineValue / maxVal) * (h - 28));
    ctx.save();
    ctx.setLineDash([4, 4]);
    ctx.strokeStyle = "#FFB51B";
    ctx.beginPath();
    ctx.moveTo(0, by);
    ctx.lineTo(w, by);
    ctx.stroke();
    ctx.restore();
  }

  if (pts.length === 0) return;
  ctx.strokeStyle = "#F52F78";
  ctx.lineWidth = 2;
  ctx.beginPath();
  pts.forEach((v, idx) => {
    const x = pts.length === 1 ? w / 2 : (idx / (pts.length - 1)) * (w - 16) + 8;
    const y = h - 18 - ((v / maxVal) * (h - 28));
    if (idx === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();
}

function renderCharts() {
  const hist = state.metricsHistory;
  const baseStages = state.baseline?.stages || {};
  const txBase = baseStages.transform || {};
  const storeBase = baseStages.store || {};

  drawChart("chart-latency", hist.map((m) => Number(m.processing_latency_ms || 0)), txBase.processing_latency_ms?.mean ?? null);
  drawChart("chart-db-latency", hist.filter((m) => m.stage === "store").map((m) => Number(m.database_write_latency_ms || 0)), storeBase.database_write_latency_ms?.mean ?? null);
  drawChart("chart-throughput", hist.map((m) => Number(m.pipeline_throughput || 0)), txBase.pipeline_throughput?.mean ?? null);
  drawChart("chart-error-rate", hist.map((m) => Number(m.error_rate || 0)), txBase.error_rate?.mean ?? 0);
  drawChart("chart-failed-orders", hist.map((m) => Number(m.failed_orders || 0)), txBase.failed_orders?.mean ?? 0);
}

async function loadInitialData() {
  try {
    const [statusRes, ordersRes, logsRes, metricsRes, incRes, baseRes] = await Promise.all([
      fetch("/api/pipeline/status").then((r) => r.json()),
      fetch("/api/orders?limit=100").then((r) => r.json()),
      fetch("/api/logs?limit=150").then((r) => r.json()),
      fetch("/api/metrics?limit=100").then((r) => r.json()),
      fetch("/api/incidents").then((r) => r.json()),
      fetch("/api/baseline").then((r) => r.json()),
    ]);
    state.orders = ordersRes.orders || [];
    state.logs = logsRes.logs || [];
    state.metricsHistory = metricsRes.metrics || [];
    state.baseline = baseRes.baseline || null;

    renderStatus(statusRes);
    if (statusRes.latest_detection) renderDetection(statusRes.latest_detection);
    renderIncident(incRes.signal);
    renderOrders();
    renderLogs();
    renderCharts();
  } catch (err) {
    els.feedback.textContent = `Initial load failed: ${err.message}`;
  }
}

function connectSSE() {
  if (state.eventSource) {
    state.eventSource.close();
  }
  setConnectionState(state.reconnectAttempts > 0 ? "RECONNECTING" : "DISCONNECTED");
  const es = new EventSource("/api/stream");
  state.eventSource = es;

  es.addEventListener("connected", (e) => {
    state.reconnectAttempts = 0;
    setConnectionState("CONNECTED");
    const parsed = JSON.parse(e.data);
    if (parsed.data?.status) renderStatus(parsed.data.status);
  });

  es.addEventListener("stage_started", () => fetch("/api/pipeline/status").then((r) => r.json()).then(renderStatus));
  es.addEventListener("stage_completed", () => fetch("/api/pipeline/status").then((r) => r.json()).then(renderStatus));

  es.addEventListener("order_generated", (e) => {
    const { data, timestamp } = JSON.parse(e.data);
    updateTimestamp(timestamp);
    if (data.order) {
      state.orders.push(data.order);
      if (state.orders.length > 200) state.orders = state.orders.slice(-200);
      renderOrders();
    }
  });

  es.addEventListener("order_ingested", (e) => {
    const { data, timestamp } = JSON.parse(e.data);
    updateTimestamp(timestamp);
    if (data.orders?.length) {
      state.orders = state.orders.concat(data.orders).slice(-200);
      renderOrders();
    }
  });

  es.addEventListener("log", (e) => {
    const { data, timestamp } = JSON.parse(e.data);
    updateTimestamp(timestamp);
    state.logs.push(data);
    if (state.logs.length > 400) state.logs = state.logs.slice(-400);
    renderLogs();
  });

  es.addEventListener("metric", (e) => {
    const { data, timestamp } = JSON.parse(e.data);
    updateTimestamp(timestamp);
    state.metricsHistory.push(data);
    if (state.metricsHistory.length > 150) state.metricsHistory = state.metricsHistory.slice(-150);
    renderCharts();
  });

  es.addEventListener("anomaly_detected", (e) => {
    const { data, timestamp } = JSON.parse(e.data);
    updateTimestamp(timestamp);
    renderDetection(data);
  });

  es.addEventListener("incident_generated", (e) => {
    const { data, timestamp } = JSON.parse(e.data);
    updateTimestamp(timestamp);
    renderIncident(data);
  });

  es.addEventListener("simulation_completed", (e) => {
    const { data, timestamp } = JSON.parse(e.data);
    updateTimestamp(timestamp);
    renderStatus(data);
    els.feedback.textContent = `Simulation finished (${data.last_status}).`;
  });

  es.onerror = () => {
    state.reconnectAttempts += 1;
    setConnectionState("RECONNECTING");
  };
}

els.btnStart.addEventListener("click", async () => {
  const fault_type = els.faultSelect.value;
  const order_count = Number(els.orderCountInput.value || 100);
  const endpoint = fault_type === "none" ? "/api/simulation/start" : "/api/simulation/fault";
  try {
    const res = await fetch(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ fault_type, order_count, stage_delay: 0.25 }),
    });
    const body = await res.json();
    if (!res.ok) throw new Error(body.detail || "Failed to start simulation");
    els.feedback.textContent = `Running simulation (fault=${fault_type}, orders=${order_count})...`;
    renderStatus(body.status);
  } catch (err) {
    els.feedback.textContent = err.message;
  }
});

els.btnStop.addEventListener("click", async () => {
  await fetch("/api/simulation/stop", { method: "POST" });
  els.feedback.textContent = "Stop signal sent to simulation.";
});

els.logLevelFilter.addEventListener("change", renderLogs);
els.ordersPrev.addEventListener("click", () => { if (state.ordersPage > 1) { state.ordersPage -= 1; renderOrders(); } });
els.ordersNext.addEventListener("click", () => { state.ordersPage += 1; renderOrders(); });

loadInitialData().then(connectSSE);
