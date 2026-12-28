"use strict";

const state = {
  hubs: [],
  routes: [],
  shipments: [],
  metrics: [],
  logs: [],
  incidents: [],
  selectedRemediationIncidentId: "",
  commandCenter: null,
  orderTelemetry: null,
  eventSource: null,
  refreshTimer: null,
  isRefreshing: false,
};

const els = {
  sseBadge: document.getElementById("sse-badge"),
  sseText: document.getElementById("sse-status-text"),
  hdrOrderStatus: document.getElementById("hdr-order-status"),
  hdrLogisticsStatus: document.getElementById("hdr-logistics-status"),
  lastEventTs: document.getElementById("last-event-ts"),
  scenarioSelect: document.getElementById("scenario-select"),
  shipmentCount: document.getElementById("shipment-count-input"),
  speedSelect: document.getElementById("speed-select"),
  btnStart: document.getElementById("btn-start"),
  btnPause: document.getElementById("btn-pause"),
  btnResume: document.getElementById("btn-resume"),
  btnStop: document.getElementById("btn-stop"),
  feedback: document.getElementById("control-feedback"),
  ordRate: document.getElementById("ord-rate-input"),
  ordFault: document.getElementById("ord-fault-select"),
  btnOrdStart: document.getElementById("btn-ord-start"),
  btnOrdStop: document.getElementById("btn-ord-stop"),
  ordFeedback: document.getElementById("ord-control-feedback"),
};

// Tab & Left Sidebar navigation
const pageTitles = {
  overview: "Command Center",
  orders: "Real-Time Order Stream",
  logistics: "Logistics Monitoring",
  performance: "Performance & Data Quality",
  incidents: "Incident Management",
  faults: "Fault Injection Center",
  remediation: "Impact & Remediation Center",
};

const sidebarEl = document.getElementById("sidebar");
const sidebarBackdropEl = document.getElementById("sidebar-backdrop");
const activePageTitleEl = document.getElementById("active-page-title");

function closeMobileSidebar() {
  sidebarEl?.classList.remove("mobile-open");
  sidebarBackdropEl?.classList.remove("mobile-open");
}

document.getElementById("sidebar-collapse")?.addEventListener("click", () => {
  const collapsed = sidebarEl?.classList.toggle("collapsed");
  try {
    localStorage.setItem("ic-sidebar-collapsed", collapsed ? "1" : "0");
  } catch (_) {}
});

try {
  if (localStorage.getItem("ic-sidebar-collapsed") === "1") {
    sidebarEl?.classList.add("collapsed");
  }
} catch (_) {}

document.getElementById("sidebar-mobile-toggle")?.addEventListener("click", () => {
  sidebarEl?.classList.toggle("mobile-open");
  sidebarBackdropEl?.classList.toggle("mobile-open");
});

sidebarBackdropEl?.addEventListener("click", closeMobileSidebar);

document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
    if (activePageTitleEl) {
      activePageTitleEl.textContent = pageTitles[btn.dataset.tab] || "Command Center";
    }
    closeMobileSidebar();
    if (btn.dataset.tab === "performance") renderAllCharts();
    if (btn.dataset.tab === "logistics") renderMap();
  });
});

// Dark / Light theme toggle (defaults to Dark, persisted in localStorage)
(function initThemeToggle() {
  const btn = document.getElementById("theme-toggle");
  const sunIcon = document.getElementById("theme-icon-sun");
  const moonIcon = document.getElementById("theme-icon-moon");
  const applyTheme = (theme) => {
    const isLight = theme === "light";
    if (isLight) {
      document.documentElement.setAttribute("data-theme", "light");
    } else {
      document.documentElement.removeAttribute("data-theme");
    }
    if (btn) {
      const nextLabel = isLight ? "Switch to dark theme" : "Switch to light theme";
      btn.setAttribute("aria-label", nextLabel);
      btn.setAttribute("title", nextLabel);
    }
    if (sunIcon) sunIcon.style.display = isLight ? "none" : "block";
    if (moonIcon) moonIcon.style.display = isLight ? "block" : "none";
  };

  let saved = "dark";
  try {
    saved = localStorage.getItem("ic-theme") === "light" ? "light" : "dark";
  } catch (_) {}
  applyTheme(saved);

  btn?.addEventListener("click", () => {
    const next = document.documentElement.getAttribute("data-theme") === "light" ? "dark" : "light";
    try {
      localStorage.setItem("ic-theme", next);
    } catch (_) {}
    applyTheme(next);
  });
})();

function setConnectionState(status) {
  els.sseBadge.className = `sse-badge ${status.toLowerCase()}`;
  els.sseText.textContent = status;
}

function scheduleRefresh(delayMs = 750) {
  if (state.refreshTimer) return;
  state.refreshTimer = setTimeout(() => {
    state.refreshTimer = null;
    refreshAll();
  }, delayMs);
}

function renderCommandCenter(cc) {
  if (!cc) return;
  state.commandCenter = cc;
  const ord = cc.order_pipeline || {};
  const log = cc.logistics_pipeline || {};

  if (els.hdrOrderStatus) els.hdrOrderStatus.textContent = ord.status || "STOPPED";
  if (els.hdrLogisticsStatus) els.hdrLogisticsStatus.textContent = log.status || "IDLE";
  document.getElementById("cc-last-updated").textContent = `Updated: ${cc.timestamp || "—"}`;
  document.getElementById("cc-source-badge").textContent = ord.source_label || "local_synthetic_demo";

  const banner = document.getElementById("overall-health-banner");
  const healthText = document.getElementById("overall-health-text");
  const healthDesc = document.getElementById("overall-health-desc");
  const h = cc.overall_health || "STOPPED";
  healthText.textContent = h;

  if (h === "HEALTHY") {
    banner.className = "health-banner healthy";
    healthDesc.textContent = "Pipelines are running normally with zero active faults or incidents.";
  } else if (h === "WARNING") {
    banner.className = "health-banner warning";
    healthDesc.textContent = "Elevated validation rejection rate or telemetry exporter warning detected.";
  } else if (h === "INCIDENT DETECTED") {
    banner.className = "health-banner incident";
    healthDesc.textContent = "Active fault or open incident detected. Inspect Incident Management (Tab 5).";
  } else {
    banner.className = "health-banner stopped";
    healthDesc.textContent = "Both pipelines are currently stopped. Start Order Stream or Logistics Simulation to observe live activity.";
  }

  // Live Fault & Error Alert on Front Page
  const errBox = document.getElementById("cc-error-alert");
  const errList = document.getElementById("cc-error-list");
  const errBadge = document.getElementById("cc-active-fault-badge");
  const recentErrs = ord.recent_errors || [];
  if ((ord.active_fault && ord.active_fault !== "none") || recentErrs.length > 0) {
    errBox.style.display = "block";
    errBadge.textContent = `FAULT: ${String(ord.active_fault || "none").toUpperCase()}`;
    errList.innerHTML = recentErrs.length
      ? recentErrs.map((msg) => `<div class="info-box"><span class="tag ERROR">ERROR</span> ${msg}</div>`).join("")
      : `<div class="info-box">Fault <strong>${ord.active_fault}</strong> is active. Waiting for next event window...</div>`;
  } else {
    errBox.style.display = "none";
  }

  // Order Pipeline Summary Cards
  document.getElementById("cc-ord-received").textContent = ord.events_received_total ?? 0;
  document.getElementById("cc-ord-validated").textContent = ord.events_validated_total ?? 0;
  document.getElementById("cc-ord-processed").textContent = ord.events_processed_total ?? 0;
  document.getElementById("cc-ord-rejected").textContent = ord.events_rejected_total ?? 0;
  document.getElementById("cc-ord-failed").textContent = ord.events_failed_total ?? 0;
  document.getElementById("cc-ord-revenue").textContent = `$${Number(ord.historical_total_revenue || 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  document.getElementById("cc-ord-latency").textContent = `${Number(ord.avg_latency_ms || 0).toFixed(1)} ms`;
  document.getElementById("cc-ord-rate").textContent = `${Number(ord.current_throughput_eps || 0).toFixed(1)} /s`;

  // Logistics Summary Cards
  document.getElementById("kpi-total").textContent = log.total_shipments_historical ?? 0;
  document.getElementById("kpi-transit").textContent = log.active_shipments ?? 0;
  document.getElementById("kpi-delivered").textContent = log.delivered_shipments_historical ?? 0;
  document.getElementById("kpi-risk").textContent = log.failed_or_delayed_historical ?? 0;
  document.getElementById("kpi-incidents").textContent = log.active_logistics_incidents ?? 0;
  document.getElementById("kpi-throughput").textContent = `${Number(log.current_throughput || 0).toFixed(1)} /s`;

  // Component Health Grid
  const healthGrid = document.getElementById("component-health-grid");
  const compEntries = Object.entries(cc.component_health || {});
  healthGrid.innerHTML = compEntries.map(([key, info]) => `
    <div class="health-item">
      <div class="health-item-top">
        <span>${key.replace(/_/g, " ").toUpperCase()}</span>
        <span class="tag ${info.status}">${info.status}</span>
      </div>
      <div class="health-item-detail">${info.detail || ""}</div>
    </div>
  `).join("");

  // Recent Incidents on Overview
  const recTbody = document.getElementById("cc-recent-incidents-tbody");
  const rec = cc.recent_incidents || [];
  recTbody.innerHTML = rec.length
    ? rec.slice(0, 6).map((i) => `
      <tr>
        <td class="mono">${i.incident_id}</td>
        <td class="mono">${i.pipeline}</td>
        <td><span class="tag ${i.severity}">${i.severity}</span></td>
        <td>${i.failure_domain}</td>
        <td><span class="tag ${i.investigation_status}">${i.investigation_status}</span></td>
      </tr>
    `).join("")
    : `<tr><td colspan="5" class="empty-state">No incidents detected.</td></tr>`;
}

function renderOrderPage(ord) {
  if (!ord) return;
  state.orderTelemetry = ord;
  const running = Boolean(ord.pipeline_running);
  els.btnOrdStart.disabled = running;
  els.btnOrdStop.disabled = !running;
  els.ordFeedback.textContent = running
    ? `Streaming ${ord.current_throughput_eps} events/sec (fault=${ord.active_fault})`
    : "Order stream stopped.";

  document.getElementById("ord-source-tag").textContent = ord.source_label || "local_synthetic_demo";
  document.getElementById("m-received").textContent = ord.events_received_total ?? 0;
  document.getElementById("m-validated").textContent = ord.events_validated_total ?? 0;
  document.getElementById("m-processed").textContent = ord.events_processed_total ?? 0;
  document.getElementById("m-rejected").textContent = ord.events_rejected_total ?? 0;
  document.getElementById("m-failed").textContent = ord.events_failed_total ?? 0;
  document.getElementById("m-latency").textContent = `${Number(ord.processing_duration_ms || 0).toFixed(1)} ms`;
  document.getElementById("m-running").textContent = running ? "1" : "0";
  document.getElementById("m-connected").textContent = ord.source_connected ? "1" : "0";
  document.getElementById("m-hist-rev").textContent = `$${Number(ord.historical_total_revenue || 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

  const ordTbody = document.getElementById("recent-orders-tbody");
  const orders = ord.recent_orders || [];
  ordTbody.innerHTML = orders.length
    ? orders.map((o) => `
      <tr>
        <td class="mono">${o.order_id}</td>
        <td class="mono">${o.product_id}</td>
        <td>${o.customer_region}</td>
        <td>${o.quantity}</td>
        <td class="mono">$${Number(o.total_amount || 0).toFixed(2)}</td>
        <td class="mono">${o.order_timestamp || ""}</td>
      </tr>
    `).join("")
    : `<tr><td colspan="6" class="empty-state">No processed orders yet.</td></tr>`;

  const rejTbody = document.getElementById("recent-rejections-tbody");
  const rejs = ord.recent_rejections || [];
  rejTbody.innerHTML = rejs.length
    ? rejs.map((r) => `
      <tr>
        <td class="mono">${r.stage}</td>
        <td><span class="tag ERROR">${r.status}</span></td>
        <td class="mono">${r.fault_type}</td>
        <td>${r.error_message}</td>
      </tr>
    `).join("")
    : `<tr><td colspan="4" class="empty-state">No rejections or failures recorded.</td></tr>`;

  // Update Fault Center Order status
  document.getElementById("fi-ord-badge").textContent = `ACTIVE: ${String(ord.active_fault || "none").toUpperCase()}`;
  document.getElementById("fi-ord-status").innerHTML = `
    <h4>Order Fault Telemetry</h4>
    <div>Active Fault: <strong>${ord.active_fault || "none"}</strong> (Pipeline: ${ord.status})</div>
    <div>Fault Window: ${ord.fault_started_at || "—"} &rarr; ${ord.fault_ended_at || "Active / None"}</div>
    <div>Impact: Rejected=${ord.events_rejected_total}, Failed=${ord.events_failed_total}, Incidents=${ord.incidents_detected}</div>
  `;
}

function updateSimButtons(simStatus) {
  const running = simStatus.status === "RUNNING";
  const paused = simStatus.status === "PAUSED";
  els.btnStart.disabled = running || paused;
  els.btnPause.disabled = !running;
  els.btnResume.disabled = !paused;
  els.btnStop.disabled = !(running || paused);

  if (simStatus.status === "COMPLETED") els.feedback.textContent = "Completed.";
  else if (simStatus.status === "STOPPED") els.feedback.textContent = "Stopped.";
  else if (simStatus.status === "IDLE") els.feedback.textContent = "Ready.";

  document.getElementById("fi-log-badge").textContent = simStatus.status || "IDLE";
  document.getElementById("fi-log-status").innerHTML = `
    <h4>Logistics Fault Status</h4>
    <div>Status: <strong>${simStatus.status}</strong> &bull; Scenario: <strong>${simStatus.scenario}</strong></div>
    <div>Run ID: <span class="mono">${simStatus.run_id || "—"}</span> &bull; Events: ${simStatus.generated_event_count || 0}</div>
  `;

  if (simStatus.stages) {
    const order = ["INGESTION", "VALIDATION", "TRANSFORMATION", "PROCESSING", "STORAGE"];
    document.getElementById("obs-stage-badge").textContent = simStatus.current_stage || "IDLE";
    document.getElementById("pipeline-stages").innerHTML = order.map((k) => {
      const s = simStatus.stages[k] || { status: "IDLE", events: 0, failures: 0, latency_ms: 0 };
      return `
        <div class="stage-card ${s.status}">
          <div class="stage-top"><span>${k}</span><span class="tag ${s.status}">${s.status}</span></div>
          <div class="stage-stats"><span>Events: ${s.events}</span><span>Fail: ${s.failures}</span><span>${Number(s.latency_ms || 0).toFixed(0)}ms</span></div>
        </div>
      `;
    }).join("");
  }
}

function renderMap() {
  const svg = document.getElementById("logistics-map");
  if (!svg || !state.hubs.length) return;
  const coords = {
    "HUB-BOM": [160, 130],
    "HUB-DEL": [420, 55],
    "HUB-HYD": [430, 165],
    "HUB-BLR-SORT": [430, 255],
    "HUB-BLR-DLV": [585, 255],
    "HUB-MAA": [730, 255],
  };

  const delayedHubs = new Set(state.shipments.filter((s) => s.shipment_status === "DELAYED" || s.shipment_status === "EXCEPTION").map((s) => s.current_hub));
  const counts = {};
  state.shipments.forEach((s) => { counts[s.current_hub] = (counts[s.current_hub] || 0) + 1; });

  let html = "";
  state.routes.forEach((r) => {
    const hops = JSON.parse(r.hops_json || "[]");
    for (let i = 0; i < hops.length - 1; i++) {
      const a = coords[hops[i]];
      const b = coords[hops[i + 1]];
      if (a && b) html += `<line x1="${a[0]}" y1="${a[1]}" x2="${b[0]}" y2="${b[1]}" stroke="#3A3A48" stroke-width="3" stroke-dasharray="6,4" />`;
    }
  });

  state.hubs.forEach((h) => {
    const pos = coords[h.hub_id] || [100, 100];
    const isAlert = delayedHubs.has(h.hub_id);
    const fill = isAlert ? "#F52F78" : "#FFB51B";
    const cnt = counts[h.hub_id] || 0;
    html += `
      <circle cx="${pos[0]}" cy="${pos[1]}" r="${isAlert ? 16 : 12}" fill="${fill}" fill-opacity="0.22" stroke="${fill}" stroke-width="2.5" />
      <text x="${pos[0]}" y="${pos[1] + 4}" text-anchor="middle" fill="#F5F7FA" font-size="10" font-weight="700">${cnt}</text>
      <text x="${pos[0]}" y="${pos[1] + 30}" text-anchor="middle" fill="#9CA3AF" font-size="11">${h.name}</text>
    `;
  });
  svg.innerHTML = html;
}

function renderShipments() {
  const filter = document.getElementById("shipment-status-filter").value;
  const rows = state.shipments.filter((s) => filter === "ALL" || s.shipment_status === filter).slice(0, 60);
  const tbody = document.getElementById("shipments-tbody");
  tbody.innerHTML = rows.length
    ? rows.map((s) => `
      <tr class="clickable" onclick="loadShipmentTimeline('${s.shipment_id}')">
        <td class="mono">${s.shipment_id}</td>
        <td class="mono">${s.origin_hub} &rarr; ${s.destination_hub}</td>
        <td class="mono">${s.current_hub}</td>
        <td><span class="tag ${s.shipment_status}">${s.shipment_status}</span></td>
        <td class="mono">${s.delay_minutes ? `+${s.delay_minutes}m` : "0m"}</td>
      </tr>
    `).join("")
    : `<tr><td colspan="5" class="empty-state">No matching shipments.</td></tr>`;
}

window.loadShipmentTimeline = async function (shipmentId) {
  document.getElementById("selected-shipment-id").textContent = shipmentId;
  const res = await fetch(`/api/shipments/${shipmentId}`).then((r) => r.json());
  const el = document.getElementById("shipment-timeline");
  if (!res.events || !res.events.length) {
    el.innerHTML = `<div class="empty-state">No events found.</div>`;
    return;
  }
  el.innerHTML = res.events.map((ev) => {
    const p = JSON.parse(ev.payload_json || "{}");
    return `
      <div class="info-box">
        <h4>${ev.event_type} <span class="tag ${ev.status}">${ev.status}</span></h4>
        <div class="mono" style="color:#9CA3AF;font-size:0.72rem">${ev.timestamp} &bull; ${ev.hub_id || ""}</div>
        <div>${p.message || ""}</div>
      </div>
    `;
  }).join("");
};

function renderIncidents() {
  const tbody = document.getElementById("incidents-tbody");
  tbody.innerHTML = state.incidents.length
    ? state.incidents.map((inc) => `
      <tr>
        <td class="mono">${inc.incident_id}</td>
        <td class="mono">${inc.pipeline}</td>
        <td><span class="tag ${inc.severity}">${inc.severity}</span></td>
        <td>${inc.failure_domain}</td>
        <td class="mono">${inc.first_detected_at || ""}</td>
        <td>${inc.evidence_count ?? 0}</td>
        <td><span class="tag ${inc.investigation_status}">${inc.investigation_status}</span></td>
        <td>${inc.confidence !== null && inc.confidence !== undefined ? `${inc.confidence}%` : "—"}</td>
        <td><span class="tag ${inc.verification_status === "VERIFIED" ? "VERIFIED" : "PENDING"}">${inc.verification_status}</span></td>
        <td><button class="btn-sm" onclick="investigateIncident('${inc.incident_id}')">Investigate</button></td>
      </tr>
    `).join("")
    : `<tr><td colspan="10" class="empty-state">No incidents recorded yet.</td></tr>`;
}

window.investigateIncident = async function (incidentId) {
  document.getElementById("inv-mode-badge").textContent = "INVESTIGATING...";
  const res = await fetch(`/api/command-center/incidents/${incidentId}/investigate`, { method: "POST" }).then((r) => r.json());
  const d = res.diagnosis;
  const rep = res.report || {};
  const imp = res.impact;

  document.getElementById("inv-mode-badge").textContent = `${d.investigation_mode} (${d.root_cause.confidence}%)`;
  document.getElementById("investigation-panel").innerHTML = `
    <div class="info-box">
      <h4>1. What happened &amp; 2. Affected Pipeline</h4>
      <div>${rep.summary || d.root_cause.claim}</div>
      <div class="mono" style="color:#9CA3AF;font-size:0.72rem;margin-top:4px">Domain: ${d.classification.failure_domain} &bull; Severity: ${d.classification.severity}</div>
    </div>
    <div class="info-box">
      <h4>3. Evidence Collected (${(rep.confirmed_observations || []).length} items)</h4>
      ${(rep.confirmed_observations || []).map((o) => `<div><strong>[${o.evidence_id}]</strong> ${o.observation}</div>`).join("") || "<div>See evidence.json</div>"}
    </div>
    <div class="info-box">
      <h4>4. Root Cause &amp; 5. Hypotheses Considered</h4>
      <div><strong>Selected Cause:</strong> ${d.root_cause.claim}</div>
      ${(d.hypotheses || []).map((h) => `<div><strong>${h.hypothesis_id}</strong> [${h.status}]: ${h.description}</div>`).join("")}
    </div>
    <div class="info-box">
      <h4>6. Confidence, 7. Recommendations &amp; 8. Verification</h4>
      <div>Confidence: <strong>${d.root_cause.confidence}%</strong> &bull; Claim Verified: <strong>${d.validation?.is_valid ? "VERIFIED" : "PENDING VERIFICATION"}</strong></div>
      ${(rep.recommended_actions || []).map((a) => `<div>&bull; ${a}</div>`).join("")}
    </div>
  `;

  document.getElementById("impact-panel").innerHTML = imp
    ? `
      <div class="info-box">
        <h4>Current Simulated Logistics Impact</h4>
        <div>Affected Shipments: <strong>${imp.affected_shipments}</strong> / ${imp.total_shipments_in_run}</div>
        <div>Potential SLA Breaches: <strong>${imp.potential_sla_breaches}</strong> &bull; Avg Delay: <strong>${imp.average_delay_minutes} min</strong></div>
      </div>
      ${(imp.what_if_scenarios || []).map((w) => `
        <div class="info-box">
          <h4>What-If: ${w.scenario_name}</h4>
          <div>Projected Affected: <strong>${w.projected_affected_shipments}</strong> (down from ${w.current_affected_shipments})</div>
          <div>Projected Avg Delay: <strong>${w.projected_avg_delay_minutes} min</strong> (${w.estimated_delay_reduction_pct}% reduction)</div>
        </div>
      `).join("")}
    `
    : `<div class="empty-state">Order pipeline incident — no logistics shipment impact projection applicable.</div>`;
  scheduleRefresh(200);
};

function renderLogs() {
  const filter = document.getElementById("log-level-filter").value;
  const rows = state.logs.filter((l) => filter === "ALL" || (l.log_level || l.level) === filter).slice(-80);
  const term = document.getElementById("log-terminal");
  term.innerHTML = rows.map((l) => {
    const lvl = l.log_level || l.level || "INFO";
    return `<div class="log-line"><span class="log-ts">${l.timestamp}</span><span class="log-lvl ${lvl}">[${lvl}]</span><span>${l.description || l.message || ""}</span></div>`;
  }).join("") || `<div class="empty-state">No logs yet.</div>`;
  term.scrollTop = term.scrollHeight;
}

function drawLabeledChart(id, vals, unit, color = "#F52F78", secondaryVals = null) {
  const canvas = document.getElementById(id);
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const w = canvas.clientWidth || 320;
  const h = canvas.height;
  canvas.width = w;
  ctx.clearRect(0, 0, w, h);

  const pts = vals.slice(-30);
  if (!pts.length) {
    ctx.fillStyle = "#9CA3AF";
    ctx.font = "12px Inter, sans-serif";
    ctx.fillText("No telemetry samples yet. Start pipeline to record real values.", 12, h / 2);
    return;
  }

  const allVals = secondaryVals ? pts.concat(secondaryVals.slice(-30)) : pts;
  const maxV = Math.max(1, ...allVals) * 1.15;
  const minV = 0;

  // Axis lines & min/max labels
  ctx.strokeStyle = "#2E2E38";
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(38, 10);
  ctx.lineTo(38, h - 20);
  ctx.lineTo(w - 10, h - 20);
  ctx.stroke();

  ctx.fillStyle = "#9CA3AF";
  ctx.font = "10px JetBrains Mono, monospace";
  ctx.fillText(`${maxV.toFixed(1)}${unit}`, 2, 16);
  ctx.fillText(`${minV}${unit}`, 2, h - 22);

  const plotSeries = (series, strokeColor) => {
    ctx.strokeStyle = strokeColor;
    ctx.lineWidth = 2;
    ctx.beginPath();
    series.forEach((v, i) => {
      const x = series.length === 1 ? (w + 38) / 2 : 42 + (i / (series.length - 1)) * (w - 56);
      const y = (h - 22) - ((v / maxV) * (h - 34));
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();
  };

  plotSeries(pts, color);
  if (secondaryVals && secondaryVals.length) plotSeries(secondaryVals.slice(-30), "#22C55E");
}

function renderAllCharts() {
  const hist = state.orderTelemetry?.history || [];
  const ordThroughput = hist.map((h) => Number(h.throughput_eps || 0));
  const ordLatency = hist.map((h) => Number(h.avg_latency_ms || 0));
  const ordErrRate = hist.map((h) => (Number(h.events_failed || 0) / Math.max(1, Number(h.events_received || 1))) * 100);
  const ordRejRate = hist.map((h) => (Number(h.events_rejected || 0) / Math.max(1, Number(h.events_received || 1))) * 100);
  const ordRev = hist.map((h) => Number(h.total_revenue || 0));
  const ordRec = hist.map((h) => Number(h.events_received || 0));
  const ordProc = hist.map((h) => Number(h.events_processed || 0));
  const logDbLat = state.metrics.map((m) => Number(m.database_latency_ms || 0));

  const last = (arr) => (arr.length ? arr[arr.length - 1] : 0);
  const avg = (arr) => (arr.length ? arr.reduce((a, b) => a + b, 0) / arr.length : 0);

  document.getElementById("stat-throughput").textContent = `Latest: ${last(ordThroughput).toFixed(1)} /s | Avg: ${avg(ordThroughput).toFixed(1)} /s`;
  document.getElementById("stat-ord-latency").textContent = `Latest: ${last(ordLatency).toFixed(1)} ms | Max: ${Math.max(0, ...ordLatency).toFixed(1)} ms`;
  document.getElementById("stat-db-latency").textContent = `Latest: ${last(logDbLat).toFixed(1)} ms`;
  document.getElementById("stat-error-rate").textContent = `Latest: ${last(ordErrRate).toFixed(1)}%`;
  document.getElementById("stat-rejection-rate").textContent = `Latest: ${last(ordRejRate).toFixed(1)}%`;
  document.getElementById("stat-revenue").textContent = `Latest: $${last(ordRev).toFixed(2)}`;
  document.getElementById("stat-rec-proc").textContent = `Latest: ${last(ordRec)} rec / ${last(ordProc)} proc`;

  drawLabeledChart("chart-ord-throughput", ordThroughput, "/s", "#38BDF8");
  drawLabeledChart("chart-ord-latency", ordLatency, "ms", "#FFB51B");
  drawLabeledChart("chart-db-latency", logDbLat, "ms", "#F52F78");
  drawLabeledChart("chart-error-rate", ordErrRate, "%", "#F52F78");
  drawLabeledChart("chart-rejection-rate", ordRejRate, "%", "#FFB51B");
  drawLabeledChart("chart-revenue", ordRev, "$", "#22C55E");
  drawLabeledChart("chart-rec-proc", ordRec, "", "#38BDF8", ordProc);
}

window.triggerOrderFault = async function (faultType) {
  const msg = faultType === "none"
    ? "Reset Order Pipeline to normal operations?"
    : `Inject controlled fault '${faultType}' into the Order Pipeline?`;
  if (!window.confirm(msg)) return;
  const ord = state.orderTelemetry;
  if (!ord || !ord.pipeline_running) {
    await fetch("/api/orders/stream/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ events_per_second: Number(els.ordRate.value || 1.0), fault_type: faultType }),
    });
  } else {
    await fetch("/api/orders/stream/fault", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ fault_type: faultType }),
    });
  }
  scheduleRefresh(250);
};

window.triggerLogisticsFault = async function (scenario) {
  if (!window.confirm(`Start Logistics Simulation with fault scenario '${scenario}'?`)) return;
  await fetch("/api/simulation/start", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ scenario, shipment_count: 25, speed: 2.0 }),
  });
  scheduleRefresh(250);
};

async function refreshAll() {
  if (state.isRefreshing) return;
  state.isRefreshing = true;
  try {
    const [cc, ov, sim, shps, met, logs, inc] = await Promise.all([
      fetch("/api/command-center/overview").then((r) => r.json()),
      fetch("/api/dashboard/overview").then((r) => r.json()),
      fetch("/api/simulation/status").then((r) => r.json()),
      fetch("/api/shipments?limit=100").then((r) => r.json()),
      fetch("/api/metrics?limit=60").then((r) => r.json()),
      fetch("/api/logs?limit=100").then((r) => r.json()),
      fetch("/api/command-center/incidents").then((r) => r.json()),
    ]);
    if (ov.hubs) state.hubs = ov.hubs;
    if (ov.routes) state.routes = ov.routes;
    state.shipments = shps.shipments || [];
    state.metrics = met.metrics || [];
    state.logs = logs.logs || [];
    state.incidents = inc.incidents || [];

    renderCommandCenter(cc);
    renderOrderPage(cc.order_pipeline);
    updateSimButtons(sim);
    renderMap();
    renderShipments();
    renderIncidents();
    syncRemediationIncidentSelect();
    renderLogs();
    renderAllCharts();
    if (els.lastEventTs) els.lastEventTs.textContent = cc.timestamp || new Date().toISOString();
  } finally {
    state.isRefreshing = false;
  }
}

function connectSSE() {
  const es = new EventSource("/api/stream");
  state.eventSource = es;

  es.addEventListener("connected", (e) => {
    setConnectionState("CONNECTED");
    const parsed = JSON.parse(e.data);
    if (els.lastEventTs) els.lastEventTs.textContent = parsed.timestamp;
    if (parsed.data?.status) updateSimButtons(parsed.data.status);
  });

  ["simulation_started", "simulation_paused", "simulation_resumed", "simulation_completed",
   "order_stream_started", "order_stream_stopped", "order_stream_fault_changed",
   "shipment_event", "metric_updated", "incident_created"].forEach((evName) => {
    es.addEventListener(evName, () => scheduleRefresh(750));
  });

  es.addEventListener("approval_updated", (e) => {
    try {
      const parsed = JSON.parse(e.data);
      const updatedId = parsed.data?.incident_id;
      if (updatedId && updatedId === state.selectedRemediationIncidentId) {
        loadApprovalStatus(updatedId);
      }
    } catch (_) {
      // Ignore malformed SSE payload
    }
  });

  es.onerror = () => setConnectionState("RECONNECTING");
}

els.btnOrdStart.addEventListener("click", async () => {
  const events_per_second = Number(els.ordRate.value || 1.0);
  const fault_type = els.ordFault.value || "none";
  const res = await fetch("/api/orders/stream/start", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ events_per_second, fault_type }),
  });
  const body = await res.json();
  els.ordFeedback.textContent = res.ok ? `Started ${events_per_second}/s (${fault_type})` : body.detail;
  scheduleRefresh(250);
});

els.btnOrdStop.addEventListener("click", async () => {
  await fetch("/api/orders/stream/stop", { method: "POST" });
  scheduleRefresh(250);
});

els.btnStart.addEventListener("click", async () => {
  const scenario = els.scenarioSelect.value;
  const shipment_count = Number(els.shipmentCount.value || 25);
  const speed = Number(els.speedSelect.value || 1.0);
  const res = await fetch("/api/simulation/start", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ scenario, shipment_count, speed }),
  });
  const body = await res.json();
  els.feedback.textContent = res.ok ? `Running ${scenario}...` : body.detail;
});

els.btnPause.addEventListener("click", () => fetch("/api/simulation/pause", { method: "POST" }));
els.btnResume.addEventListener("click", () => fetch("/api/simulation/resume", { method: "POST" }));
els.btnStop.addEventListener("click", () => fetch("/api/simulation/stop", { method: "POST" }));
document.getElementById("shipment-status-filter").addEventListener("change", renderShipments);
document.getElementById("log-level-filter").addEventListener("change", renderLogs);

// Gentle 3s background sync so external stream.py terminal processes show up live
setInterval(() => scheduleRefresh(100), 3000);
refreshAll().then(connectSSE);

// --- PHASE 4 & 5: IMPACT ANALYSIS & REMEDIATION CENTER ---
function syncRemediationIncidentSelect() {
  const sel = document.getElementById("rem-incident-select");
  if (!sel) return;
  const current = state.selectedRemediationIncidentId;
  const opts = ['<option value="">-- Select an Incident --</option>'].concat(
    state.incidents.map(
      (i) => `<option value="${i.incident_id}">${i.incident_id} (${i.severity} • ${i.pipeline})</option>`
    )
  );
  sel.innerHTML = opts.join("");
  if (current && state.incidents.some((i) => i.incident_id === current)) {
    sel.value = current;
  } else if (current) {
    state.selectedRemediationIncidentId = "";
    resetRemediationUI();
  }
  updateRemButtons();
}

function updateRemButtons() {
  const hasId = Boolean(state.selectedRemediationIncidentId);
  const b1 = document.getElementById("btn-analyze-impact");
  const b2 = document.getElementById("btn-gen-remediation");
  const b3 = document.getElementById("btn-refresh-analysis");
  if (b1) b1.disabled = !hasId;
  if (b2) b2.disabled = !hasId;
  if (b3) b3.disabled = !hasId;
}

function setRemError(msg) {
  const box = document.getElementById("rem-error-banner");
  if (!box) return;
  if (!msg) {
    box.style.display = "none";
    box.innerHTML = "";
  } else {
    box.style.display = "block";
    box.innerHTML = `<span class="tag ERROR">API ERROR</span> ${msg}`;
  }
}

function resetRemediationUI() {
  setRemError("");
  document.getElementById("rem-ov-status-badge").textContent = "NO INCIDENT SELECTED";
  document.getElementById("rem-overview-grid").innerHTML = `<div class="empty-state">Select an incident and run analysis to view overview details.</div>`;
  document.getElementById("rem-impact-category").textContent = "CATEGORY: —";
  document.getElementById("rem-kpi-orders").textContent = "—";
  document.getElementById("rem-kpi-orders-status").textContent = "Status: —";
  document.getElementById("rem-kpi-revenue").textContent = "—";
  document.getElementById("rem-kpi-revenue-status").textContent = "Status: —";
  document.getElementById("rem-kpi-hubs").textContent = "—";
  document.getElementById("rem-kpi-hubs-status").textContent = "Hubs: —";
  document.getElementById("rem-kpi-shipments").textContent = "—";
  document.getElementById("rem-kpi-shipments-status").textContent = "Status: —";
  document.getElementById("rem-impact-details").innerHTML = "";
  document.getElementById("rem-steps-container").innerHTML = `<div class="empty-state">Click "Generate Remediation" to build evidence-grounded recommendations.</div>`;
  document.getElementById("rem-risks-container").innerHTML = `<div class="empty-state">Risk assessment will appear after remediation generation.</div>`;
  document.getElementById("rem-validation-container").innerHTML = `<div class="empty-state">Validation steps appear here after remediation generation.</div>`;
  document.getElementById("rem-rollback-container").innerHTML = `<div class="empty-state">Rollback considerations appear here after remediation generation.</div>`;
  resetApprovalUI();
}

function renderImpactAndOverview(data, expectedIncidentId) {
  if (state.selectedRemediationIncidentId !== expectedIncidentId) return;
  const ov = data.overview || {};
  const imp = data.impact || {};

  document.getElementById("rem-ov-status-badge").textContent = `${ov.status || "OPEN"} • ${ov.severity || "UNKNOWN"}`;
  document.getElementById("rem-overview-grid").innerHTML = `
    <div class="kpi-card"><span class="kpi-label">Incident ID</span><span class="kpi-value mono" style="font-size:1rem">${ov.incident_id || "—"}</span></div>
    <div class="kpi-card"><span class="kpi-label">Category</span><span class="kpi-value" style="font-size:1rem">${ov.category || "—"}</span></div>
    <div class="kpi-card"><span class="kpi-label">Severity</span><span class="kpi-value accent" style="font-size:1rem">${ov.severity || "UNKNOWN"}</span></div>
    <div class="kpi-card"><span class="kpi-label">Failed Stage</span><span class="kpi-value mono" style="font-size:1rem">${ov.failed_stage || "UNKNOWN"}</span></div>
    <div class="kpi-card"><span class="kpi-label">Confidence</span><span class="kpi-value" style="font-size:1rem">${ov.confidence !== null && ov.confidence !== undefined ? `${ov.confidence}%` : "UNKNOWN"}</span></div>
    <div class="kpi-card"><span class="kpi-label">Root Cause</span><span class="kpi-hint" style="font-size:0.8rem;color:#F5F7FA">${ov.root_cause || "Diagnosis not yet available"}</span></div>
  `;

  document.getElementById("rem-impact-category").textContent = `CATEGORY: ${imp.category || "—"}`;
  const ord = imp.affected_orders || {};
  const rev = imp.revenue_impact || {};
  const shps = imp.affected_shipments || {};
  const hubs = imp.affected_hubs || [];

  document.getElementById("rem-kpi-orders").textContent = ord.value !== null && ord.value !== undefined ? ord.value : (ord.status || "UNKNOWN");
  document.getElementById("rem-kpi-orders-status").textContent = `Status: ${ord.status || "UNKNOWN"}`;

  if (rev.value !== null && rev.value !== undefined) {
    document.getElementById("rem-kpi-revenue").textContent = `$${Number(rev.value).toFixed(2)}`;
  } else {
    document.getElementById("rem-kpi-revenue").textContent = rev.disruption_detected ? "DISRUPTION (LOSS UNKNOWN)" : (rev.status || "UNKNOWN");
  }
  document.getElementById("rem-kpi-revenue-status").textContent = `Status: ${rev.status || "UNKNOWN"}`;

  document.getElementById("rem-kpi-hubs").textContent = hubs.length ? hubs.length : (imp.category === "LOGISTICS" ? "0" : "N/A");
  document.getElementById("rem-kpi-hubs-status").textContent = hubs.length ? hubs.join(", ") : "No affected hubs";

  document.getElementById("rem-kpi-shipments").textContent = shps.value !== null && shps.value !== undefined ? shps.value : (shps.status || "UNKNOWN");
  document.getElementById("rem-kpi-shipments-status").textContent = `Status: ${shps.status || "UNKNOWN"}`;

  const lims = imp.limitations || [];
  const evIds = imp.evidence || [];
  document.getElementById("rem-impact-details").innerHTML = `
    <div class="info-box">
      <h4>Impact Evidence &amp; Stages</h4>
      <div><strong>Affected Stages:</strong> ${(imp.affected_stages || []).join(", ") || "None identified"}</div>
      <div><strong>Evidence IDs:</strong> ${evIds.join(", ") || "None"}</div>
    </div>
    ${lims.length ? `<div class="info-box" style="border-left:4px solid #FFB51B"><h4>Known Limitations</h4>${lims.map((l) => `<div>&bull; ${l}</div>`).join("")}</div>` : ""}
  `;
  document.getElementById("rem-timestamp").textContent = `Last Analysis: ${imp.analyzed_at || new Date().toISOString()}`;
}

function renderRemediationSections(rem, expectedIncidentId) {
  if (state.selectedRemediationIncidentId !== expectedIncidentId || !rem) return;
  document.getElementById("rem-exec-mode-badge").textContent = `${rem.execution_mode || "ADVISORY_ONLY"} • HUMAN REQUIRED`;

  const steps = rem.proposed_steps || [];
  document.getElementById("rem-steps-container").innerHTML = `
    <div class="info-box">
      <h4>Root Cause Summary (${rem.fault_profile || "GENERAL"})</h4>
      <div>${rem.root_cause || "Not available"}</div>
      <div class="mono" style="font-size:0.72rem;color:#9CA3AF;margin-top:4px">Mode: ${rem.execution_mode} &bull; Requires Human Action: ${String(rem.requires_human_action)}</div>
    </div>
    ${steps.map((s) => `
      <div class="info-box">
        <h4>Step ${s.step_number}: ${s.title} <span class="tag ${s.priority}">${s.priority}</span></h4>
        <div>${s.description}</div>
        <div class="mono" style="font-size:0.72rem;color:#9CA3AF;margin-top:4px">Component: ${s.target_component} &bull; Evidence: ${(s.evidence_ids || []).join(", ") || "None"}</div>
      </div>
    `).join("") || `<div class="empty-state">No remediation steps generated.</div>`}
  `;

  const risks = rem.risks || [];
  document.getElementById("rem-risks-container").innerHTML = risks.map((r) => `
    <div class="info-box">
      <h4>${r.category}</h4>
      <div><strong>Risk:</strong> ${r.description}</div>
      <div><strong>Consequence:</strong> ${r.consequence}</div>
      <div style="color:#FFB51B;font-size:0.74rem;margin-top:4px"><strong>Uncertainty:</strong> ${r.uncertainty}</div>
      <div class="mono" style="font-size:0.72rem;color:#9CA3AF">Evidence: ${(r.evidence_ids || []).join(", ") || "None"}</div>
    </div>
  `).join("") || `<div class="empty-state">No risks documented.</div>`;

  const checks = rem.validation || [];
  document.getElementById("rem-validation-container").innerHTML = checks.map((c) => `
    <div class="check-item">
      <input type="checkbox" ${c.completed ? "checked" : ""} disabled title="Human verification required after manual fix" />
      <div>
        <div class="mono" style="font-size:0.76rem;font-weight:700">${c.check_id}: ${c.description}</div>
        <div style="font-size:0.74rem;color:#9CA3AF">Method: ${c.verification_method}</div>
      </div>
    </div>
  `).join("") || `<div class="empty-state">No validation checks available.</div>`;

  const rb = rem.rollback || [];
  document.getElementById("rem-rollback-container").innerHTML = `
    <div class="info-box" style="border-left:4px solid #F52F78">
      <div><strong>Manual Execution Warning:</strong> Never auto-execute rollback actions. Verify system state before and after each step.</div>
    </div>
    ${rb.map((item) => `
      <div class="info-box">
        <h4>Rollback Step ${item.step}</h4>
        <div>${item.description}</div>
        <div style="font-size:0.74rem;color:#9CA3AF;margin-top:4px"><strong>Verify:</strong> ${item.verification}</div>
      </div>
    `).join("")}
  `;
}

async function runImpactAnalysis(incidentId) {
  const feedback = document.getElementById("rem-control-feedback");
  setRemError("");
  feedback.textContent = `Analyzing impact for ${incidentId}...`;
  try {
    const res = await fetch(`/api/incidents/${encodeURIComponent(incidentId)}/analyze-impact`, { method: "POST" });
    const body = await res.json();
    if (!res.ok) throw new Error(body.detail || `HTTP ${res.status}`);
    renderImpactAndOverview(body, incidentId);
    feedback.textContent = `Impact analyzed for ${incidentId}.`;
  } catch (err) {
    setRemError(err.message);
    feedback.textContent = "Impact analysis failed.";
  }
}

async function runRemediationGeneration(incidentId) {
  const feedback = document.getElementById("rem-control-feedback");
  setRemError("");
  feedback.textContent = `Generating advisory remediation for ${incidentId}...`;
  try {
    const res = await fetch(`/api/incidents/${encodeURIComponent(incidentId)}/remediation`);
    const body = await res.json();
    if (!res.ok) throw new Error(body.detail || `HTTP ${res.status}`);
    renderImpactAndOverview(body, incidentId);
    renderRemediationSections(body.remediation, incidentId);
    feedback.textContent = `Advisory remediation ready for ${incidentId}.`;
  } catch (err) {
    setRemError(err.message);
    feedback.textContent = "Remediation generation failed.";
  }
}

document.getElementById("rem-incident-select")?.addEventListener("change", (e) => {
  state.selectedRemediationIncidentId = e.target.value || "";
  resetRemediationUI();
  updateRemButtons();
  updateApprovalControls();
  if (state.selectedRemediationIncidentId) {
    loadApprovalStatus(state.selectedRemediationIncidentId);
  }
  document.getElementById("rem-control-feedback").textContent = state.selectedRemediationIncidentId
    ? `Selected ${state.selectedRemediationIncidentId}. Click Analyze Impact or Generate Remediation.`
    : "Select an incident to analyze impact and remediation.";
});

document.getElementById("btn-analyze-impact")?.addEventListener("click", () => {
  if (state.selectedRemediationIncidentId) runImpactAnalysis(state.selectedRemediationIncidentId);
});

document.getElementById("btn-gen-remediation")?.addEventListener("click", () => {
  if (state.selectedRemediationIncidentId) runRemediationGeneration(state.selectedRemediationIncidentId);
});

document.getElementById("btn-refresh-analysis")?.addEventListener("click", async () => {
  if (!state.selectedRemediationIncidentId) return;
  await runImpactAnalysis(state.selectedRemediationIncidentId);
  await runRemediationGeneration(state.selectedRemediationIncidentId);
  await loadApprovalStatus(state.selectedRemediationIncidentId);
});

// --- PERSON 2: APPROVAL DECISION PANEL ---
function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function updateApprovalControls(busy = false) {
  const hasId = Boolean(state.selectedRemediationIncidentId);
  const disabled = !hasId || busy;
  [
    "approval-reviewer-input",
    "approval-comment-input",
    "btn-approval-approve",
    "btn-approval-reject",
    "btn-approval-sendback",
  ].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.disabled = disabled;
  });
}

function setApprovalFeedback(message, kind = "") {
  const el = document.getElementById("approval-feedback");
  if (!el) return;
  el.textContent = message;
  el.classList.remove("approval-feedback-error", "approval-feedback-ok");
  if (kind === "error") el.classList.add("approval-feedback-error");
  if (kind === "ok") el.classList.add("approval-feedback-ok");
}

function resetApprovalUI() {
  const badge = document.getElementById("approval-status-badge");
  if (badge) {
    badge.textContent = "PENDING_APPROVAL";
    badge.className = "tag PENDING_APPROVAL";
  }
  const audit = document.getElementById("approval-audit-timeline");
  if (audit) {
    audit.innerHTML = `<div class="empty-state">No approval decisions recorded yet.</div>`;
  }
  setApprovalFeedback("Select an incident to view or record an approval decision.");
  updateApprovalControls(false);
}

function renderApprovalData(data, expectedIncidentId) {
  if (state.selectedRemediationIncidentId !== expectedIncidentId) return;
  const status = data.approval_status || "PENDING_APPROVAL";
  const badge = document.getElementById("approval-status-badge");
  if (badge) {
    badge.textContent = status;
    badge.className = `tag ${status}`;
  }

  const audit = document.getElementById("approval-audit-timeline");
  const history = data.audit_history || [];
  if (!audit) return;
  if (!history.length) {
    audit.innerHTML = `<div class="empty-state">No approval decisions recorded yet for ${escapeHtml(expectedIncidentId)}.</div>`;
    return;
  }

  audit.innerHTML = history
    .map(
      (entry) => `
      <div class="info-box">
        <h4>
          <span class="tag ${escapeHtml(entry.new_status)}">${escapeHtml(entry.action)}</span>
          &nbsp;${escapeHtml(entry.previous_status)} &rarr; ${escapeHtml(entry.new_status)}
          <span class="mono" style="font-size:0.7rem;color:#9CA3AF;float:right">${escapeHtml(entry.timestamp)}</span>
        </h4>
        <div><strong>Reviewer:</strong> ${escapeHtml(entry.reviewer)}</div>
        <div><strong>Comment:</strong> ${escapeHtml(entry.comment || "(none)")}</div>
      </div>`
    )
    .join("");
}

async function loadApprovalStatus(incidentId) {
  if (!incidentId) return;
  setApprovalFeedback(`Loading approval status for ${incidentId}...`);
  try {
    const res = await fetch(`/api/incidents/${encodeURIComponent(incidentId)}/approval`);
    const body = await res.json();
    if (!res.ok) throw new Error(body.detail || `HTTP ${res.status}`);
    renderApprovalData(body, incidentId);
    setApprovalFeedback(`Approval status: ${body.approval_status} (HUMAN_DECISION_ONLY).`);
  } catch (err) {
    setApprovalFeedback(`Failed to load approval status: ${err.message}`, "error");
  }
}

async function submitApprovalAction(action) {
  const incidentId = state.selectedRemediationIncidentId;
  if (!incidentId) return;

  const reviewerEl = document.getElementById("approval-reviewer-input");
  const commentEl = document.getElementById("approval-comment-input");
  const reviewer = (reviewerEl?.value || "").trim();
  const comment = (commentEl?.value || "").trim();

  if (!reviewer) {
    setApprovalFeedback("Reviewer name is required.", "error");
    return;
  }
  if ((action === "REJECT" || action === "SEND_BACK") && !comment) {
    setApprovalFeedback(`A decision comment is required for ${action}.`, "error");
    return;
  }

  updateApprovalControls(true);
  setApprovalFeedback(`Recording ${action} decision for ${incidentId}...`);
  try {
    const res = await fetch(`/api/incidents/${encodeURIComponent(incidentId)}/approval`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, reviewer, comment }),
    });
    const body = await res.json();
    if (!res.ok) throw new Error(body.detail || `HTTP ${res.status}`);
    renderApprovalData(body, incidentId);
    if (commentEl) commentEl.value = "";
    setApprovalFeedback(
      `Decision recorded: ${body.approval_status}. No production changes were executed.`,
      "ok"
    );
  } catch (err) {
    setApprovalFeedback(`Approval failed: ${err.message}`, "error");
  } finally {
    updateApprovalControls(false);
  }
}

document.getElementById("btn-approval-approve")?.addEventListener("click", () => submitApprovalAction("APPROVE"));
document.getElementById("btn-approval-reject")?.addEventListener("click", () => submitApprovalAction("REJECT"));
document.getElementById("btn-approval-sendback")?.addEventListener("click", () => submitApprovalAction("SEND_BACK"));