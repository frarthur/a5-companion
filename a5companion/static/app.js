"use strict";

const $ = (id) => document.getElementById(id);

const STATUS_LABELS = {
  done: { label: "Terminé", icon: "✓" },
  available: { label: "Disponible", icon: "▶" },
  manual: { label: "Manuel", icon: "✋" },
  blocked: { label: "Bloqué", icon: "⛔" },
  unsupported: { label: "Non pris en charge", icon: "✕" },
  optional: { label: "Optionnel", icon: "○" },
};

const MODE_LABELS = {
  normal: "Normal (iOS démarré)",
  recovery: "Récupération",
  dfu: "DFU",
  unknown: "Inconnu",
};

const ACTIVATION_LABELS = {
  activated: "Activé (local)",
  unactivated: "Non activé (écran Hello / verrou)",
  unknown: "Inconnu",
};

const LOG_LEVELS = ["info", "warn", "error", "action"];

let lastState = null;
let pendingAction = "";
let hackRequested = false;
let hackRequestedAt = 0;
let actionError = "";
let connectionError = "";
let dismissedError = "";
let lastScenarioKey = "";
let logsFirstRender = true;

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function setText(id, value) {
  $(id).textContent = value;
}

function currentError(state) {
  return actionError || connectionError || (state && state.last_error) || "";
}

function updateErrorBanner(state) {
  const message = currentError(state);
  const banner = $("errorBanner");
  if (message && message !== dismissedError) {
    $("errorText").textContent = message;
    banner.hidden = false;
  } else {
    $("errorText").textContent = "";
    banner.hidden = true;
  }
}

function reportError(message) {
  actionError = message;
  dismissedError = "";
  updateErrorBanner(lastState);
}

function clearErrors() {
  actionError = "";
  connectionError = "";
  dismissedError = "";
}

function activationLabel(value) {
  if (!value) return "—";
  return ACTIVATION_LABELS[String(value).toLowerCase()] || String(value);
}

function modeLabel(value) {
  if (!value) return "—";
  return MODE_LABELS[String(value).toLowerCase()] || String(value);
}

function renderMode(state) {
  const allowWrite = Boolean(state.allow_write);
  const modePill = $("modePill");
  modePill.textContent = allowWrite ? "écriture autorisée" : "lecture seule";
  modePill.className = `pill ${allowWrite ? "pill-write" : "pill-readonly"}`;

  const banner = $("modeBanner");
  banner.className = `mode-banner ${allowWrite ? "write" : "readonly"}`;
  if (allowWrite) {
    $("modeIcon").textContent = "✍️";
    $("modeBannerTitle").textContent = "Mode écriture autorisée";
    $("modeBannerText").textContent =
      "L’hacktivation locale peut modifier l’appareil (payload itunesstored/MobileGestalt) et le redémarrer. " +
      "Utilisez-la uniquement sur un appareil de recherche autorisé. Le verrou iCloud côté serveur Apple n’est pas retiré.";
  } else {
    $("modeIcon").textContent = "🔒";
    $("modeBannerTitle").textContent = "Mode lecture seule";
    $("modeBannerText").textContent =
      "Aucune écriture sur l’appareil : scan et consultation uniquement. " +
      "Relancez avec --allow-write (ou A5_ALLOW_WRITE=1) pour débloquer l’hacktivation locale.";
  }
}

function renderDevice(state) {
  const s = state.snapshot || {};
  setText("backendPill", `backend ${state.backend || "?"}`);
  setText("dConnected", s.connected ? "connecté" : "non détecté");
  setText("dMode", modeLabel(s.mode));
  setText("dModel", s.product_type || "—");
  setText("dCpid", s.cpid ? `0x${Number(s.cpid).toString(16).padStart(4, "0")}` : "—");
  setText("dIos", s.product_version ? `${s.product_version} (${s.build_version || "?"})` : "—");
  setText("dActivation", activationLabel(s.activation_state));
  setText("dJailbreak", s.jailbroken ? "oui" : "non");
  setText("dPwned", s.pwned ? "oui" : "non");
  setText("deviceNote", s.note || "");

  $("dConnected").className = s.connected ? "value-ok" : "value-muted";
  const activated = String(s.activation_state || "").toLowerCase() === "activated";
  $("dActivation").className = activated ? "value-ready" : "value-muted";
}

function renderSteps(state, allowWrite) {
  const steps = state.steps || [];
  const stepsEl = $("steps");
  stepsEl.innerHTML = "";

  let done = 0;
  for (const step of steps) {
    const status = STATUS_LABELS[step.status] ? step.status : "optional";
    const meta = STATUS_LABELS[status];
    if (status === "done") done += 1;

    const div = document.createElement("div");
    div.className = `step ${status}`;
    if (status === "available" && allowWrite) div.classList.add("action-ready");
    div.dataset.stepId = step.id || "";
    div.innerHTML = `
      <div class="step-status">
        <span class="step-badge">
          <span class="step-icon" aria-hidden="true">${escapeHtml(meta.icon)}</span>
          <span>${escapeHtml(meta.label)}</span>
        </span>
      </div>
      <div class="step-body">
        <h3>${escapeHtml(step.title || step.id || "Étape")}</h3>
        <p>${escapeHtml(step.detail || "")}</p>
      </div>`;
    stepsEl.appendChild(div);
  }

  const total = steps.length;
  const pct = total ? Math.round((done / total) * 100) : 0;
  setText(
    "stepSummary",
    total ? `${done}/${total} étapes terminées` : "Aucune étape disponible"
  );
  $("progressFill").style.width = `${pct}%`;
  $("progress").setAttribute("aria-valuenow", String(pct));
}

function hackGuard(state, hackStep) {
  if (!state.allow_write) {
    return {
      ok: false,
      label: "Hacktivation désactivée (lecture seule)",
      hint: "Lecture seule : relancez avec --allow-write pour activer l’hacktivation locale.",
    };
  }
  if (state.busy || pendingAction === "hacktivate" || hackRequested) {
    return {
      ok: false,
      label: "Hacktivation en cours…",
      hint: "Opération en cours sur l’appareil, patientez avant toute nouvelle action.",
    };
  }
  if (pendingAction) {
    return {
      ok: false,
      label: "Lancer l’hacktivation locale",
      hint: "Une autre action est en cours…",
    };
  }
  if (!hackStep) {
    return {
      ok: false,
      label: "Lancer l’hacktivation locale",
      hint: "Étape d’hacktivation indisponible.",
    };
  }
  if (hackStep.status === "done") {
    return {
      ok: false,
      label: "Déjà activé localement",
      hint: "L’appareil est déjà activé localement : aucune action nécessaire.",
    };
  }
  if (hackStep.status === "unsupported") {
    return {
      ok: false,
      label: "Lancer l’hacktivation locale",
      hint: "Appareil ou version iOS non pris en charge par ce module.",
    };
  }
  if (hackStep.status === "blocked") {
    const snap = state.snapshot || {};
    let hint = "Étape bloquée : consultez le détail dans le workflow.";
    if (!snap.connected) {
      hint = "Aucun appareil détecté : branchez l’appareil puis relancez un scan.";
    } else if (String(snap.mode || "").toLowerCase() !== "normal") {
      hint = "L’appareil doit être en mode normal (iOS démarré), pas en DFU/Récupération.";
    } else if (snap.product_version && !["9.3.5", "9.3.6"].includes(snap.product_version)) {
      hint = `iOS ${snap.product_version} hors plage testée (9.3.5/9.3.6).`;
    } else if (hackStep.detail) {
      hint = hackStep.detail;
    }
    return { ok: false, label: "Lancer l’hacktivation locale", hint };
  }
  if (!hackStep.action_enabled || hackStep.status !== "available") {
    return {
      ok: false,
      label: "Lancer l’hacktivation locale",
      hint: "Action non disponible pour cet état.",
    };
  }
  return {
    ok: true,
    label: "Lancer l’hacktivation locale",
    hint: "Garde-fou : confirmation demandée, écriture appareil puis redémarrage.",
  };
}

function renderLogs(state) {
  const logsEl = $("logs");
  const entries = state.logs || [];
  const stick =
    logsFirstRender ||
    logsEl.scrollHeight - logsEl.scrollTop - logsEl.clientHeight < 48;

  if (!entries.length) {
    logsEl.innerHTML = `<p class="log-empty">Aucune entrée pour le moment.</p>`;
  } else {
    logsEl.innerHTML = entries
      .map((entry) => {
        const rawLevel = String(entry.level || "").toLowerCase();
        const level = LOG_LEVELS.includes(rawLevel) ? rawLevel : "info";
        return `<div class="log-line log-${level}">
          <span class="log-time">${escapeHtml(entry.timestamp || "")}</span>
          <span class="log-level">${escapeHtml(level.toUpperCase())}</span>
          <span class="log-message">${escapeHtml(entry.message || "")}</span>
        </div>`;
      })
      .join("");
  }
  logsFirstRender = false;
  if (stick) logsEl.scrollTop = logsEl.scrollHeight;
}

function busyText(state) {
  if (pendingAction === "scan") return "Scan de l’appareil en cours…";
  if (pendingAction === "mock") return "Application du scénario mock…";
  if (pendingAction === "hacktivate") return "Hacktivation demandée…";
  if (state && state.busy) return "Opération sur l’appareil en cours…";
  if (hackRequested) return "Suivi de l’hacktivation…";
  return "";
}

function render(state) {
  if (!state) {
    updateErrorBanner(null);
    return;
  }
  lastState = state;

  // Efface le marqueur de requête une fois le suivi terminé ou en erreur.
  if (hackRequested) {
    const tracked = (state.steps || []).find((x) => x.id === "hacktivation");
    const elapsed = Date.now() - hackRequestedAt;
    if (!state.busy) {
      if ((tracked && tracked.status === "done") || state.last_error || elapsed > 5000) {
        hackRequested = false;
      }
    }
  }

  renderMode(state);
  renderDevice(state);

  const allowWrite = Boolean(state.allow_write);
  const steps = state.steps || [];
  const hackStep = steps.find((x) => x.id === "hacktivation");
  renderSteps(state, allowWrite);

  const guard = hackGuard(state, hackStep);
  const hackBtn = $("hackBtn");
  hackBtn.disabled = !guard.ok;
  hackBtn.textContent = guard.label;
  hackBtn.title = guard.hint;
  const hintEl = $("hackGuardHint");
  hintEl.textContent = guard.hint;
  hintEl.className = `guard-hint ${guard.ok ? "ok" : "blocked"}`;

  const busy = Boolean(state.busy) || Boolean(pendingAction) || hackRequested;
  const scanBtn = $("scanBtn");
  scanBtn.disabled = busy;
  scanBtn.textContent = pendingAction === "scan" ? "Scan en cours…" : "Scanner";

  const mockCard = $("mockCard");
  const scenarios = state.mock_scenarios || [];
  mockCard.hidden = scenarios.length === 0;
  if (scenarios.length) {
    const sel = $("mockScenario");
    const key = scenarios.join("|");
    if (key !== lastScenarioKey) {
      const previous = sel.value;
      sel.innerHTML = scenarios
        .map((x) => `<option value="${escapeHtml(x)}">${escapeHtml(x)}</option>`)
        .join("");
      if (previous && scenarios.includes(previous)) sel.value = previous;
      lastScenarioKey = key;
    }
    sel.disabled = busy;
    const mockBtn = $("mockBtn");
    mockBtn.disabled = busy;
    mockBtn.textContent = pendingAction === "mock" ? "Application…" : "Appliquer";
  }

  const indicator = $("busyIndicator");
  indicator.textContent = busyText(state);
  indicator.classList.toggle("active", Boolean(indicator.textContent));

  renderLogs(state);
  updateErrorBanner(state);
}

async function getState() {
  const res = await fetch("/api/state", { cache: "no-store" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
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

function updatePendingUI() {
  if (lastState) {
    render(lastState);
    return;
  }
  const label = pendingAction === "scan" ? "Scan de l’appareil en cours…" : "";
  $("busyIndicator").textContent = label;
  $("busyIndicator").classList.toggle("active", Boolean(label));
  $("scanBtn").disabled = Boolean(pendingAction);
  $("mockBtn").disabled = Boolean(pendingAction);
  updateErrorBanner(null);
}

async function scan() {
  if (pendingAction || hackRequested) return;
  clearErrors();
  pendingAction = "scan";
  updatePendingUI();
  try {
    const state = await post("/api/scan");
    connectionError = "";
    render(state);
  } catch (err) {
    reportError(`Échec du scan : ${err.message}`);
  } finally {
    pendingAction = "";
    updatePendingUI();
  }
}

async function hacktivate() {
  const state = lastState;
  const hackStep = state && (state.steps || []).find((x) => x.id === "hacktivation");
  const guard = state ? hackGuard(state, hackStep) : { ok: false, hint: "État inconnu." };
  if (!guard.ok || pendingAction || hackRequested) {
    reportError(`Hacktivation bloquée par le garde-fou : ${guard.hint || "action indisponible."}`);
    return;
  }

  const confirmed = window.confirm(
    "⚠️ Garde-fou hacktivation\n\n" +
      "Cette action va modifier l’appareil (payload local itunesstored/MobileGestalt) et le redémarrer.\n" +
      "Elle ne retire pas le verrou iCloud côté serveur Apple et ne détache pas le compte Apple.\n\n" +
      "Appareil de recherche autorisé uniquement. Continuer ?"
  );
  if (!confirmed) return;

  clearErrors();
  pendingAction = "hacktivate";
  updatePendingUI();
  try {
    const data = await post("/api/hacktivate", {});
    hackRequested = true;
    hackRequestedAt = Date.now();
    render(data);
    window.setTimeout(refresh, 400);
    window.setTimeout(refresh, 1200);
  } catch (err) {
    reportError(`Échec du lancement de l’hacktivation : ${err.message}`);
  } finally {
    pendingAction = "";
    updatePendingUI();
  }
}

async function applyMock() {
  if (pendingAction || hackRequested) return;
  if (lastState && lastState.busy) return;
  const scenario = $("mockScenario").value;
  if (!scenario) return;
  clearErrors();
  pendingAction = "mock";
  updatePendingUI();
  try {
    const state = await post("/api/mock/scenario", { scenario });
    connectionError = "";
    render(state);
  } catch (err) {
    reportError(`Impossible d’appliquer le scénario « ${scenario} » : ${err.message}`);
  } finally {
    pendingAction = "";
    updatePendingUI();
  }
}

async function refresh() {
  if (pendingAction) return;
  try {
    const hadConnectionError = Boolean(connectionError);
    const state = await getState();
    if (hadConnectionError) {
      connectionError = "";
      dismissedError = "";
    }
    render(state);
  } catch (err) {
    const message = `Serveur local injoignable (${err.message}). Vérifiez que le processus a5companion est toujours lancé.`;
    if (message !== connectionError) {
      connectionError = message;
      updateErrorBanner(lastState);
    }
  }
}

$("scanBtn").addEventListener("click", scan);
$("hackBtn").addEventListener("click", hacktivate);
$("mockBtn").addEventListener("click", applyMock);
$("errorClose").addEventListener("click", () => {
  dismissedError = currentError(lastState);
  actionError = "";
  connectionError = "";
  updateErrorBanner(lastState);
});

(async function init() {
  await refresh();
  await scan();
  window.setInterval(refresh, 1500);
})();
