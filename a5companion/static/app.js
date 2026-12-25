const $ = (id) => document.getElementById(id);

function setText(id, value) {
  $(id).textContent = value;
}

function render(state) {
  const s = state.snapshot || {};
  setText("backendPill", `backend ${state.backend || "?"}`);
  setText("modePill", state.allow_write ? "écriture autorisée" : "lecture seule");
  setText("dConnected", s.connected ? "connecté" : "non détecté");
  setText("dMode", s.mode || "—");
  setText("dModel", s.product_type || "—");
  setText("dCpid", s.cpid ? `0x${Number(s.cpid).toString(16).padStart(4, "0")}` : "—");
  setText("dIos", s.product_version ? `${s.product_version} (${s.build_version || "?"})` : "—");
  setText("dActivation", s.activation_state || "—");
  setText("dJailbreak", s.jailbroken ? "oui" : "non");
  setText("dPwned", s.pwned ? "oui" : "non");
  setText("deviceNote", s.note || "");

  const stepsEl = $("steps");
  stepsEl.innerHTML = "";
  for (const step of state.steps || []) {
    const div = document.createElement("div");
    div.className = `step ${step.status}`;
    div.innerHTML = `
      <div class="label">${escapeHtml(step.status)}</div>
      <div>
        <h3>${escapeHtml(step.title)}</h3>
        <p>${escapeHtml(step.detail)}</p>
      </div>`;
    stepsEl.appendChild(div);
  }

  const hackStep = (state.steps || []).find((x) => x.id === "hacktivation");
  const hackBtn = $("hackBtn");
  hackBtn.disabled = !(state.allow_write && hackStep && hackStep.action_enabled && !state.busy);
  hackBtn.textContent = state.allow_write
    ? "Lancer l’hacktivation locale"
    : "Hacktivation désactivée (lecture seule)";

  const logs = $("logs");
  logs.textContent = (state.logs || [])
    .map((l) => `[${l.timestamp}] ${l.level.toUpperCase().padEnd(5)} ${l.message}`)
    .join("\n");
  logs.scrollTop = logs.scrollHeight;

  $("busyIndicator").textContent = state.busy ? "opération en cours…" : "";
  if (state.last_error) {
    $("busyIndicator").textContent = `dernière erreur : ${state.last_error}`;
  }

  const mockCard = $("mockCard");
  const scenarios = state.mock_scenarios || [];
  mockCard.hidden = scenarios.length === 0;
  if (scenarios.length) {
    const sel = $("mockScenario");
    const current = sel.value;
    sel.innerHTML = scenarios.map((x) => `<option value="${escapeHtml(x)}">${escapeHtml(x)}</option>`).join("");
    if (current && scenarios.includes(current)) sel.value = current;
  }
}

function escapeHtml(text) {
  return String(text ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

async function getState() {
  const res = await fetch("/api/state", { cache: "no-store" });
  return res.json();
}

async function post(url, body = {}) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

async function scan() {
  try {
    const state = await post("/api/scan");
    render(state);
  } catch (err) {
    alert(err.message);
  }
}

async function hacktivate() {
  if (!confirm("L’hacktivation locale va modifier l’appareil et le redémarrer. Continuer ?")) return;
  try {
    await post("/api/hacktivate");
    setTimeout(refresh, 500);
  } catch (err) {
    alert(err.message);
  }
}

async function applyMock() {
  try {
    const scenario = $("mockScenario").value;
    const state = await post("/api/mock/scenario", { scenario });
    render(state);
  } catch (err) {
    alert(err.message);
  }
}

async function refresh() {
  try {
    render(await getState());
  } catch (err) {
    console.error(err);
  }
}

$("scanBtn").addEventListener("click", scan);
$("hackBtn").addEventListener("click", hacktivate);
$("mockBtn").addEventListener("click", applyMock);
setInterval(refresh, 1500);
refresh();
scan();
