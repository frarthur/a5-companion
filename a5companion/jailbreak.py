"""Jailbreak assistant: component detection parsing and French guidance.

The A5 jailbreak itself (Carbon through Safari, or sideloaded IPA jailbreaks)
cannot be automated from the host.  This module detects what is installed on a
jailbroken device and builds accurate, copy-pasteable guidance.  Nothing here
claims to perform the jailbreak or to install Cydia packages automatically.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional

from a5companion.models import ActivationState, DeviceMode, DeviceSnapshot

CARBON_URL = "http://carbon.sep.lol"
IOCOSTE_REPO_URL = "https://lukezgd.github.io/repo"
IOCOSTE_PACKAGE = "com.staturnz.iocaste"
APPSYNC_PACKAGE = "ai.akemi.appsyncunified"
SSH_DEFAULT_PASSWORD = "alpine"

# Package identifiers used by dpkg status parsing (iOS 9 Cydia packages).
DPKG_PACKAGES = {
    "iocaste": (IOCOSTE_PACKAGE,),
    "appsync": (APPSYNC_PACKAGE, "com.myrepospace.akemi.appsyncunified", "ai.akemi.appsyncunified"),
    "openssh": ("openssh", "openssh-server"),
    "filza": ("com.tigisoftware.filza", "com.tigisoftware.filza64bit"),
}

COMPONENT_CATALOG: List[Dict[str, str]] = [
    {
        "id": "cydia",
        "label": "Cydia",
        "help": "Gestionnaire de paquets : signe généralement un jailbreak actif.",
    },
    {
        "id": "ssh",
        "label": "OpenSSH (port 22)",
        "help": "Bannière SSH joignable via usbmux ou Wi-Fi (root / alpine par défaut).",
    },
    {
        "id": "afc2",
        "label": "AFC2 (com.apple.afc2)",
        "help": "Accès fichiers root, utilisé pour transférer les IPA vers /var/mobile/Documents.",
    },
    {
        "id": "iocaste",
        "label": "iocaste untether",
        "help": "Untether iOS 9.3.5/9.3.6 (paquet com.staturnz.iocaste, repo LukeZGD).",
    },
    {
        "id": "appsync",
        "label": "AppSync Unified",
        "help": "Autorise l'installation d'IPA non signés (ai.akemi.appsyncunified).",
    },
    {
        "id": "openssh",
        "label": "Paquet OpenSSH",
        "help": "Paquet openssh installé via Cydia.",
    },
    {
        "id": "filza",
        "label": "Filza",
        "help": "Gestionnaire de fichiers sur l'appareil (com.tigisoftware.filza).",
    },
    {
        "id": "ipainstaller",
        "label": "ipainstaller",
        "help": "Installation d'IPA en ligne de commande via SSH.",
    },
    {
        "id": "sileo",
        "label": "Sileo / Zebra",
        "help": "Gestionnaire de paquets alternatif (facultatif).",
    },
]


def parse_dpkg_status(text: str) -> Dict[str, Dict[str, str]]:
    """Parse an iOS/Linux dpkg status file into {package: fields}."""
    packages: Dict[str, Dict[str, str]] = {}
    current: Dict[str, str] = {}
    last_key: Optional[str] = None
    for raw in (text or "").splitlines():
        line = raw.rstrip("\r")
        if not line.strip():
            if current:
                name = current.get("Package")
                if name:
                    packages[name] = current
                current = {}
                last_key = None
            continue
        if line[:1] in (" ", "\t") and last_key:
            current[last_key] = current.get(last_key, "") + "\n" + line.strip()
            continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        last_key = key.strip()
        current[last_key] = value.strip()
    if current:
        name = current.get("Package")
        if name:
            packages[name] = current
    return packages


def installed_package_names(dpkg_text: str) -> List[str]:
    """Return packages whose dpkg Status is ``install ok installed``."""
    result: List[str] = []
    for name, fields in parse_dpkg_status(dpkg_text).items():
        status = str(fields.get("Status", "")).lower()
        if not status or "installed" in status:
            result.append(name)
    return sorted(result)


def package_presence(dpkg_packages: Iterable[str]) -> Dict[str, bool]:
    names = {str(p).strip().lower() for p in dpkg_packages if str(p).strip()}
    return {
        component: any(pkg.lower() in names for pkg in candidates)
        for component, candidates in DPKG_PACKAGES.items()
    }


def _is_activated(snapshot: DeviceSnapshot) -> bool:
    return str(snapshot.activation_state).lower() == ActivationState.ACTIVATED.value.lower()


def build_jailbreak_state(snapshot: DeviceSnapshot, notes: Optional[List[str]] = None) -> Dict[str, Any]:
    """Build the public jailbreak assistant view for the current snapshot."""
    connected = bool(snapshot.connected)
    target = bool(snapshot.is_target_model)
    normal = snapshot.mode == DeviceMode.NORMAL.value
    activated = _is_activated(snapshot)
    jailbroken = bool(snapshot.jailbroken)
    raw_components = dict(getattr(snapshot, "components", {}) or {})

    if not connected:
        phase = "disconnected"
    elif not target:
        phase = "unsupported"
    elif not normal:
        phase = "wrong_mode"
    elif not activated:
        phase = "locked"
    elif jailbroken:
        phase = "jailbroken"
    else:
        phase = "ready"

    components: List[Dict[str, Any]] = []
    for spec in COMPONENT_CATALOG:
        cid = spec["id"]
        if cid in raw_components:
            installed: Optional[bool] = bool(raw_components[cid])
            state = "installed" if installed else "absent"
            detail = "Détecté sur l'appareil." if installed else "Non détecté."
        elif activated and jailbroken:
            installed = False
            state = "absent"
            detail = "Non détecté."
        elif activated:
            installed = False
            state = "absent"
            detail = "Non détecté (jailbreak inactif ou composant absent)."
        else:
            installed = None
            state = "unknown"
            detail = "Vérification disponible après activation locale."
        components.append({
            "id": cid,
            "label": spec["label"],
            "help": spec["help"],
            "installed": installed,
            "state": state,
            "detail": detail,
        })

    steps: List[Dict[str, Any]] = [
        {
            "id": "carbon",
            "number": 1,
            "title": "Jailbreak initial avec Carbon (Safari)",
            "status": "done" if jailbroken else ("available" if phase == "ready" else "blocked"),
            "body": (
                "Sur l'écran d'accueil local de l'appareil (après hacktivation), ouvrez Safari et "
                "rendez-vous sur l'URL Carbon. Appuyez sur « Run » puis attendez l'installation de Cydia. "
                "Les échecs ou rechargements sont normaux : réessayez plusieurs fois. Carbon est un outil "
                "tiers non audité ici ; n'ouvrez l'URL que sur un appareil que vous possédez."
            ),
            "url": CARBON_URL,
            "commands": [],
        },
        {
            "id": "verify",
            "number": 2,
            "title": "Vérifier le jailbreak",
            "status": "done" if jailbroken else "blocked",
            "body": (
                "Lancez « Revérifier » ci-dessous : l'outil teste la présence de Cydia, la bannière "
                "SSH (port 22), AFC2 et les paquets dpkg (iocaste, AppSync Unified, OpenSSH, Filza, "
                "ipainstaller). Si Cydia est visible mais que SSH/AFC2 sont absents, le jailbreak "
                "n'est pas actif : relancez Carbon."
            ),
            "url": "",
            "commands": [],
        },
        {
            "id": "iocaste",
            "number": 3,
            "title": "Installer l'untether iocaste (recommandé)",
            "status": (
                "done"
                if raw_components.get("iocaste")
                else ("available" if phase in ("ready", "jailbroken") else "blocked")
            ),
            "body": (
                "Dans Cydia : Sources → Ajouter le dépôt LukeZGD, puis recherchez « iocaste untether » "
                "(paquet com.staturnz.iocaste, iOS 9.3.5/9.3.6 32-bit) et installez-le. "
                "Sans untether, le jailbreak Carbon est semi-untethered : chaque redémarrage peut "
                "nécessiter de relancer Carbon. Après un reboot de hacktivation, vérifiez SSH/AFC2 "
                "puis réinstallez l'untether si nécessaire."
            ),
            "url": IOCOSTE_REPO_URL,
            "commands": [
                {
                    "title": "Vérifier le paquet via SSH (après installation)",
                    "command": "dpkg -l | grep -i iocaste",
                    "note": "Exécuter dans une session SSH root sur l'appareil.",
                }
            ],
        },
        {
            "id": "tools",
            "number": 4,
            "title": "Installer les outils utiles (Cydia)",
            "status": "available" if phase in ("ready", "jailbroken") else "blocked",
            "body": (
                "Dans Cydia, installez : AppSync Unified (ai.akemi.appsyncunified) pour les IPA non "
                "signés, OpenSSH (openssh) pour l'accès root, Filza pour parcourir les fichiers, et "
                "ipainstaller si vous voulez installer les IPA en ligne de commande. "
                "Ces installations se font sur l'appareil : l'outil ne les exécute pas automatiquement."
            ),
            "url": "",
            "commands": [
                {
                    "title": "Rediriger le port SSH de l'appareil vers le PC (WSL)",
                    "command": "PYTHONPATH=. .venv/bin/python -m pymobiledevice3 usbmux forward 2222 22",
                    "note": "Laisser cette commande ouverte dans un terminal WSL.",
                },
                {
                    "title": "Se connecter en SSH via USB",
                    "command": "ssh -p 2222 root@127.0.0.1",
                    "note": f"Mot de passe par défaut : {SSH_DEFAULT_PASSWORD} (à changer).",
                },
                {
                    "title": "Vérifier les paquets installés",
                    "command": "dpkg -l | grep -Ei 'iocaste|appsync|openssh|filza'",
                    "note": "Confirme la présence des paquets après installation.",
                },
            ],
        },
        {
            "id": "untether-note",
            "number": 5,
            "title": "Après un redémarrage",
            "status": "available" if phase in ("ready", "jailbroken") else "blocked",
            "body": (
                "Avec iocaste untether actif, Cydia et SSH reviennent normalement après redémarrage. "
                "Sans untether, relancez Carbon via Safari. Si un reboot de hacktivation coupe le "
                "jailbreak, refaites Carbon puis réinstallez iocaste, AppSync Unified, Filza et OpenSSH."
            ),
            "url": "",
            "commands": [],
        },
    ]

    alternatives = [
        {
            "name": "Phoenix v6",
            "detail": "IPA sideloadée (iOS 9.3.5–9.3.6, 32-bit) ; certificat Apple ID requis.",
        },
        {
            "name": "EverPwnage",
            "detail": "IPA sideloadée ; peut installer l'untether iocaste pour 9.3.5/9.3.6.",
        },
        {
            "name": "p0laris / openpwnage / kok3shi9 / Blizzard",
            "detail": "IPA sideloadées (certificat Apple ID) ; alternatives à Carbon.",
        },
    ]

    ssh_forward_command = (
        "PYTHONPATH=. .venv/bin/python -m pymobiledevice3 usbmux forward 2222 22"
    )
    ssh_command = "ssh -p 2222 root@127.0.0.1"
    ipainstaller_command = "ipainstaller /var/mobile/Documents/<app>.ipa"

    return {
        "phase": phase,
        "activated": activated,
        "jailbroken": jailbroken,
        "components": components,
        "steps": steps,
        "alternatives": alternatives,
        "commands": [
            {"id": "ssh_forward", "title": "Tunnel SSH USB", "command": ssh_forward_command,
             "note": "À laisser ouvert dans un terminal WSL."},
            {"id": "ssh", "title": "SSH root", "command": ssh_command,
             "note": f"Mot de passe par défaut : {SSH_DEFAULT_PASSWORD}."},
            {"id": "ipainstaller", "title": "Installer un IPA (SSH)",
             "command": ipainstaller_command, "note": "Remplacer <app>.ipa par le fichier déposé."},
        ],
        "notes": list(notes or [
            "Le jailbreak est une action manuelle sur l'appareil (Carbon/Safari ou IPA).",
            "L'outil détecte les composants et fournit les commandes, sans automatiser Cydia.",
            "Un jailbreak semi-untethered peut être perdu après les redémarrages de hacktivation.",
        ]),
    }
