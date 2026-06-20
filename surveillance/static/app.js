const REFRESH_MS = 5000;
const RING_C = 327;

function statCard(label, value) {
  return `<div class="stat"><div class="label">${label}</div><div class="value">${value ?? "—"}</div></div>`;
}

function setBadge(el, running) {
  el.textContent = running ? "Running" : "Stopped";
  el.className = "badge " + (running ? "running" : "stopped");
}

function setRing(pct) {
  const ring = document.getElementById("ring-combined");
  if (ring) ring.style.strokeDashoffset = RING_C - (RING_C * pct) / 100;
}

function drawSparkline(canvasId, series, color) {
  const canvas = document.getElementById(canvasId);
  if (!canvas || !series?.length) return;
  const ctx = canvas.getContext("2d");
  const W = canvas.width, H = canvas.height;
  ctx.clearRect(0, 0, W, H);
  const max = Math.max(...series, 1);
  const min = Math.min(...series, 0);
  const range = max - min || 1;
  ctx.strokeStyle = color;
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  series.forEach((v, i) => {
    const x = (i / Math.max(series.length - 1, 1)) * (W - 4) + 2;
    const y = H - 4 - ((v - min) / range) * (H - 8);
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  });
  ctx.stroke();
}

function progressBar(label, pct, err, accent) {
  const p = Math.round((pct || 0) * 100);
  return `<div class="task-progress">
    <div class="tp-head">
      <span class="name">${label}</span>
      <span class="pct">${p}%</span>
    </div>
    <div class="tp-track"><div class="tp-fill ${accent}" style="width:${p}%"></div></div>
    ${err ? `<div class="tp-err">${escapeHtml(err.slice(0, 80))}</div>` : ""}
  </div>`;
}

function renderThumbs(containerId, thumbs) {
  const el = document.getElementById(containerId);
  if (!el) return;
  if (!thumbs?.length) {
    el.innerHTML = `<div class="thumb-empty">No images collected yet</div>`;
    return;
  }
  el.innerHTML = thumbs.map(t => `
    <a class="thumb" href="${t.url}" target="_blank" title="${escapeHtml(t.category || "")}">
      <img src="${t.url}" alt="" loading="lazy" onerror="this.parentElement.classList.add('broken')"/>
      <span class="thumb-label">${escapeHtml(t.category || t.part || t.repo || "")}</span>
    </a>`).join("");
}

function renderBarChart(containerId, breakdown, accent) {
  const el = document.getElementById(containerId);
  if (!el) return;
  const entries = Object.entries(breakdown || {}).sort((a, b) => b[1] - a[1]).slice(0, 8);
  if (!entries.length) {
    el.innerHTML = `<div class="bar-empty">—</div>`;
    return;
  }
  const max = Math.max(...entries.map(e => e[1]), 1);
  el.innerHTML = entries.map(([k, v]) => `
    <div class="bar-row">
      <span class="bar-label">${k.replace(/_/g, " ")}</span>
      <div class="bar-track"><div class="bar-fill ${accent}" style="width:${(v / max) * 100}%"></div></div>
      <span class="bar-val">${v}</span>
    </div>`).join("");
}

function renderBigPicture(bp, sparklines) {
  if (!bp) return;
  document.getElementById("combined-pct").textContent = bp.combined_pct ?? 0;
  document.getElementById("bp-digital-pct").textContent = (bp.digital_pct ?? 0) + "%";
  document.getElementById("bp-analog-pct").textContent = (bp.analog_pct ?? 0) + "%";
  document.getElementById("bp-digital-done").textContent = (bp.digital_done ?? 0) + " units";
  document.getElementById("bp-analog-done").textContent = (bp.analog_done ?? 0) + " units";
  document.getElementById("bp-total").textContent = bp.total_done ?? 0;
  setRing(bp.combined_pct ?? 0);
  if (sparklines) {
    drawSparkline("spark-digital", sparklines.digital?.pct || [], "#7c9cff");
    drawSparkline("spark-analog", sparklines.analog?.pct || [], "#4ae8a0");
  }
  const cap = document.getElementById("stage-caption");
  if (cap) {
    const s = bp.infinity_scale ?? 1;
    cap.textContent = s < 0.4
      ? "Infinity zoom — blocks shrinking as the empire grows"
      : "Stick figures building your knowledge graph…";
  }
}

const KIND_EMOJI = {
  ingest: "pkg", task: "gear", vision: "eye", research: "paper",
  export: "save", cycle: "loop", error: "!", sync: "sync", info: "·",
};

function renderTimeline(events) {
  const track = document.getElementById("timeline-track");
  if (!track) return;
  if (!events?.length) {
    track.innerHTML = `<div class="t-event"><span class="msg">Waiting for crawler events…</span></div>`;
    return;
  }
  track.innerHTML = events.slice(0, 40).map((e, i) => {
    const ts = e.timestamp ? new Date(e.timestamp).toLocaleString() : "—";
    return `<div class="t-event ${e.source}" style="animation-delay:${i * 0.03}s">
      <div class="ts">${ts}</div>
      <span class="kind">${e.kind} · ${e.source}</span>
      <div class="msg">${escapeHtml(e.message)}</div>
    </div>`;
  }).join("");
}

function escapeHtml(s) {
  const d = document.createElement("div");
  d.textContent = s || "";
  return d.innerHTML;
}

function renderDigital(d, sparklines) {
  setBadge(document.getElementById("digital-status"), d.running);
  const om = document.getElementById("digital-overlay-msg");
  if (om) om.textContent = d.overlay_message || "";

  document.getElementById("digital-stats").innerHTML = [
    statCard("Cycles", d.cycles),
    statCard("Repos", d.repo_count),
    statCard("Images", d.images),
    statCard("Papers", d.papers_count),
    statCard("Vision", d.vision_processed),
    statCard("Unknown", d.unknown_queue),
  ].join("");

  const charts = document.getElementById("digital-charts");
  if (charts && sparklines?.digital) {
    charts.innerHTML = `
      <div class="mini-chart"><span>Images trend</span>
        <canvas id="d-chart-img" width="120" height="32"></canvas></div>
      <div class="mini-chart"><span>Papers trend</span>
        <canvas id="d-chart-papers" width="120" height="32"></canvas></div>`;
    drawSparkline("d-chart-img", sparklines.digital.images || [], "#7c9cff");
    drawSparkline("d-chart-papers", sparklines.digital.papers || [], "#a8b8ff");
  }

  renderThumbs("digital-thumbs", d.thumbnails);
  renderBarChart("digital-categories", d.category_breakdown, "digital");

  const flags = d.flags || {};
  const flagRows = Object.entries(flags).map(([k, v]) =>
    progressBar(k.replace(/_/g, " "), v ? 1 : 0, null, "digital")
  ).join("");
  const taskRows = (d.tasks || []).map(t =>
    progressBar(t.name, t.progress, t.last_error, "digital")
  ).join("");
  document.getElementById("digital-tasks").innerHTML = flagRows + taskRows || progressBar("idle", 0, null, "digital");
  document.getElementById("digital-log").textContent = (d.log_tail || []).join("\n");
}

function renderAnalog(a, sparklines) {
  setBadge(document.getElementById("analog-status"), a.running);
  const om = document.getElementById("analog-overlay-msg");
  if (om) om.textContent = a.overlay_message || "";

  document.getElementById("analog-stats").innerHTML = [
    statCard("Cycle", a.cycle),
    statCard("Products", a.products),
    statCard("KG", a.kg_records),
    statCard("Vision", a.vision_training_records),
    statCard("Images", a.image_count),
    statCard("Unknown", a.unknown_queue),
  ].join("");

  const charts = document.getElementById("analog-charts");
  if (charts && sparklines?.analog) {
    charts.innerHTML = `
      <div class="mini-chart"><span>Products</span>
        <canvas id="a-chart-prod" width="120" height="32"></canvas></div>
      <div class="mini-chart"><span>KG records</span>
        <canvas id="a-chart-kg" width="120" height="32"></canvas></div>`;
    drawSparkline("a-chart-prod", sparklines.analog.products || [], "#4ae8a0");
    drawSparkline("a-chart-kg", sparklines.analog.kg || [], "#2dba7a");
  }

  renderThumbs("analog-thumbs", a.thumbnails);

  document.getElementById("analog-tasks").innerHTML = (a.tasks || []).map(t =>
    progressBar(t.name, t.progress, null, "analog")
  ).join("") || progressBar("DAG idle", 0, null, "analog");

  document.getElementById("analog-log").textContent = (a.log_tail || []).join("\n");
}

async function fetchStatus() {
  try {
    const res = await fetch("/api/status?log_lines=30");
    const data = await res.json();
    document.getElementById("server-time").textContent =
      "Updated " + new Date(data.server_time).toLocaleTimeString();
    renderBigPicture(data.big_picture, data.sparklines);
    renderTimeline(data.timeline);
    renderDigital(data.digital, data.sparklines);
    renderAnalog(data.analog, data.sparklines);
    if (window.CrawlerAnimations) CrawlerAnimations.update(data);
  } catch (e) {
    document.getElementById("server-time").textContent = "Connection error";
  }
}

async function upload(endpoint, textareaId) {
  const raw = document.getElementById(textareaId).value.trim();
  if (!raw) return alert("Paste JSON first");
  try {
    const body = JSON.parse(raw);
    const res = await fetch(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (data.ok) fetchStatus();
    else alert(data.error || "Upload failed");
  } catch (e) {
    alert("Invalid JSON: " + e.message);
  }
}

document.getElementById("btn-refresh").addEventListener("click", fetchStatus);
document.getElementById("btn-upload-digital").addEventListener("click", () =>
  upload("/api/upload/digital", "digital-upload"));
document.getElementById("btn-upload-analog").addEventListener("click", () =>
  upload("/api/upload/analog", "analog-upload"));

let timer = null;
function setupAutoRefresh() {
  clearInterval(timer);
  if (document.getElementById("auto-refresh").checked) {
    timer = setInterval(fetchStatus, REFRESH_MS);
  }
}
document.getElementById("auto-refresh").addEventListener("change", setupAutoRefresh);

(function injectSvgGrad() {
  const svg = document.querySelector(".mega-ring svg");
  if (!svg) return;
  const defs = document.createElementNS("http://www.w3.org/2000/svg", "defs");
  const grad = document.createElementNS("http://www.w3.org/2000/svg", "linearGradient");
  grad.id = "gradCombined";
  grad.innerHTML = `<stop offset="0%" stop-color="#7c9cff"/><stop offset="100%" stop-color="#4ae8a0"/>`;
  defs.appendChild(grad);
  svg.prepend(defs);
})();

fetchStatus();
setupAutoRefresh();
