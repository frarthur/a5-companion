"use strict";

const $ = (id) => document.getElementById(id);

const PANEL_ORDER = ["connect", "preflight", "scan", "hacktivate", "jailbreak", "ipa"];

const STEP_ICONS = {
  done: "✓",
  todo: "→",
  active: "…",
  warning: "!",
  blocked: "✕",
  unsupported: "✕",
};

const CHECK_STYLES = {
  ok: { cls: "ok", icon: "✓", label: "OK" },
  warn: { cls: "warn", icon: "!", label: "Avertissement" },
  fail: { cls: "fail", icon: "✕", label: "Échec" },
  info: { cls: "info", icon: "i", label: "Info" },
  unknown: { cls: "unknown", icon: "?", label: "Inconnu" },
};

const ACTION_LABELS = {
  restart_usbipd: "Redémarrer usbipd (UAC)",
  stop_amds: "Arrêter Apple Mobile Device (UAC)",
  bind: "Partager avec WSL (bind, UAC)",
  attach: "Attacher à WSL (auto-attach)",
};

const PENDING_LABELS = {
  connect: "Vérification de la connexion…",
  scan: "Scan de l’appareil en cours…",
  preflight: "Pré-vol en cours…",
  fix: "Action de correction en cours…",
  hacktivate: "Lancement de l’hacktivation…",
  ipa: "Téléversement et analyse de l’IPA…",
  install: "Transfert de l’IPA en cours…",
  jailbreak: "Nouvelle détection du jailbreak…",
  mock: "Application du scénario mock…",
};

const ACTIVATION_LABELS = {
  activated: "Activé (local)",
  unactivated: "Non activé (écran Hello)",
  unknown: "Inconnu",
};

const MODE_LABELS = {
  normal: "Normal (iOS démarré)",
  recovery: "Récupération",
  dfu: "DFU",
  unknown: "Inconnu",
};

const JB_PHASE_LABELS = {
  disconnected: "Appareil non connecté",
  unsupported: "Appareil non pris en charge",
  wrong_mode: "Mode appareil incorrect",
  locked: "Écran d’activation (hacktivation requise)",
  ready: "Prêt pour le jailbreak (Carbon/Safari)",
  jailbroken: "Jailbreak actif détecté",
};

const LOG_LEVELS = ["info", "warn", "error", "action"];

let lastState = null;
let selectedStep = "connect";
let userNavigated = false;
let pendingAction = "";
let uploadBusy = false;
let actionError = "";
let connectionError = "";
let dismissedError = "";
let mockKey = "";
let logsKey = "";
let fastTimer = null;
let toastTimer = null;
let refreshing = false;
let confirmResolver = null;

// ---------------------------------------------------------------------------
// Utilities
// ---------------------------------------------------------------------------
function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function setText(id, value) {
  const el = $(id);
  if (el) el.textContent = value;
}

function formatSize(bytes) {
  let value = Number(bytes || 0);
  if (!Number.isFinite(value) || value <= 0) return "0 o";
  for (const unit of ["o", "Kio", "Mio", "Gio"]) {
    if (value < 1024 || unit === "Gio") {
      return unit === "o" ? `${Math.round(value)} o` : `${value.toFixed(1)} ${unit}`;
    }
    value /= 1024;
  }
  return `${value.toFixed(1)} Gio`;
}

function activationLabel(value) {
  if (!value) return "—";
  return ACTIVATION_LABELS[String(value).toLowerCase()] || String(value);
}

function modeLabel(value) {
  if (!value) return "—";
  return MODE_LABELS[String(value).toLowerCase()] || String(value);
}

function copyButton(value, label = "Copier") {
  return `<button class="btn ghost small" type="button" data-copy="${escapeHtml(value)}">${escapeHtml(label)}</button>`;
}

function showToast(message, kind = "") {
  const el = $("toast");
  el.textContent = message;
  el.className = `toast ${kind}`.trim();
  el.hidden = false;
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => {
    el.hidden = true;
  }, 4200);
}

async function copyText(value) {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(value);
    } else {
      const ta = document.createElement("textarea");
      ta.value = value;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
    }
    showToast("Copié dans le presse-papiers.", "ok");
  } catch (err) {
    showToast(`Copie impossible : ${err.message}`, "error");
  }
}

// ---------------------------------------------------------------------------
// API
// ---------------------------------------------------------------------------
async function apiGet(url) {
  const res = await fetch(url, { cache: "no-store" });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

async function apiPost(url, body = {}) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

// ---------------------------------------------------------------------------
// Error banner & pending state
// ---------------------------------------------------------------------------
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
  showToast(message, "error");
}

function clearErrors() {
  actionError = "";
  connectionError = "";
  dismissedError = "";
}

function setPending(action) {
  pendingAction = action || "";
  updateBusyIndicator();
  if (lastState) render(lastState);
}

function updateBusyIndicator() {
  const el = $("busyIndicator");
  let text = "";
  if (pendingAction) {
    text = PENDING_LABELS[pendingAction] || "Opération en cours…";
  } else if (lastState && lastState.busy) {
    text = "Opération sur l’appareil en cours…";
  }
  el.textContent = text;
  el.classList.toggle("active", Boolean(text));
}

// ---------------------------------------------------------------------------
// Confirm modal
// ---------------------------------------------------------------------------
function askConfirm({ title, bodyHtml, confirmLabel = "Confirmer", cancelLabel = "Annuler", danger = false }) {
  return new Promise((resolve) => {
    confirmResolver = resolve;
    $("confirmTitle").textContent = title;
    $("confirmBody").innerHTML = bodyHtml;
    $("confirmOk").textContent = confirmLabel;
    $("confirmOk").className = `btn ${danger ? "danger" : "primary"}`;
    $("confirmCancel").textContent = cancelLabel;
    $("confirmModal").hidden = false;
    $("confirmOk").focus();
  });
}

function closeConfirm(result) {
  const resolver = confirmResolver;
  confirmResolver = null;
  $("confirmModal").hidden = true;
  if (resolver) resolver(result);
}

// ---------------------------------------------------------------------------
// Renderers
// ---------------------------------------------------------------------------
function renderHeader(state) {
  const version = state.version || "1.0.0";
  setText("versionPill", `v${version}`);
  setText("footerVersion", `v${version}`);
  setText("backendPill", `backend ${state.backend || "?"}`);
  setText("connPill", connectionError ? "serveur injoignable" : "serveur en ligne");
  $("connPill").className = `pill ${connectionError ? "pill-offline" : "pill-ok"}`;

  const allowWrite = Boolean(state.allow_write);
  const modePill = $("modePill");
  modePill.textContent = allowWrite ? "écriture autorisée" : "lecture seule";
  modePill.className = `pill ${allowWrite ? "pill-write" : "pill-readonly"}`;

  const banner = $("modeBanner");
  banner.className = `mode-banner ${allowWrite ? "write" : "readonly"}`;
  if (allowWrite) {
    $("modeIcon").textContent = "✍️";
    $("modeBannerTitle").textContent = "Mode écriture autorisée — confirmation explicite requise";
    $("modeBannerText").textContent =
      "L’hacktivation locale et le transfert IPA peuvent modifier l’appareil et le redémarrer. " +
      "Chaque action demande une confirmation ; le verrou iCloud côté serveur Apple n’est pas retiré.";
  } else {
    $("modeIcon").textContent = "🔒";
    $("modeBannerTitle").textContent = "Mode lecture seule";
    $("modeBannerText").textContent =
      "Aucune écriture sur l’appareil : scan, pré-vol et validation uniquement. " +
      "Relancez avec --allow-write (ou le lanceur Windows) pour activer l’hacktivation locale et le transfert IPA.";
  }
  $("mockBadge").hidden = state.backend !== "mock";
}

function renderStepper(state) {
  const wizard = state.wizard || {};
  const steps = wizard.steps || [];
  if (!userNavigated && wizard.current_step && PANEL_ORDER.includes(wizard.current_step)) {
    selectedStep = wizard.current_step;
  }
  if (!PANEL_ORDER.includes(selectedStep)) selectedStep = "connect";

  const currentLabel = (steps.find((s) => s.id === wizard.current_step) || {}).title || "";
  setText("wizardHeadline", "Parcours guidé");
  setText(
    "wizardSummary",
    `${wizard.done_count || 0}/${wizard.total || steps.length} étapes terminées` +
      (currentLabel ? ` · étape conseillée : ${currentLabel}` : "")
  );

  $("stepper").innerHTML = steps
    .map((step) => {
      const status = step.status || "todo";
      const icon = STEP_ICONS[status] || "•";
      const selected = step.id === selectedStep ? " selected" : "";
      return `<button class="step-btn ${escapeHtml(status)}${selected}" type="button" role="tab"
        aria-selected="${step.id === selectedStep}" data-step="${escapeHtml(step.id)}" title="${escapeHtml(step.summary || "")}">
        <span class="step-top"><span class="step-num">${escapeHtml(icon)}</span><span class="step-title">${escapeHtml(step.title || step.id)}</span></span>
        <span class="step-status">${escapeHtml(step.status_label || status)}</span>
      </button>`;
    })
    .join("");

  const pct = Number(wizard.percent || 0);
  $("progressFill").style.width = `${pct}%`;
  $("progress").setAttribute("aria-valuenow", String(pct));

  for (const id of PANEL_ORDER) {
    const panel = document.querySelector(`[data-panel="${id}"]`);
    if (panel) panel.hidden = id !== selectedStep;
  }
}

function renderDevice(state) {
  const s = state.snapshot || {};
  const cpid = Number(s.cpid || 0);
  setText("dConnected", s.connected ? "connecté" : "non détecté");
  setText("dMode", modeLabel(s.mode));
  setText("dModel", s.product_type || "—");
  setText("dCpid", cpid ? `0x${cpid.toString(16).padStart(4, "0")}` : "—");
  setText("dIos", s.product_version ? `${s.product_version} (${s.build_version || "?"})` : "—");
  setText("dActivation", activationLabel(s.activation_state));
  setText("dJailbreak", s.jailbroken ? "oui" : "non");
  setText("dPwned", s.pwned ? "oui" : "non");
  setText("deviceNote", s.note || "");

  $("dConnected").className = s.connected ? "value-ok" : "value-muted";
  const activated = String(s.activation_state || "").toLowerCase() === "activated";
  $("dActivation").className = activated ? "value-ok" : "value-muted";
  $("dJailbreak").className = s.jailbroken ? "value-ok" : "value-muted";
  $("dCpid").className = cpid === 0x8942 ? "value-ok" : "value-bad";
}

function renderValidation(state) {
  const checks = (state.wizard && state.wizard.validation_checks) || [];
  $("validationChecks").innerHTML = checks
    .map((check) => {
      const cls = check.ok ? "ok" : "warn";
      const icon = check.ok ? "✓" : "!";
      return `<div class="check-row ${cls}">
        <div class="check-icon" aria-hidden="true">${icon}</div>
        <div class="check-body">
          <div class="check-title">${escapeHtml(check.label)}</div>
          <div class="check-detail">${escapeHtml(check.detail || "")}</div>
        </div>
      </div>`;
    })
    .join("");
}

function renderPreflight(state) {
  const pf = state.preflight;
  const summaryEl = $("preflightSummary");
  const checksEl = $("preflightChecks");
  if (!pf) {
    summaryEl.innerHTML = `<span class="warn">Pré-vol non lancé.</span><span class="muted">Cliquez sur « Relancer le pré-vol » ou « Vérifier la connexion ».</span>`;
    checksEl.innerHTML = "";
    return;
  }
  const env = pf.environment || {};
  const summaryParts = [];
  if (pf.ok) {
    summaryParts.push(`<span class="ok">✓ Transport prêt</span>`);
  } else {
    summaryParts.push(`<span class="fail">✕ ${Number(pf.failures || 0)} échec(s)</span>`);
  }
  summaryParts.push(`<span class="badge warn">${Number(pf.warnings || 0)} avertissement(s)</span>`);
  summaryParts.push(`<span class="badge info">${env.wsl ? `WSL${env.distro ? " " + env.distro : ""}` : "hors WSL"}</span>`);
  if (env.socket_path) summaryParts.push(`<span class="badge">socket ${escapeHtml(env.socket_path)}</span>`);
  if (state.backend === "mock") summaryParts.push(`<span class="badge warn">mode démo : pré-vol informatif</span>`);
  summaryEl.innerHTML = summaryParts.join("");

  checksEl.innerHTML = (pf.checks || [])
    .map((check) => {
      const style = CHECK_STYLES[check.status] || CHECK_STYLES.unknown;
      const fixLines = (check.fix || [])
        .map(
          (line) =>
            `<div class="fix-line"><code>${escapeHtml(line)}</code>${copyButton(line)}</div>`
        )
        .join("");
      let actions = "";
      if (check.action) {
        const label = ACTION_LABELS[check.action] || `Corriger (${check.action})`;
        const busid = check.busid ? ` data-busid="${escapeHtml(check.busid)}"` : "";
        const elevated = check.elevated ? ` data-elevated="1"` : "";
        actions = `<div class="check-actions"><button class="btn small" type="button"
          data-preflight-action="${escapeHtml(check.action)}"${busid}${elevated}>${escapeHtml(label)}</button></div>`;
      }
      return `<div class="check-row ${style.cls}">
        <div class="check-icon" aria-hidden="true">${style.icon}</div>
        <div class="check-body">
          <div class="check-title">${escapeHtml(check.title || check.id)}</div>
          <div class="check-detail">${escapeHtml(check.detail || "")}</div>
          ${fixLines ? `<div class="check-fix">${fixLines}</div>` : ""}
          ${actions}
        </div>
      </div>`;
    })
    .join("");
}

function renderHacktivation(state) {
  const snapshot = state.snapshot || {};
  const wizard = state.wizard || {};
  const progress = state.progress || {};
  const activated = String(snapshot.activation_state || "").toLowerCase() === "activated";
  const busy = Boolean(state.busy) || pendingAction === "hacktivate";
  const can = Boolean(wizard.can_hacktivate) && !busy && !pendingAction;

  const guardBox = $("hackGuardBox");
  const guardTitle = $("hackGuardTitle");
  const guardHint = $("hackGuardHint");
  if (activated) {
    guardBox.className = "guard-box ok";
    guardTitle.textContent = "Activé localement";
    guardHint.textContent = "Aucune action nécessaire : l’appareil rapporte ActivationState=Activated.";
  } else if (wizard.can_hacktivate) {
    guardBox.className = "guard-box ok";
    guardTitle.textContent = "Prêt pour l’hacktivation locale";
    guardHint.textContent = wizard.hacktivate_reason || "Confirmation explicite requise avant écriture.";
  } else {
    guardBox.className = "guard-box blocked";
    guardTitle.textContent = "Action indisponible";
    guardHint.textContent = wizard.hacktivate_reason || "Conditions préalables non remplies.";
  }

  const btn = $("hackBtn");
  btn.disabled = !can || activated;
  btn.textContent = busy
    ? "Hacktivation en cours…"
    : activated
    ? "Déjà activé localement"
    : "Lancer l’hacktivation locale…";
  btn.title = activated
    ? "Appareil déjà activé localement."
    : wizard.hacktivate_reason || "";

  const stages = progress.stages || [];
  const pct = Number(progress.percent || 0);
  $("hackProgress").innerHTML = stages
    .map((stage) => {
      const stateName = stage.state || "pending";
      const icon =
        stateName === "done" ? "✓" : stateName === "active" ? "●" : stateName === "error" ? "✕" : "○";
      return `<div class="timeline-item ${escapeHtml(stateName)}">
        <div class="timeline-dot" aria-hidden="true">${icon}</div>
        <div>
          <div class="timeline-label">${escapeHtml(stage.label)} <span class="muted">· ${escapeHtml(stage.detail || "")}</span></div>
        </div>
      </div>`;
    })
    .join("") + `<div class="summary-strip" style="margin:8px 0 0"><span class="badge ${pct === 100 ? "ok" : progress.failed ? "bad" : "info"}">${pct}%</span><span class="muted">${progress.started ? "Suivi de la dernière tentative" : "Aucune tentative lancée"}</span></div>`;

  const resultEl = $("hackResult");
  if (progress.failed || (state.last_error && progress.started && !activated)) {
    resultEl.hidden = false;
    resultEl.className = "result-box failed";
    resultEl.innerHTML = `<strong>Hacktivation non aboutie</strong><span>${escapeHtml(
      state.last_error || "Consultez le journal : vérifiez le Wi-Fi de l’appareil, le rattachement usbipd --auto-attach et le socket usbmuxd."
    )}</span>`;
  } else if (activated) {
    resultEl.hidden = false;
    resultEl.className = "result-box";
    resultEl.innerHTML = `<strong>✓ Activation locale confirmée</strong><span>L’appareil rapporte <code>ActivationState=Activated</code>. Vous pouvez passer à l’assistant jailbreak. Le verrou côté serveur Apple n’est pas retiré.</span>`;
  } else {
    resultEl.hidden = true;
    resultEl.innerHTML = "";
  }
}

function renderLogs(state) {
  const logsEl = $("logs");
  const entries = state.logs || [];
  const last = entries.length ? entries[entries.length - 1] : null;
  const key = `${entries.length}|${last ? last.timestamp + last.message : ""}`;
  if (key === logsKey) return;
  logsKey = key;
  const stick = logsEl.scrollHeight - logsEl.scrollTop - logsEl.clientHeight < 60;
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
  if (stick) logsEl.scrollTop = logsEl.scrollHeight;
}

function renderJailbreak(state) {
  const snapshot = state.snapshot || {};
  const jb = state.jailbreak || {};
  const activated = String(snapshot.activation_state || "").toLowerCase() === "activated";
  $("jbBlocked").hidden = activated;
  $("jbContent").hidden = !activated;
  if (!activated) return;

  const phase = jb.phase || "locked";
  $("jbPhase").innerHTML = `
    <span class="badge ${phase === "jailbroken" ? "ok" : phase === "ready" ? "warn" : "bad"}">${escapeHtml(JB_PHASE_LABELS[phase] || phase)}</span>
    <span class="muted">${snapshot.jailbroken ? "Jailbreak actif : Cydia/SSH/AFC2 détectés." : "Jailbreak inactif ou partiel : suivez Carbon puis vérifiez."}</span>
  `;

  $("jbComponents").innerHTML = (jb.components || [])
    .map((comp) => {
      const cls = comp.state === "installed" ? "ok" : comp.state === "absent" ? "bad" : "warn";
      const label = comp.state === "installed" ? "Installé" : comp.state === "absent" ? "Absent" : "Inconnu";
      return `<div class="component">
        <div>
          <div class="comp-label">${escapeHtml(comp.label)}</div>
          <div class="comp-help">${escapeHtml(comp.help || comp.detail || "")}</div>
        </div>
        <span class="badge ${cls}">${label}</span>
      </div>`;
    })
    .join("");

  $("jbSteps").innerHTML = (jb.steps || [])
    .map((step) => {
      const status = step.status || "blocked";
      const label = status === "done" ? "Fait" : status === "available" ? "À faire" : "Bloqué";
      const badgeCls = status === "done" ? "ok" : status === "available" ? "info" : "bad";
      const url = step.url
        ? `<div class="url-line"><code>${escapeHtml(step.url)}</code>${copyButton(step.url)}</div>`
        : "";
      const commands = (step.commands || [])
        .map(
          (cmd) => `<div class="command-card">
            <div class="command-head"><span class="command-title">${escapeHtml(cmd.title || "Commande")}</span>${copyButton(cmd.command)}</div>
            <div class="command-line"><code>${escapeHtml(cmd.command)}</code></div>
            ${cmd.note ? `<div class="command-note">${escapeHtml(cmd.note)}</div>` : ""}
          </div>`
        )
        .join("");
      return `<article class="guide-card ${escapeHtml(status)}">
        <div class="guide-head">
          <span class="guide-title">${escapeHtml(step.number ? step.number + ". " : "")}${escapeHtml(step.title)}</span>
          <span class="badge ${badgeCls}">${label}</span>
        </div>
        <div class="guide-body">${escapeHtml(step.body || "")}</div>
        ${url}
        ${commands ? `<div class="command-list" style="margin-top:8px">${commands}</div>` : ""}
      </article>`;
    })
    .join("");

  $("jbCommands").innerHTML = (jb.commands || [])
    .map(
      (cmd) => `<div class="command-card">
        <div class="command-head"><span class="command-title">${escapeHtml(cmd.title || "Commande")}</span>${copyButton(cmd.command)}</div>
        <div class="command-line"><code>${escapeHtml(cmd.command)}</code></div>
        ${cmd.note ? `<div class="command-note">${escapeHtml(cmd.note)}</div>` : ""}
      </div>`
    )
    .join("");

  $("jbAlternatives").innerHTML = (jb.alternatives || [])
    .map(
      (alt) => `<div class="alt-card"><strong>${escapeHtml(alt.name)}</strong>${escapeHtml(alt.detail)}</div>`
    )
    .join("");

  $("jbNotes").innerHTML = `<strong>Limites :</strong><ul>${(jb.notes || [])
    .map((note) => `<li>${escapeHtml(note)}</li>`)
    .join("")}</ul>`;
}

function renderIpa(state) {
  const snapshot = state.snapshot || {};
  const wizard = state.wizard || {};
  const activated = String(snapshot.activation_state || "").toLowerCase() === "activated";
  const ipa = state.ipa;
  const lastInstall = state.last_install;
  const busy = Boolean(state.busy) || pendingAction === "install";

  $("ipaBlocked").hidden = activated;
  $("ipaContent").hidden = !activated;

  const uploadStatus = $("ipaUploadStatus");
  if (uploadBusy) {
    uploadStatus.hidden = false;
    uploadStatus.textContent = "Téléversement et analyse locale de l’IPA…";
  } else {
    uploadStatus.hidden = true;
    uploadStatus.textContent = "";
  }

  const validationEl = $("ipaValidation");
  const optionsEl = $("ipaOptions");
  const installBtn = $("ipaInstallBtn");
  const cleanupBtn = $("ipaCleanupBtn");

  if (ipa && ipa.validation) {
    const v = ipa.validation;
    const info = v.info || {};
    const binary = v.binary || {};
    const archs = (binary.archs || [])
      .map((a) => `${a.arch} (${a.bits}-bit)`)
      .join(", ") || "—";
    const statusCls = v.status === "ok" ? "ok" : v.status === "warning" ? "warn" : "bad";
    const statusLabel = v.status === "ok" ? "Compatible" : v.status === "warning" ? "Compatible avec avertissements" : "Incompatible";
    const messages = [
      ...(v.errors || []).map((m) => `<div class="msg-line error"><span>✕</span><span>${escapeHtml(m)}</span></div>`),
      ...(v.warnings || []).map((m) => `<div class="msg-line warning"><span>!</span><span>${escapeHtml(m)}</span></div>`),
    ].join("");
    validationEl.hidden = false;
    validationEl.innerHTML = `
      <div class="validation-head">
        <span class="validation-name">${escapeHtml(ipa.safe_filename || ipa.filename)}</span>
        <span class="badge ${statusCls}">${statusLabel}</span>
      </div>
      <div class="validation-grid">
        <div><span>Application</span><strong>${escapeHtml(info.name || "—")}</strong></div>
        <div><span>Bundle ID</span><strong>${escapeHtml(info.bundle_id || "—")}</strong></div>
        <div><span>Version</span><strong>${escapeHtml(info.version || "—")}${info.build ? ` (${escapeHtml(info.build)})` : ""}</strong></div>
        <div><span>iOS minimum</span><strong>${escapeHtml(info.minimum_os || "non déclaré")}</strong></div>
        <div><span>Architectures</span><strong>${escapeHtml(archs)}</strong></div>
        <div><span>Taille</span><strong>${escapeHtml(formatSize(ipa.size_bytes))}</strong></div>
        <div><span>Destination appareil</span><strong>${escapeHtml(ipa.device_target || "—")}</strong></div>
        <div><span>Tranche 32-bit ARM</span><strong>${binary.has_32bit_arm ? "oui ✓" : "non ✕"}</strong></div>
      </div>
      ${messages ? `<div class="validation-messages">${messages}</div>` : ""}
    `;
    optionsEl.hidden = false;
    const ready = Boolean(v.valid) && Boolean(wizard.ready_for_ipa) && !busy && !pendingAction;
    installBtn.disabled = !ready;
    installBtn.textContent = busy
      ? "Transfert en cours…"
      : !v.valid
      ? "IPA incompatible"
      : !wizard.ready_for_ipa
      ? "Appareil non prêt"
      : "Transférer sur l’appareil…";
    cleanupBtn.disabled = busy || Boolean(pendingAction);
  } else {
    validationEl.hidden = true;
    validationEl.innerHTML = "";
    optionsEl.hidden = true;
    cleanupBtn.disabled = true;
  }

  const resultEl = $("ipaResult");
  if (lastInstall) {
    const ok = Boolean(lastInstall.ok);
    const badges = [];
    if (lastInstall.installed) badges.push(`<span class="badge ok">Installé</span>`);
    if (lastInstall.ssh_used) badges.push(`<span class="badge info">ipainstaller / SSH</span>`);
    if (lastInstall.cleaned) badges.push(`<span class="badge ok">Nettoyé sur l’appareil</span>`);
    if (lastInstall.used_afc2 === false && lastInstall.device_path) badges.push(`<span class="badge warn">Repli AFC média</span>`);
    if (lastInstall.device_path) badges.push(`<span class="badge">${escapeHtml(lastInstall.device_path)}</span>`);
    const manualCmd = lastInstall.command || (lastInstall.device_path ? `ipainstaller ${lastInstall.device_path}` : "");
    resultEl.hidden = false;
    resultEl.className = `result-box${ok ? "" : " failed"}`;
    resultEl.innerHTML = `<strong>${ok ? "✓ Opération IPA terminée" : "✕ Échec de l’opération IPA"}</strong>
      <span>${escapeHtml(lastInstall.message || "")}</span>
      <div class="result-meta">${badges.join("")}</div>
      ${!lastInstall.installed && manualCmd ? `<div class="fix-line"><code>${escapeHtml(manualCmd)}</code>${copyButton(manualCmd)}</div>` : ""}`;
  } else {
    resultEl.hidden = true;
    resultEl.innerHTML = "";
  }
}

function renderMock(state) {
  const scenarios = state.mock_scenarios || [];
  const card = $("mockCard");
  card.hidden = scenarios.length === 0;
  if (!scenarios.length) return;
  const sel = $("mockScenario");
  const key = scenarios.join("|");
  if (key !== mockKey) {
    const previous = sel.value;
    sel.innerHTML = scenarios
      .map((x) => `<option value="${escapeHtml(x)}">${escapeHtml(x)}</option>`)
      .join("");
    if (previous && scenarios.includes(previous)) sel.value = previous;
    mockKey = key;
  }
  const busy = Boolean(state.busy) || Boolean(pendingAction);
  sel.disabled = busy;
  const btn = $("mockBtn");
  btn.disabled = busy;
  btn.textContent = pendingAction === "mock" ? "Application…" : "Appliquer";
}

function render(state) {
  if (!state) {
    updateErrorBanner(null);
    return;
  }
  lastState = state;
  renderHeader(state);
  renderStepper(state);
  renderDevice(state);
  renderValidation(state);
  renderPreflight(state);
  renderHacktivation(state);
  renderJailbreak(state);
  renderIpa(state);
  renderLogs(state);
  renderMock(state);
  updateBusyIndicator();
  updateErrorBanner(state);

  const disableGlobal = Boolean(pendingAction) || Boolean(state.busy);
  const refreshBtn = $("refreshBtn");
  refreshBtn.disabled = disableGlobal;
  const connectBtn = $("btnConnectCheck");
  connectBtn.disabled = disableGlobal;
  connectBtn.textContent = pendingAction === "connect" ? "Vérification…" : "Vérifier la connexion";
  const preflightBtn = $("btnPreflightRefresh");
  preflightBtn.disabled = disableGlobal;
  preflightBtn.textContent = pendingAction === "preflight" ? "Pré-vol en cours…" : "Relancer le pré-vol";
  const scanBtn = $("btnScan");
  scanBtn.disabled = disableGlobal;
  scanBtn.textContent = pendingAction === "scan" ? "Scan en cours…" : "Scanner l’appareil";
  const jbBtn = $("btnJailbreakRefresh");
  jbBtn.disabled = disableGlobal;
  jbBtn.textContent = pendingAction === "jailbreak" ? "Détection…" : "Revérifier la détection";
}

// ---------------------------------------------------------------------------
// Actions
// ---------------------------------------------------------------------------
function startFastPoll() {
  stopFastPoll();
  fastTimer = window.setInterval(async () => {
    if (refreshing || pendingAction) return;
    refreshing = true;
    try {
      const state = await apiGet("/api/state");
      connectionError = "";
      render(state);
      if (!state.busy) stopFastPoll();
    } catch (err) {
      // The regular poll will surface connection errors.
    } finally {
      refreshing = false;
    }
  }, 700);
}

function stopFastPoll() {
  if (fastTimer) {
    window.clearInterval(fastTimer);
    fastTimer = null;
  }
}

async function refresh() {
  if (refreshing || pendingAction) return;
  refreshing = true;
  try {
    const hadConnectionError = Boolean(connectionError);
    const state = await apiGet("/api/state");
    if (hadConnectionError) {
      connectionError = "";
      dismissedError = "";
    }
    if (actionError && !state.last_error) {
      // Keep explicit action errors until dismissed by the next successful action.
    }
    render(state);
  } catch (err) {
    const message = `Serveur local injoignable (${err.message}). Vérifiez que le processus a5companion est lancé.`;
    if (message !== connectionError) {
      connectionError = message;
      updateErrorBanner(lastState);
      const connPill = $("connPill");
      connPill.textContent = "serveur injoignable";
      connPill.className = "pill pill-offline";
    }
  } finally {
    refreshing = false;
  }
}

async function connectCheck() {
  if (pendingAction) return;
  clearErrors();
  setPending("connect");
  try {
    await apiPost("/api/scan", {});
    const state = await apiPost("/api/preflight/refresh", {});
    connectionError = "";
    userNavigated = false;
    render(state);
    const wizard = state.wizard || {};
    if (state.snapshot && state.snapshot.connected) {
      showToast("Appareil détecté et pré-vol terminé.", "ok");
    } else {
      showToast("Pré-vol terminé : aucun appareil détecté pour l’instant.", "");
    }
    if (wizard.current_step) userNavigated = false;
  } catch (err) {
    reportError(`Échec de la vérification : ${err.message}`);
  } finally {
    setPending("");
  }
}

async function refreshPreflight() {
  if (pendingAction) return;
  clearErrors();
  setPending("preflight");
  try {
    const state = await apiPost("/api/preflight/refresh", {});
    connectionError = "";
    render(state);
  } catch (err) {
    reportError(`Échec du pré-vol : ${err.message}`);
  } finally {
    setPending("");
  }
}

async function scanDevice() {
  if (pendingAction) return;
  clearErrors();
  setPending("scan");
  try {
    const state = await apiPost("/api/scan", {});
    connectionError = "";
    userNavigated = false;
    render(state);
    showToast(state.snapshot && state.snapshot.connected ? "Scan terminé." : "Aucun appareil détecté.", state.snapshot && state.snapshot.connected ? "ok" : "");
  } catch (err) {
    reportError(`Échec du scan : ${err.message}`);
  } finally {
    setPending("");
  }
}

async function requestPreflightFix(action, busid, elevated) {
  if (pendingAction) return;
  const label = ACTION_LABELS[action] || action;
  const elevatedNote = elevated
    ? `<p>Cette action ouvre une <strong>fenêtre d’élévation Windows (UAC)</strong>. Acceptez-la pour exécuter la commande.</p>`
    : `<p>Cette action exécute une commande locale non élevée via <code>usbipd</code>.</p>`;
  const ok = await askConfirm({
    title: `Action de correction : ${label}`,
    confirmLabel: "Exécuter",
    danger: false,
    bodyHtml: `<p>${escapeHtml(label)}${busid ? ` (busid <code>${escapeHtml(busid)}</code>)` : ""}.</p>${elevatedNote}
      <p class="muted">Vous pouvez aussi copier la commande manuelle affichée dans le pré-vol.</p>`,
  });
  if (!ok) return;
  clearErrors();
  setPending("fix");
  try {
    const data = await apiPost("/api/preflight/fix", { action, busid: busid || null });
    const state = data.state || data;
    connectionError = "";
    render(state);
    const result = data.result || {};
    showToast(result.message || "Action exécutée.", result.ok === false ? "error" : "ok");
  } catch (err) {
    reportError(`Échec de l’action : ${err.message}`);
  } finally {
    setPending("");
  }
}

async function requestHacktivate() {
  const state = lastState;
  if (!state) return;
  if (pendingAction || state.busy) return;
  const wizard = state.wizard || {};
  if (!wizard.can_hacktivate) {
    reportError(`Hacktivation indisponible : ${wizard.hacktivate_reason || "conditions non remplies."}`);
    return;
  }
  const ok = await askConfirm({
    title: "Confirmer l’hacktivation locale",
    confirmLabel: "Confirmer et lancer l’hacktivation",
    danger: true,
    bodyHtml: `
      <p>Cette action va <strong>modifier l’appareil</strong> et le <strong>redémarrer deux fois</strong> :</p>
      <ul>
        <li>écriture de <code>Downloads/downloads.28.sqlitedb</code> et <code>Downloads/patched.plist</code> par AFC (blocs de 32 Kio) ;</li>
        <li>redémarrage, vérification <code>ShouldHactivate=true</code>, second redémarrage ;</li>
        <li>attente de <code>ActivationState=Activated</code>.</li>
      </ul>
      <p><strong>Locale uniquement :</strong> le verrou iCloud/Apple côté serveur n’est pas retiré et le compte Apple n’est pas détaché.</p>
      <p>Prérequis : Wi-Fi actif sur l’appareil et le PC, appareil de recherche autorisé, <code>usbipd attach --auto-attach</code> actif.</p>
    `,
  });
  if (!ok) return;
  clearErrors();
  setPending("hacktivate");
  try {
    const data = await apiPost("/api/hacktivate", {});
    connectionError = "";
    render(data);
    startFastPoll();
  } catch (err) {
    reportError(`Échec du lancement de l’hacktivation : ${err.message}`);
  } finally {
    pendingAction = "";
    updateBusyIndicator();
    if (lastState) render(lastState);
  }
}

async function refreshJailbreak() {
  if (pendingAction) return;
  clearErrors();
  setPending("jailbreak");
  try {
    const state = await apiPost("/api/jailbreak/refresh", {});
    connectionError = "";
    render(state);
    showToast("Détection du jailbreak actualisée.", "ok");
  } catch (err) {
    reportError(`Échec de la détection : ${err.message}`);
  } finally {
    setPending("");
  }
}

async function uploadIpa(file) {
  if (!file || pendingAction || uploadBusy) return;
  if (!/\.ipa$/i.test(file.name)) {
    reportError("Veuillez sélectionner un fichier avec l’extension .ipa.");
    return;
  }
  clearErrors();
  uploadBusy = true;
  setPending("ipa");
  const input = $("ipaInput");
  try {
    const res = await fetch(`/api/ipa/upload?filename=${encodeURIComponent(file.name)}`, {
      method: "POST",
      headers: { "Content-Type": "application/octet-stream" },
      body: file,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    connectionError = "";
    render(data);
    const status = data.ipa && data.ipa.validation ? data.ipa.validation.status : "";
    showToast(
      status === "ok"
        ? "IPA analysé : compatible."
        : status === "warning"
        ? "IPA analysé avec avertissements."
        : "IPA analysé : incompatible.",
      status === "ok" ? "ok" : status === "warning" ? "" : "error"
    );
  } catch (err) {
    reportError(`Échec de l’analyse IPA : ${err.message}`);
  } finally {
    uploadBusy = false;
    pendingAction = "";
    input.value = "";
    updateBusyIndicator();
    if (lastState) render(lastState);
  }
}

async function requestInstallIpa() {
  const state = lastState;
  if (!state || pendingAction || state.busy) return;
  const ipa = state.ipa;
  const wizard = state.wizard || {};
  if (!ipa || !ipa.validation || !ipa.validation.valid) {
    reportError("Aucun IPA valide chargé.");
    return;
  }
  if (!state.allow_write) {
    reportError("Mode lecture seule : relancez avec --allow-write (ou le lanceur Windows) pour transférer un IPA.");
    return;
  }
  if (!wizard.ready_for_ipa) {
    reportError(`Transfert indisponible : ${wizard.hacktivate_reason || "appareil non prêt (activation locale requise)."}`);
    return;
  }
  const install = $("ipaInstallCheck").checked;
  const cleanup = $("ipaCleanupCheck").checked;
  const ok = await askConfirm({
    title: "Transférer l’IPA sur l’appareil",
    confirmLabel: "Confirmer le transfert",
    bodyHtml: `
      <p>Fichier : <code>${escapeHtml(ipa.safe_filename)}</code> (${escapeHtml(formatSize(ipa.size_bytes))}).</p>
      <ul>
        <li>transfert par blocs de 32 Kio vers <code>/var/mobile/Documents/${escapeHtml(ipa.safe_filename)}</code> via AFC2 (repli AFC média <code>/Downloads</code> si AFC2 absent) ;</li>
        <li>${install ? "installation via <code>ipainstaller</code> en SSH si OpenSSH et ipainstaller sont présents ;" : "transfert seul, sans installation automatique ;"}</li>
        <li>${cleanup ? "suppression de l’IPA sur l’appareil après installation réussie." : "fichier conservé sur l’appareil."}</li>
      </ul>
    `,
  });
  if (!ok) return;
  clearErrors();
  setPending("install");
  try {
    const data = await apiPost("/api/ipa/install", { install, cleanup });
    connectionError = "";
    render(data);
    startFastPoll();
  } catch (err) {
    reportError(`Échec du transfert IPA : ${err.message}`);
  } finally {
    pendingAction = "";
    updateBusyIndicator();
    if (lastState) render(lastState);
  }
}

async function cleanupIpa() {
  if (pendingAction) return;
  clearErrors();
  try {
    const state = await apiPost("/api/ipa/cleanup", {});
    connectionError = "";
    render(state);
    showToast("IPA local retiré de la session.", "ok");
  } catch (err) {
    reportError(`Échec du nettoyage : ${err.message}`);
  }
}

async function applyMock() {
  if (pendingAction || (lastState && lastState.busy)) return;
  const scenario = $("mockScenario").value;
  if (!scenario) return;
  clearErrors();
  setPending("mock");
  try {
    const state = await apiPost("/api/mock/scenario", { scenario });
    connectionError = "";
    userNavigated = false;
    render(state);
    showToast(`Scénario mock « ${scenario} » appliqué.`, "ok");
  } catch (err) {
    reportError(`Impossible d’appliquer le scénario « ${scenario} » : ${err.message}`);
  } finally {
    setPending("");
  }
}

async function exportDiagnostics() {
  try {
    const diag = await apiGet("/api/diagnostics");
    const blob = new Blob([JSON.stringify(diag, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
    a.href = url;
    a.download = `a5-companion-diagnostics-${stamp}.json`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    showToast("Diagnostics exportés (sans UDID/ECID).", "ok");
  } catch (err) {
    reportError(`Export des diagnostics impossible : ${err.message}`);
  }
}

// ---------------------------------------------------------------------------
// Event wiring
// ---------------------------------------------------------------------------
function navigate(direction) {
  const index = PANEL_ORDER.indexOf(selectedStep);
  const next = Math.max(0, Math.min(PANEL_ORDER.length - 1, index + (direction === "next" ? 1 : -1)));
  selectedStep = PANEL_ORDER[next];
  userNavigated = true;
  if (lastState) render(lastState);
}

document.addEventListener("click", (event) => {
  const copyBtn = event.target.closest("[data-copy]");
  if (copyBtn) {
    copyText(copyBtn.dataset.copy || "");
    return;
  }
  const stepBtn = event.target.closest(".step-btn");
  if (stepBtn) {
    selectedStep = stepBtn.dataset.step;
    userNavigated = true;
    if (lastState) render(lastState);
    return;
  }
  const navBtn = event.target.closest("[data-nav]");
  if (navBtn) {
    navigate(navBtn.dataset.nav);
    return;
  }
  const fixBtn = event.target.closest("[data-preflight-action]");
  if (fixBtn) {
    requestPreflightFix(
      fixBtn.dataset.preflightAction,
      fixBtn.dataset.busid || null,
      fixBtn.dataset.elevated === "1"
    );
  }
});

$("confirmOk").addEventListener("click", () => closeConfirm(true));
$("confirmCancel").addEventListener("click", () => closeConfirm(false));
$("confirmModal").addEventListener("click", (event) => {
  if (event.target.matches("[data-modal-cancel]")) closeConfirm(false);
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !$("confirmModal").hidden) closeConfirm(false);
});

$("errorClose").addEventListener("click", () => {
  dismissedError = currentError(lastState);
  actionError = "";
  connectionError = "";
  updateErrorBanner(lastState);
});
$("refreshBtn").addEventListener("click", refresh);
$("diagBtn").addEventListener("click", exportDiagnostics);
$("btnConnectCheck").addEventListener("click", connectCheck);
$("btnPreflightRefresh").addEventListener("click", refreshPreflight);
$("btnScan").addEventListener("click", scanDevice);
$("hackBtn").addEventListener("click", requestHacktivate);
$("btnJailbreakRefresh").addEventListener("click", refreshJailbreak);
$("ipaInstallBtn").addEventListener("click", requestInstallIpa);
$("ipaCleanupBtn").addEventListener("click", cleanupIpa);
$("mockBtn").addEventListener("click", applyMock);
$("ipaInput").addEventListener("change", (event) => {
  const file = event.target.files && event.target.files[0];
  if (file) uploadIpa(file);
});

const dropzone = $("ipaDrop");
["dragenter", "dragover"].forEach((evt) =>
  dropzone.addEventListener(evt, (event) => {
    event.preventDefault();
    dropzone.classList.add("dragover");
  })
);
["dragleave", "drop"].forEach((evt) =>
  dropzone.addEventListener(evt, (event) => {
    event.preventDefault();
    dropzone.classList.remove("dragover");
  })
);
dropzone.addEventListener("drop", (event) => {
  const file = event.dataTransfer && event.dataTransfer.files && event.dataTransfer.files[0];
  if (file) uploadIpa(file);
});

// ---------------------------------------------------------------------------
// Boot
// ---------------------------------------------------------------------------
async function initialCheck() {
  if (pendingAction) return;
  clearErrors();
  pendingAction = "connect";
  updateBusyIndicator();
  if (lastState) render(lastState);
  try {
    await apiPost("/api/scan", {});
    const state = await apiPost("/api/preflight/refresh", {});
    connectionError = "";
    userNavigated = false;
    render(state);
  } catch (err) {
    // Silent on startup: the regular poll will surface connection errors.
  } finally {
    pendingAction = "";
    updateBusyIndicator();
    if (lastState) render(lastState);
  }
}

(async function init() {
  await refresh();
  window.setInterval(refresh, 1500);
  if (lastState) {
    window.setTimeout(initialCheck, 60);
  } else {
    const waitForServer = window.setInterval(() => {
      if (lastState) {
        window.clearInterval(waitForServer);
        initialCheck();
      }
    }, 400);
  }
})();
