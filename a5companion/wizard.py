"""Guided wizard state, validation checks and hacktivation progress.

All labels and guidance here are user-facing French strings; identifiers and
code comments stay in English.  Pure functions: no device or network access.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

from a5companion.models import ActivationState, DeviceMode, TARGET_CPID, TARGET_IOS, TARGET_MODELS

WIZARD_STEP_IDS = ("connect", "preflight", "scan", "hacktivate", "jailbreak", "ipa")

STATUS_LABELS = {
    "done": "Terminé",
    "todo": "À faire",
    "active": "En cours",
    "warning": "Attention",
    "blocked": "Bloqué",
    "unsupported": "Non pris en charge",
}

PROGRESS_STAGES: Sequence[Dict[str, str]] = (
    {"id": "prepare", "label": "Préparation du payload", "detail": "Session lockdownd, template MobileGestalt"},
    {"id": "write", "label": "Écriture AFC + redémarrage", "detail": "Payloads écrits par blocs de 32 Kio, premier reboot"},
    {"id": "hactivate", "label": "Reconnexion + ShouldHactivate", "detail": "Vérification de ShouldHactivate=true"},
    {"id": "reboot2", "label": "Second redémarrage", "detail": "Redémarrage vers l'état activé"},
    {"id": "activated", "label": "Activation locale confirmée", "detail": "ActivationState=Activated"},
)


def _is_activated(snapshot: Mapping[str, Any]) -> bool:
    return str(snapshot.get("activation_state", "")).lower() == ActivationState.ACTIVATED.value.lower()


def _is_target(snapshot: Mapping[str, Any]) -> bool:
    try:
        cpid = int(snapshot.get("cpid") or 0)
    except (TypeError, ValueError):
        cpid = 0
    return cpid == TARGET_CPID or str(snapshot.get("product_type") or "") in TARGET_MODELS


def _ios_supported(snapshot: Mapping[str, Any]) -> bool:
    return str(snapshot.get("product_version") or "") in TARGET_IOS


def _is_normal(snapshot: Mapping[str, Any]) -> bool:
    return str(snapshot.get("mode") or "") == DeviceMode.NORMAL.value


def _messages(logs: Optional[Sequence[Any]]) -> List[tuple[str, str]]:
    entries: List[tuple[str, str]] = []
    for entry in logs or []:
        if isinstance(entry, Mapping):
            entries.append((str(entry.get("level", "info")).lower(), str(entry.get("message", ""))))
        else:
            entries.append(("info", str(entry)))
    return entries


def hacktivation_progress(logs: Optional[Sequence[Any]], snapshot: Any = None) -> Dict[str, Any]:
    """Derive a 5-stage progress timeline from logs and the current snapshot."""
    activated = False
    if isinstance(snapshot, Mapping):
        activated = str(snapshot.get("activation_state", "")).lower() == "activated"
    elif snapshot is not None:
        activated = str(getattr(snapshot, "activation_state", "")).lower() == "activated"

    entries = _messages(logs)
    start_idx: Optional[int] = None
    for index, (_level, message) in enumerate(entries):
        low = message.lower()
        if (
            "local hacktivation requested" in low
            or "starting local hacktivation" in low
            or "hacktivation locale demand" in low
        ):
            start_idx = index

    def build_states(states: List[str], failed: bool = False) -> List[Dict[str, Any]]:
        stages: List[Dict[str, Any]] = []
        marked_error = False
        for spec, state in zip(PROGRESS_STAGES, states):
            if failed and state != "done" and not marked_error:
                state = "error"
                marked_error = True
            stages.append(
                {
                    "id": spec["id"],
                    "label": spec["label"],
                    "detail": spec["detail"],
                    "state": state,
                }
            )
        return stages

    if start_idx is None:
        if activated:
            return {
                "started": False,
                "failed": False,
                "done": True,
                "percent": 100,
                "stages": build_states(["done"] * len(PROGRESS_STAGES)),
            }
        return {
            "started": False,
            "failed": False,
            "done": False,
            "percent": 0,
            "stages": build_states(["pending"] * len(PROGRESS_STAGES)),
        }

    recent = entries[start_idx:]
    low_messages = [message.lower() for _level, message in recent]

    def has(fragment: str) -> bool:
        return any(fragment in message for message in low_messages)

    failed = any(
        level == "error" or "hacktivation failed" in message
        for level, message in recent
    ) and not activated

    done1 = (
        has("using built-in mobilegestalt")
        or has("building mobilegestalt")
        or has("pushing payload via afc")
        or has("writing downloads")
        or has("writing payload files")
        or has("wrote downloads")
        or has("mobilegestalt template")
    )
    done2 = (
        has("wrote downloads/patched.plist")
        or has("device reconnected")
        or has("waiting for device to reconnect")
        or any(
            message.startswith("rebooting device") or message.startswith("rebooting...")
            for message in low_messages
        )
        or has("local hacktivation completed")
        or has("shouldhactivate=true")
    )
    done3 = has("shouldhactivate=true")
    done5 = (
        activated
        or has("local hacktivation completed")
        or has("activationstate=activated")
        or has("activated!")
    )
    done4 = has("waiting for activation") or done5

    flags = [done1, done2, done3, done4, done5]
    # A later milestone implies earlier ones.
    for index in range(len(flags) - 1, 0, -1):
        if flags[index]:
            flags[index - 1] = True

    states: List[str] = []
    previous_done = True
    for flag in flags:
        if flag:
            states.append("done")
        elif previous_done and not failed:
            states.append("active")
        else:
            states.append("pending")
        previous_done = previous_done and flag

    done_count = sum(1 for flag in flags if flag)
    return {
        "started": True,
        "failed": bool(failed and done_count < len(flags)),
        "done": bool(done5),
        "percent": round(done_count / len(flags) * 100),
        "stages": build_states(states, failed=failed and done_count < len(flags)),
    }


def build_validation_checks(state: Mapping[str, Any]) -> List[Dict[str, Any]]:
    snapshot = state.get("snapshot") or {}
    connected = bool(snapshot.get("connected"))
    target = _is_target(snapshot)
    ios_ok = _ios_supported(snapshot)
    normal = _is_normal(snapshot)
    activated = _is_activated(snapshot)
    try:
        cpid = int(snapshot.get("cpid") or 0)
    except (TypeError, ValueError):
        cpid = 0
    model = str(snapshot.get("product_type") or "")
    version = str(snapshot.get("product_version") or "")
    build = str(snapshot.get("build_version") or "")

    return [
        {
            "id": "connected",
            "label": "Appareil visible via usbmux",
            "ok": connected,
            "detail": model if connected else "Aucun appareil détecté",
        },
        {
            "id": "cpid",
            "label": "Cible A5 S5L8942 (CPID 0x8942)",
            "ok": connected and target,
            "detail": f"CPID 0x{cpid:04X}" if cpid else "CPID non détecté",
        },
        {
            "id": "ios",
            "label": "iOS 9.3.5 ou 9.3.6",
            "ok": connected and ios_ok,
            "detail": f"iOS {version} ({build})" if version else "Version non détectée",
        },
        {
            "id": "mode",
            "label": "Mode normal (iOS démarré)",
            "ok": connected and normal,
            "detail": str(snapshot.get("mode") or "unknown") if connected else "—",
        },
        {
            "id": "activation",
            "label": "État d'activation",
            "ok": connected and activated,
            "detail": (
                "Activated" if activated else str(snapshot.get("activation_state") or "Unknown")
            ),
        },
        {
            "id": "mode_ecriture",
            "label": "Écriture autorisée (--allow-write)",
            "ok": bool(state.get("allow_write")),
            "detail": "activée" if state.get("allow_write") else "lecture seule",
        },
    ]


def hacktivation_guard(state: Mapping[str, Any]) -> Dict[str, Any]:
    """Return whether the hacktivation action is currently allowed and why."""
    snapshot = state.get("snapshot") or {}
    if not state.get("allow_write"):
        return {
            "ok": False,
            "reason": "Lecture seule : relancez avec --allow-write (ou le lanceur Windows) pour activer l'écriture.",
        }
    if state.get("busy"):
        return {"ok": False, "reason": "Une opération est déjà en cours sur l'appareil."}
    if not snapshot.get("connected"):
        return {"ok": False, "reason": "Aucun appareil détecté : branchez-le puis relancez un scan."}
    if not _is_target(snapshot):
        return {
            "ok": False,
            "reason": f"Appareil non pris en charge ({snapshot.get('product_type') or 'inconnu'}, CPID 0x{int(snapshot.get('cpid') or 0):04X}) : cible A5 0x8942 uniquement.",
        }
    if not _is_normal(snapshot):
        return {"ok": False, "reason": "L'appareil doit être en mode normal (iOS démarré), pas en DFU/Récupération."}
    if not _ios_supported(snapshot):
        return {
            "ok": False,
            "reason": f"iOS {snapshot.get('product_version') or '?'} hors plage testée (9.3.5 / 9.3.6).",
        }
    if _is_activated(snapshot):
        return {"ok": False, "reason": "L'appareil est déjà activé localement : aucune action nécessaire."}
    return {"ok": True, "reason": "Prêt : confirmation explicite requise avant écriture et redémarrages."}


def _step(
    step_id: str,
    number: int,
    title: str,
    subtitle: str,
    status: str,
    summary: str,
    bullets: Optional[List[str]] = None,
) -> Dict[str, Any]:
    return {
        "id": step_id,
        "number": number,
        "title": title,
        "subtitle": subtitle,
        "status": status,
        "status_label": STATUS_LABELS.get(status, status),
        "summary": summary,
        "bullets": list(bullets or []),
    }


def build_wizard(state: Mapping[str, Any]) -> Dict[str, Any]:
    """Build the 6-step guided wizard view from controller public state."""
    snapshot = state.get("snapshot") or {}
    preflight = state.get("preflight") or None
    jailbreak = state.get("jailbreak") or {}
    progress = state.get("progress") or {}
    last_install = state.get("last_install") or None
    ipa_state = state.get("ipa") or None
    is_mock = state.get("backend") == "mock"

    connected = bool(snapshot.get("connected"))
    target = _is_target(snapshot)
    normal = _is_normal(snapshot)
    ios_ok = _ios_supported(snapshot)
    activated = _is_activated(snapshot)
    jailbroken = bool(snapshot.get("jailbroken"))
    allow_write = bool(state.get("allow_write"))
    busy = bool(state.get("busy"))
    guard = hacktivation_guard(state)

    steps: List[Dict[str, Any]] = []

    # 1. Connect
    if connected and target and normal:
        connect_status = "done"
        connect_summary = f"{snapshot.get('product_type') or 'Appareil A5'} détecté en mode normal."
    elif connected and not target:
        connect_status = "unsupported"
        connect_summary = "Un appareil est connecté mais ce n'est pas une cible A5."
    elif connected and not normal:
        connect_status = "blocked"
        connect_summary = f"Appareil détecté en mode {snapshot.get('mode') or 'inconnu'} (mode normal requis)."
    else:
        connect_status = "blocked"
        connect_summary = "Aucun appareil détecté pour le moment."
    steps.append(_step(
        "connect", 1,
        "Brancher l'appareil",
        "USB + Wi-Fi",
        connect_status,
        connect_summary,
        [
            "Câble USB de données direct (évitez les hubs), appareil allumé sur l'écran Hello ou l'accueil.",
            "Wi-Fi actif sur l'appareil ET sur le PC (nécessaire au flux itunesstored).",
            "Si l'appareil affiche « Faire confiance à cet ordinateur ? », acceptez sur l'appareil.",
        ],
    ))

    # 2. Preflight
    if preflight is None:
        preflight_status = "warning" if is_mock else "todo"
        preflight_summary = (
            "Mode démo (mock) : pré-vol disponible pour information."
            if is_mock
            else "Pré-vol non lancé : clôturez cette étape pour vérifier usbipd, usbmuxd et les conflits."
        )
    elif is_mock:
        preflight_status = "done" if preflight.get("ok") else "warning"
        preflight_summary = "Mode démo (mock) : pré-vol informatif, aucune écriture réelle."
    elif preflight.get("ok") and not preflight.get("has_warnings"):
        preflight_status = "done"
        preflight_summary = "Transport Windows/WSL prêt (usbipd, usbmuxd, USB, backend)."
    elif preflight.get("ok"):
        preflight_status = "warning"
        preflight_summary = "Prêt avec avertissements : consultez les points signalés."
    else:
        preflight_status = "blocked"
        preflight_summary = (
            f"{preflight.get('failures', 0)} contrôle(s) bloquant(s) : corrigez le transport USB/WSL."
        )
    steps.append(_step(
        "preflight", 2,
        "Pré-vol automatique",
        "usbipd · usbmuxd · conflits",
        preflight_status,
        preflight_summary,
        [
            "Détecte l'état de usbipd, l'appareil Apple (05ac), le service Apple Mobile Device et le socket usbmuxd.",
            "Les actions autorisées (redémarrer usbipd, arrêter Apple Mobile Device, attacher) demandent une confirmation.",
        ],
    ))

    # 3. Scan / validation
    if not connected:
        scan_status = "blocked"
        scan_summary = "En attente d'un appareil connecté."
    elif not target:
        scan_status = "unsupported"
        scan_summary = (
            f"Appareil {snapshot.get('product_type') or 'inconnu'} "
            f"(CPID 0x{int(snapshot.get('cpid') or 0):04X}) non pris en charge."
        )
    elif not normal:
        scan_status = "blocked"
        scan_summary = "L'appareil doit démarrer iOS en mode normal."
    elif not ios_ok:
        scan_status = "unsupported"
        scan_summary = f"iOS {snapshot.get('product_version') or '?'} hors plage testée (9.3.5 / 9.3.6)."
    else:
        scan_status = "done"
        scan_summary = (
            f"{snapshot.get('product_type')} · iOS {snapshot.get('product_version')} "
            f"({snapshot.get('build_version') or '?'}) · CPID 0x{int(snapshot.get('cpid') or 0):04X} · "
            f"{snapshot.get('activation_state')}."
        )
    steps.append(_step(
        "scan", 3,
        "Scan & validation",
        "CPID 0x8942 · iOS 9.3.5/9.3.6",
        scan_status,
        scan_summary,
        [
            "Vérifie le CPID 0x8942, la version iOS, le mode normal et l'état d'activation.",
            "Aucun identifiant sensible n'est affiché (ni UDID, ni ECID, ni numéro de série).",
        ],
    ))

    # 4. Hacktivation
    if not connected or not target or not normal or not ios_ok:
        hack_status = "blocked"
        hack_summary = "Conditions préalables non remplies : voir Connexion et Scan."
    elif activated:
        hack_status = "done"
        hack_summary = "Appareil activé localement (ActivationState=Activated)."
    elif not allow_write:
        hack_status = "blocked"
        hack_summary = "Lecture seule : l'hacktivation locale est désactivée."
    elif busy or (progress.get("started") and not progress.get("done") and not progress.get("failed")):
        hack_status = "active"
        hack_summary = "Hacktivation locale en cours (payload, redémarrages, vérifications)…"
    elif progress.get("started") and progress.get("failed"):
        hack_status = "blocked"
        hack_summary = "La dernière tentative a échoué : consultez le journal (Wi-Fi, transport USB)."
    else:
        hack_status = "todo"
        hack_summary = "Prêt : écriture du payload itunesstored/MobileGestalt et deux redémarrages."
    steps.append(_step(
        "hacktivate", 4,
        "Hacktivation locale",
        "ShouldHactivate → Activated",
        hack_status,
        hack_summary,
        [
            "Écrit downloads.28.sqlitedb et patched.plist via AFC (blocs de 32 Kio), puis redémarre deux fois.",
            "Local uniquement : ne retire pas le verrou iCloud/Apple côté serveur et ne détache pas le compte Apple.",
            "Une confirmation explicite est demandée avant toute écriture ; suivez les 5 étapes de progression.",
        ],
    ))

    # 5. Jailbreak assistant
    if not activated:
        jb_status = "blocked"
        jb_summary = "Terminez d'abord l'hacktivation locale pour obtenir un écran d'accueil."
    elif jailbroken:
        jb_status = "done"
        installed = [
            c.get("label")
            for c in (jailbreak.get("components") or [])
            if c.get("installed")
        ]
        extra = f" Composants détectés : {', '.join(installed)}." if installed else ""
        jb_summary = "Jailbreak actif détecté (Cydia/SSH/AFC2)." + extra
    else:
        jb_status = "todo"
        jb_summary = "Jailbreak manuel : Carbon via Safari, puis iocaste untether et outils Cydia."
    steps.append(_step(
        "jailbreak", 5,
        "Assistant jailbreak",
        "Carbon · iocaste · Cydia",
        jb_status,
        jb_summary,
        [
            "Carbon s'ouvre dans Safari sur l'appareil (http://carbon.sep.lol) ; aucune automatisation hôte.",
            "Détection automatique de Cydia, SSH, AFC2 et des paquets ; commandes copiables fournies.",
        ],
    ))

    # 6. IPA installer
    ipa_valid = bool((ipa_state or {}).get("validation", {}).get("valid"))
    if not activated:
        ipa_status = "blocked"
        ipa_summary = "Disponible après activation locale."
    elif last_install and last_install.get("ok"):
        ipa_status = "done"
        ipa_summary = last_install.get("message") or "IPA transféré sur l'appareil."
    elif ipa_valid:
        ipa_status = "todo"
        ipa_summary = "IPA validé : prêt à transférer vers l'appareil."
    else:
        ipa_status = "todo"
        ipa_summary = "Déposez un IPA 32-bit compatible iOS 9 pour vérifier et l'installer."
    steps.append(_step(
        "ipa", 6,
        "Installer un IPA",
        "Validation 32-bit · AFC2 · ipainstaller",
        ipa_status,
        ipa_summary,
        [
            "Validation locale : tranche 32-bit ARM (armv7/armv7s/armv6), MinimumOSVersion ≤ 9.3.6.",
            "Transfert vers /var/mobile/Documents (AFC2) puis installation optionnelle via ipainstaller (SSH).",
        ],
    ))

    # Determine the recommended step.
    by_id = {step["id"]: step for step in steps}
    if not is_mock and by_id["preflight"]["status"] in ("blocked", "todo"):
        current = "preflight"
    elif by_id["connect"]["status"] != "done":
        current = "connect"
    elif by_id["scan"]["status"] != "done":
        current = "scan"
    elif by_id["hacktivate"]["status"] != "done":
        current = "hacktivate"
    elif by_id["jailbreak"]["status"] != "done":
        current = "jailbreak"
    else:
        current = "ipa"

    done_count = sum(1 for step in steps if step["status"] == "done")
    total = len(steps)
    return {
        "steps": steps,
        "current_step": current,
        "done_count": done_count,
        "total": total,
        "percent": round(done_count / total * 100) if total else 0,
        "is_mock": is_mock,
        "validation_checks": build_validation_checks(state),
        "can_hacktivate": bool(guard["ok"]),
        "hacktivate_reason": guard["reason"],
        "ready_for_ipa": bool(activated and allow_write and not busy),
        "jailbroken": jailbroken,
    }


def public_notes() -> List[str]:
    return [
        "Hacktivation locale : ne retire pas le verrou iCloud/Apple côté serveur et ne détache pas le compte Apple.",
        "Aucun checkm8 A5 n'est exécuté depuis WSL/Windows ; un handoff matériel externe Pico/RP2040 reste nécessaire.",
        "Le jailbreak (Carbon/Safari ou IPA) est manuel sur l'appareil ; l'outil détecte et guide, sans automatiser Cydia.",
        "Écritures désactivées par défaut en CLI : --allow-write (ou le lanceur Windows) est requis, avec confirmation dans l'interface.",
    ]
