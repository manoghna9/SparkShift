const API = "/api";
let currentScenarioId = 2; // Default to Flood Split + Rescue Van demo
let simState = null;
let selectedNodeId = null;
let draggingNode = null;
let addNodeMode = false;

const canvas = document.getElementById("networkCanvas");
const ctx = canvas.getContext("2d");

async function init() {
  const scenarios = await fetch(`${API}/scenarios`).then((r) => r.json());
  const select = document.getElementById("scenarioSelect");
  select.innerHTML = scenarios
    .map((s) => `<option value="${s.id}">${s.name}</option>`)
    .join("");
  select.value = currentScenarioId;

  select.addEventListener("change", (e) => {
    currentScenarioId = Number(e.target.value);
    selectedNodeId = null;
    loadState();
  });

  document.getElementById("resetBtn").addEventListener("click", async () => {
    simState = await fetch(`${API}/scenarios/${currentScenarioId}/reset`, {
      method: "POST",
    }).then((r) => r.json());
    selectedNodeId = null;
    renderAll();
  });

  document.getElementById("sendPacketBtn").addEventListener("click", sendPacket);
  document.getElementById("stepBtn").addEventListener("click", async () => {
    simState = await fetch(`${API}/simulate/step/${currentScenarioId}`, {
      method: "POST",
    }).then((r) => r.json());
    renderAll();
  });

  document.getElementById("toggleNodeBtn").addEventListener("click", toggleSelectedNode);

  const addBtn = document.getElementById("addNodeModeBtn");
  addBtn.addEventListener("click", () => {
    addNodeMode = !addNodeMode;
    addBtn.textContent = addNodeMode ? "Click Anywhere on Map..." : "Click Map to Place";
    addBtn.classList.toggle("primary", addNodeMode);
  });

  setupCanvasEvents();
  await loadState();
}

async function loadState() {
  simState = await fetch(`${API}/scenarios/${currentScenarioId}`).then((r) => r.json());
  renderAll();
}

async function sendPacket() {
  const sourceId = Number(document.getElementById("sourceNodeSelect").value);
  const targetVal = document.getElementById("targetNodeSelect").value;
  const priority = document.getElementById("prioritySelect").value;
  const payload = document.getElementById("payloadInput").value.trim();

  if (!payload) {
    showToast("Message payload cannot be empty.");
    return;
  }

  const broadcast = targetVal === "BROADCAST";
  const target_id =
    targetVal === "ANY_TOWER" || broadcast ? null : Number(targetVal);

  const res = await fetch(`${API}/packets/send`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      scenario_id: currentScenarioId,
      source_id: sourceId,
      target_id,
      broadcast,
      priority,
      payload,
    }),
  });

  const data = await res.json();
  if (!res.ok) {
    showToast(data.detail || "Transmission rejected.");
    return;
  }
  simState = data;
  renderAll();
}

async function toggleSelectedNode() {
  if (!selectedNodeId || !simState) return;
  const node = simState.nodes.find((n) => n.id === selectedNodeId);
  if (!node) return;

  const newStatus = node.status === "active" ? "offline" : "active";
  const newBattery = newStatus === "active" && node.battery === 0 ? 100 : node.battery;

  simState = await fetch(`${API}/nodes/${node.id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status: newStatus, battery: newBattery }),
  }).then((r) => r.json());
  renderAll();
}

function setupCanvasEvents() {
  canvas.addEventListener("mousedown", async (e) => {
    if (!simState) return;
    const { x, y } = getMousePos(e);

    if (addNodeMode) {
      const type = document.getElementById("newNodeType").value;
      const count = simState.nodes.length + 1;
      const label =
        type === "tower" ? `Tower ${count}` : type === "mule" ? `Van ${count}` : `Phone ${count}`;
      simState = await fetch(`${API}/nodes`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          scenario_id: currentScenarioId,
          label,
          type,
          x: Math.round(x),
          y: Math.round(y),
        }),
      }).then((r) => r.json());
      addNodeMode = false;
      const addBtn = document.getElementById("addNodeModeBtn");
      addBtn.textContent = "Click Map to Place";
      addBtn.classList.remove("primary");
      renderAll();
      return;
    }

    const hit = simState.nodes.find((n) => Math.hypot(n.x - x, n.y - y) <= 22);
    if (hit) {
      selectedNodeId = hit.id;
      draggingNode = hit;
      renderAll();
    }
  });

  canvas.addEventListener("mousemove", (e) => {
    if (!draggingNode) return;
    const { x, y } = getMousePos(e);
    draggingNode.x = Math.max(20, Math.min(canvas.width - 20, x));
    draggingNode.y = Math.max(20, Math.min(canvas.height - 20, y));
    drawCanvas();
  });

  canvas.addEventListener("mouseup", async () => {
    if (!draggingNode) return;
    const moved = draggingNode;
    draggingNode = null;
    simState = await fetch(`${API}/nodes/${moved.id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ x: Math.round(moved.x), y: Math.round(moved.y) }),
    }).then((r) => r.json());
    renderAll();
  });
}

function getMousePos(evt) {
  const rect = canvas.getBoundingClientRect();
  return {
    x: ((evt.clientX - rect.left) / rect.width) * canvas.width,
    y: ((evt.clientY - rect.top) / rect.height) * canvas.height,
  };
}

function renderAll() {
  if (!simState) return;
  updateNodeDropdowns();
  updateInspector();
  updateMetrics();
  updateLogs();
  drawCanvas();
}

function updateNodeDropdowns() {
  const srcSel = document.getElementById("sourceNodeSelect");
  const tgtSel = document.getElementById("targetNodeSelect");
  const prevSrc = srcSel.value;
  const prevTgt = tgtSel.value;

  // Allow Towers, Phones, and Vans as message origins
  srcSel.innerHTML = simState.nodes
    .map(
      (n) =>
        `<option value="${n.id}">[${n.type.toUpperCase()}] ${n.label} (${n.status.toUpperCase()} | ${n.battery}%)</option>`
    )
    .join("");
  if (prevSrc && [...srcSel.options].some((o) => o.value === prevSrc)) {
    srcSel.value = prevSrc;
  }

  // Destination modes: Uplink to Tower, Broadcast to All Phones, or Specific Phone
  const phoneOptions = simState.nodes
    .filter((n) => n.type === "phone")
    .map((n) => `<option value="${n.id}">Target Phone: ${n.label}</option>`)
    .join("");

  tgtSel.innerHTML = `
    <option value="ANY_TOWER">Uplink: Any Active Tower</option>
    <option value="BROADCAST">Downlink Broadcast: All Phones</option>
    ${phoneOptions}
  `;

  if (prevTgt && [...tgtSel.options].some((o) => o.value === prevTgt)) {
    tgtSel.value = prevTgt;
  }

  // Auto-switch default target when user selects a Tower as Origin
  srcSel.onchange = () => {
    const selectedNode = simState.nodes.find((n) => n.id === Number(srcSel.value));
    if (selectedNode && selectedNode.type === "tower" && tgtSel.value === "ANY_TOWER") {
      tgtSel.value = "BROADCAST";
      document.getElementById("payloadInput").value =
        "ALERT: Relief boat arriving at North Pier in 15 mins";
    }
  };
}

function updateInspector() {
  const box = document.getElementById("nodeInspector");
  const btn = document.getElementById("toggleNodeBtn");
  const node = simState.nodes.find((n) => n.id === selectedNodeId);

  if (!node) {
    box.innerHTML =
      "Click any node to inspect. Drag the <b>Rescue Van</b> across disconnected zones to test AirTag DTN relaying.";
    btn.disabled = true;
    return;
  }

  box.innerHTML = `
    <strong>${node.label}</strong> (${node.type.toUpperCase()})<br/>
    Status: <b>${node.status.toUpperCase()}</b> | Battery: <b>${node.battery}%</b><br/>
    Range: ${node.range_radius}px | Queue: <b>${node.queue_count}/${node.buffer_capacity}</b>
  `;
  btn.disabled = false;
  btn.textContent = node.status === "active" ? "Simulate Node Failure (Kill)" : "Restore Node Online";
}

function updateMetrics() {
  const m = simState.metrics;
  document.getElementById("mDeliveryRate").textContent = `${m.delivery_rate_pct}%`;
  document.getElementById("mAvgLatency").textContent = `${m.avg_latency_ms} ms`;
  document.getElementById("mQueued").textContent = m.queued_count;
  document.getElementById("mDisconnected").textContent = m.disconnected_nodes;
}

function updateLogs() {
  const container = document.getElementById("logsContainer");
  if (!simState.logs.length) {
    container.innerHTML = `<div class="log-item"><div class="log-meta">SYSTEM READY</div>${simState.scenario_description}</div>`;
    return;
  }
  container.innerHTML = simState.logs
    .map(
      (l) => `
      <div class="log-item ${l.decision_type}">
        <div class="log-meta">[${l.timestamp || "LIVE"}] ${l.decision_type} • Packet #${l.packet_id}</div>
        <div>${l.explanation}</div>
      </div>`
    )
    .join("");
}

function drawCanvas() {
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  const nodeMap = Object.fromEntries(simState.nodes.map((n) => [n.id, n]));

  // 1. Draw wireless range rings
  for (const n of simState.nodes) {
    ctx.beginPath();
    ctx.arc(n.x, n.y, n.range_radius, 0, Math.PI * 2);
    ctx.strokeStyle =
      n.status === "active" ? "rgba(148, 163, 184, 0.14)" : "rgba(239, 68, 68, 0.08)";
    ctx.setLineDash([5, 5]);
    ctx.stroke();
    ctx.setLineDash([]);
  }

  // 2. Draw active mesh links + latency labels
  for (const link of simState.links) {
    const a = nodeMap[link.source];
    const b = nodeMap[link.target];
    if (!a || !b) continue;

    ctx.beginPath();
    ctx.moveTo(a.x, a.y);
    ctx.lineTo(b.x, b.y);
    ctx.strokeStyle = "#38bdf8";
    ctx.lineWidth = 2;
    ctx.stroke();

    const midX = (a.x + b.x) / 2;
    const midY = (a.y + b.y) / 2;
    ctx.fillStyle = "#94a3b8";
    ctx.font = "11px sans-serif";
    ctx.fillText(`${link.latency_ms}ms`, midX + 4, midY - 4);
  }

  // 3. Draw nodes
  for (const n of simState.nodes) {
    const isOffline = n.status !== "active" || n.battery <= 0;
    let color = "#3b82f6";
    if (isOffline) color = "#ef4444";
    else if (n.type === "tower") color = "#10b981";
    else if (n.type === "mule") color = "#a855f7";

    // Yellow outer halo if holding queued DTN packets
    if (n.queue_count > 0) {
      ctx.beginPath();
      ctx.arc(n.x, n.y, 24, 0, Math.PI * 2);
      ctx.fillStyle = "rgba(245, 158, 11, 0.28)";
      ctx.fill();
      ctx.strokeStyle = "#f59e0b";
      ctx.lineWidth = 2;
      ctx.stroke();
    }

    // Selection ring
    if (n.id === selectedNodeId) {
      ctx.beginPath();
      ctx.arc(n.x, n.y, 21, 0, Math.PI * 2);
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 2;
      ctx.stroke();
    }

    // Node shape
    ctx.fillStyle = color;
    ctx.beginPath();
    if (n.type === "tower") {
      ctx.moveTo(n.x, n.y - 17);
      ctx.lineTo(n.x + 15, n.y + 13);
      ctx.lineTo(n.x - 15, n.y + 13);
      ctx.closePath();
    } else if (n.type === "mule") {
      ctx.roundRect(n.x - 15, n.y - 12, 30, 24, 5);
    } else {
      ctx.arc(n.x, n.y, 14, 0, Math.PI * 2);
    }
    ctx.fill();

    // Label & battery
    ctx.fillStyle = "#f8fafc";
    ctx.font = "bold 12px sans-serif";
    ctx.textAlign = "center";
    ctx.fillText(n.label, n.x, n.y + 28);

    ctx.fillStyle = "#94a3b8";
    ctx.font = "10px sans-serif";
    ctx.fillText(`${n.battery}%`, n.x, n.y + 40);

    // Queued packet badge
    if (n.queue_count > 0) {
      ctx.fillStyle = "#f59e0b";
      ctx.beginPath();
      ctx.arc(n.x + 14, n.y - 14, 9, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = "#000";
      ctx.font = "bold 10px sans-serif";
      ctx.fillText(n.queue_count, n.x + 14, n.y - 10);
    }
  }
}

function showToast(msg) {
  const el = document.getElementById("toastBanner");
  el.textContent = msg;
  el.classList.remove("hidden");
  setTimeout(() => el.classList.add("hidden"), 3200);
}

init();
