"use strict";

const state = {
  hubs: [],
  routes: [],
  shipments: [],
  metrics: [],
  logs: [],
  incidents: [],
  eventSource: null,
};

const els = {
  sseBadge: document.getElementById("sse-badge"),
  sseText: document.getElementById("sse-status-text"),
  activeRunId: document.getElementById("active-run-id"),
  lastEventTs: document.getElementById("last-event-ts"),
  scenarioSelect: document.getElementById("scenario-select"),
  shipmentCount: document.getElementById("shipment-count-input"),
  speedSelect: document.getElementById("speed-select"),
  btnStart: document.getElementById("btn-start"),
  btnPause: document.getElementById("btn-pause"),
  btnResume: document.getElementById("btn-resume"),
  btnStop: document.getElementById("btn-stop"),
  feedback: document.getElementById("control-feedback"),
};

// Tab navigation
document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
    if (btn.dataset.tab === "observability") renderCharts();
  });
});

function setConnectionState(status) {
  els.sseBadge.className = `sse-badge ${status.toLowerCase()}`;
  els.sseText.textContent = status;
}

function updateSimButtons(simStatus) {
  const running = simStatus.status === "RUNNING";
  const paused = simStatus.status === "PAUSED";
  els.btnStart.disabled = running || paused;
  els.btnPause.disabled = !running;
  els.btnResume.disabled = !paused;
  els.btnStop.disabled = !(running || paused);
  els.activeRunId.textContent = simStatus.run_id || "—";
  document.getElementById("kpi-sim-status").textContent = simStatus.status || "IDLE";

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

function renderOverview(ov) {
  document.getElementById("kpi-total").textContent = ov.total_shipments ?? 0;
  document.getElementById("kpi-transit").textContent = ov.in_transit ?? 0;
  document.getElementById("kpi-delivered").textContent = ov.delivered ?? 0;
  document.getElementById("kpi-delayed").textContent = ov.delayed ?? 0;
  document.getElementById("kpi-risk").textContent = ov.at_risk ?? 0;
  document.getElementById("kpi-incidents").textContent = ov.active_incidents ?? 0;
  document.getElementById("kpi-sim-status").textContent = ov.simulation_status || "IDLE";
  document.getElementById("kpi-throughput").textContent = `${Number(ov.throughput || 0).toFixed(1)} /s`;
  document.getElementById("kpi-error-rate").textContent = `${(Number(ov.error_rate || 0) * 100).toFixed(1)}%`;
  if (ov.hubs) state.hubs = ov.hubs;
  if (ov.routes) state.routes = ov.routes;
  renderMap();
}

function renderMap() {
  const svg = document.getElementById("logistics-map");
  if (!svg || !state.hubs.length) return;
  const coords = {
    "HUB-BOM": [160, 140],
    "HUB-DEL": [420, 60],
    "HUB-HYD": [430, 175],
    "HUB-BLR-SORT": [430, 265],
    "HUB-BLR-DLV": [585, 265],
    "HUB-MAA": [730, 265],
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
      if (a && b) {
        html += `<line x1="${a[0]}" y1="${a[1]}" x2="${b[0]}" y2="${b[1]}" stroke="#3A3A48" stroke-width="3" stroke-dasharray="6,4" />`;
      }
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
  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="5" class="empty-state">No matching shipments.</td></tr>`;
    return;
  }
  tbody.innerHTML = rows.map((s) => `
    <tr class="clickable" onclick="loadShipmentTimeline('${s.shipment_id}')">
      <td class="mono">${s.shipment_id}</td>
      <td class="mono">${s.origin_hub} &rarr; ${s.destination_hub}</td>
      <td class="mono">${s.current_hub}</td>
      <td><span class="tag ${s.shipment_status}">${s.shipment_status}</span></td>
      <td class="mono">${s.delay_minutes ? `+${s.delay_minutes}m` : "0m"}</td>
    </tr>
  `).join("");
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
  if (!state.incidents.length) {
    tbody.innerHTML = `<tr><td colspan="7" class="empty-state">No incidents recorded yet.</td></tr>`;
    return;
  }
  tbody.innerHTML = state.incidents.map((inc) => `
    <tr>
      <td class="mono">${inc.incident_id}</td>
      <td><span class="tag ${inc.severity}">${inc.severity}</span></td>
      <td><span class="tag ${inc.status}">${inc.status}</span></td>
      <td>${inc.anomaly_type}</td>
      <td class="mono">${inc.affected_hub || "—"}</td>
      <td class="mono">${inc.timestamp}</td>
      <td><button class="btn-sm" onclick="investigateIncident('${inc.incident_id}')">Investigate</button></td>
    </tr>
  `).join("");
}

window.investigateIncident = async function (incidentId) {
  document.getElementById("inv-mode-badge").textContent = "INVESTIGATING...";
  const res = await fetch(`/api/incidents/${incidentId}/investigate`, { method: "POST" }).then((r) => r.json());
  const d = res.diagnosis;
  const rep = res.report;
  const imp = res.impact;

  document.getElementById("inv-mode-badge").textContent = `${d.investigation_mode} (${d.root_cause.confidence}%)`;
  document.getElementById("investigation-panel").innerHTML = `
    <div class="info-box">
      <h4>Root Cause Claim (${d.classification.failure_domain})</h4>
      <div>${d.root_cause.claim}</div>
      <div class="mono" style="color:#9CA3AF;font-size:0.72rem;margin-top:4px">
        Evidence: ${(d.root_cause.evidence_ids || []).join(", ") || "None"} &bull; Validated: ${d.validation?.is_valid}
      </div>
    </div>
    <div class="info-box">
      <h4>Confirmed Observations</h4>
      ${(rep.confirmed_observations || []).map((o) => `<div><strong>[${o.evidence_id}]</strong> ${o.observation}</div>`).join("")}
    </div>
    <div class="info-box">
      <h4>Candidate Hypotheses</h4>
      ${(d.hypotheses || []).map((h) => `<div><strong>${h.hypothesis_id}</strong> [${h.status}]: ${h.description}</div>`).join("")}
    </div>
    <div class="info-box">
      <h4>Recommended Actions (Human Approval Required)</h4>
      ${(rep.recommended_actions || []).map((a) => `<div>&bull; ${a}</div>`).join("")}
    </div>
  `;

  document.getElementById("impact-panel").innerHTML = `
    <div class="info-box">
      <h4>Current Simulated Impact</h4>
      <div>Affected Shipments: <strong>${imp.affected_shipments}</strong> / ${imp.total_shipments_in_run}</div>
      <div>Potential SLA Breaches: <strong>${imp.potential_sla_breaches}</strong> &bull; Avg Delay: <strong>${imp.average_delay_minutes} min</strong></div>
      <div>Affected Hubs: <span class="mono">${(imp.affected_hubs || []).join(", ") || "None"}</span></div>
    </div>
    ${(imp.what_if_scenarios || []).map((w) => `
      <div class="info-box">
        <h4>What-If: ${w.scenario_name}</h4>
        <div style="color:#9CA3AF;font-size:0.72rem;margin-bottom:4px">${w.projection_label}</div>
        <div>Projected Affected: <strong>${w.projected_affected_shipments}</strong> (down from ${w.current_affected_shipments})</div>
        <div>Projected Avg Delay: <strong>${w.projected_avg_delay_minutes} min</strong> (${w.estimated_delay_reduction_pct}% reduction)</div>
      </div>
    `).join("")}
  `;
  refreshAll();
};

function renderLogs() {
  const filter = document.getElementById("log-level-filter").value;
  const rows = state.logs.filter((l) => filter === "ALL" || (l.log_level || l.level) === filter).slice(-100);
  const term = document.getElementById("log-terminal");
  term.innerHTML = rows.map((l) => {
    const lvl = l.log_level || l.level || "INFO";
    return `<div class="log-line"><span class="log-ts">${l.timestamp}</span><span class="log-lvl ${lvl}">[${lvl}]</span><span>${l.description || l.message || ""}</span></div>`;
  }).join("") || `<div class="empty-state">No logs yet.</div>`;
  term.scrollTop = term.scrollHeight;
}

function drawChart(id, vals) {
  const canvas = document.getElementById(id);
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const w = canvas.clientWidth || 260;
  const h = canvas.height;
  canvas.width = w;
  ctx.clearRect(0, 0, w, h);
  const pts = vals.slice(-24);
  if (!pts.length) return;
  const maxV = Math.max(1, ...pts) * 1.15;
  ctx.strokeStyle = "#F52F78";
  ctx.lineWidth = 2;
  ctx.beginPath();
  pts.forEach((v, i) => {
    const x = pts.length === 1 ? w / 2 : (i / (pts.length - 1)) * (w - 16) + 8;
    const y = h - 14 - ((v / maxV) * (h - 24));
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();
}

function renderCharts() {
  drawChart("chart-throughput", state.metrics.map((m) => Number(m.throughput || 0)));
  drawChart("chart-latency", state.metrics.map((m) => Number(m.processing_latency_ms || 0)));
  drawChart("chart-db-latency", state.metrics.map((m) => Number(m.database_latency_ms || 0)));
  drawChart("chart-error-rate", state.metrics.map((m) => Number(m.error_rate || 0)));
}

async function refreshAll() {
  const [ov, sim, shps, met, logs, inc] = await Promise.all([
    fetch("/api/dashboard/overview").then((r) => r.json()),
    fetch("/api/simulation/status").then((r) => r.json()),
    fetch("/api/shipments?limit=100").then((r) => r.json()),
    fetch("/api/metrics?limit=60").then((r) => r.json()),
    fetch("/api/logs?limit=120").then((r) => r.json()),
    fetch("/api/incidents?limit=30").then((r) => r.json()),
  ]);
  state.shipments = shps.shipments || [];
  state.metrics = met.metrics || [];
  state.logs = logs.logs || [];
  state.incidents = inc.incidents || [];
  renderOverview(ov);
  updateSimButtons(sim);
  renderShipments();
  renderIncidents();
  renderLogs();
  renderCharts();
}

function connectSSE() {
  const es = new EventSource("/api/stream");
  state.eventSource = es;

  es.addEventListener("connected", (e) => {
    setConnectionState("CONNECTED");
    const parsed = JSON.parse(e.data);
    els.lastEventTs.textContent = parsed.timestamp;
    if (parsed.data?.status) updateSimButtons(parsed.data.status);
  });

  ["simulation_started", "simulation_paused", "simulation_resumed", "simulation_completed"].forEach((evName) => {
    es.addEventListener(evName, (e) => {
      const parsed = JSON.parse(e.data);
      els.lastEventTs.textContent = parsed.timestamp;
      updateSimButtons(parsed.data);
      refreshAll();
    });
  });

  es.addEventListener("shipment_event", (e) => {
    const parsed = JSON.parse(e.data);
    els.lastEventTs.textContent = parsed.timestamp;
    refreshAll();
  });

  es.addEventListener("metric_updated", (e) => {
    const parsed = JSON.parse(e.data);
    els.lastEventTs.textContent = parsed.timestamp;
    state.metrics.push(parsed.data);
    renderCharts();
  });

  es.addEventListener("incident_created", () => refreshAll());
  es.onerror = () => setConnectionState("RECONNECTING");
}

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

refreshAll().then(connectSSE);
