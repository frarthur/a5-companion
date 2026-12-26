#!/usr/bin/env bash
# Lance A5 Companion depuis WSL.
# Par défaut : backend mock, scénario locked_ipod, lecture seule, http://127.0.0.1:8765.
# Aucune dépendance n'est installée automatiquement.
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd -- "$SCRIPT_DIR/.." && pwd)"

if [[ -n "${A5_PYTHON:-}" ]]; then
  PYTHON_BIN="$A5_PYTHON"
elif [[ -x "$ROOT_DIR/.venv/bin/python" ]]; then
  PYTHON_BIN="$ROOT_DIR/.venv/bin/python"
else
  PYTHON_BIN="python3"
fi
BACKEND="${A5_BACKEND:-mock}"
SCENARIO="${A5_SCENARIO:-locked_ipod}"
HOST="${A5_HOST:-127.0.0.1}"
PORT="${A5_PORT:-8765}"
ALLOW_WRITE=0

case "${A5_ALLOW_WRITE:-0}" in
  1|true|TRUE|yes|YES|on|ON) ALLOW_WRITE=1 ;;
esac

usage() {
  cat <<'EOF'
Usage : scripts/run_wsl.sh [options]

Lance le serveur local A5 Companion depuis WSL.
Par défaut : backend mock, scénario locked_ipod, lecture seule, http://127.0.0.1:8765.

Options :
  --backend <mock|pymobiledevice3|auto|real>  Backend (défaut : mock ; real = alias de pymobiledevice3)
  --scenario <nom>                            Scénario mock (défaut : locked_ipod)
  --allow-write                               Autorise les écritures appareil (hacktivation locale)
  --host <adresse>                            Adresse d'écoute (défaut : 127.0.0.1)
  --port <port>                               Port d'écoute (défaut : 8765)
  -h, --help                                  Affiche cette aide

Variables d'environnement équivalentes :
  A5_BACKEND, A5_SCENARIO, A5_ALLOW_WRITE (1/true/yes), A5_HOST, A5_PORT, A5_PYTHON
Les options de ligne de commande remplacent les variables d'environnement.

Le script n'installe rien automatiquement. Pour le backend réel, installer
pymobiledevice3 manuellement : python3 -m pip install -r requirements.txt
EOF
}

need_value() {
  if [[ $# -lt 2 || -z "${2:-}" ]]; then
    echo "Erreur : l'option $1 attend une valeur." >&2
    exit 2
  fi
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --backend)
      need_value "$@"; BACKEND="$2"; shift 2 ;;
    --backend=*)
      BACKEND="${1#*=}"; shift ;;
    --scenario)
      need_value "$@"; SCENARIO="$2"; shift 2 ;;
    --scenario=*)
      SCENARIO="${1#*=}"; shift ;;
    --allow-write)
      ALLOW_WRITE=1; shift ;;
    --host)
      need_value "$@"; HOST="$2"; shift 2 ;;
    --host=*)
      HOST="${1#*=}"; shift ;;
    --port)
      need_value "$@"; PORT="$2"; shift 2 ;;
    --port=*)
      PORT="${1#*=}"; shift ;;
    -h|--help)
      usage; exit 0 ;;
    *)
      echo "Erreur : option inconnue '$1'. Utilisez --help." >&2
      exit 2 ;;
  esac
done

case "$BACKEND" in
  real) BACKEND="pymobiledevice3" ;;
  mock|pymobiledevice3|auto) ;;
  *)
    echo "Erreur : backend invalide '$BACKEND' (attendu : mock, pymobiledevice3, auto ou real)." >&2
    exit 2 ;;
esac

if ! [[ "$PORT" =~ ^[0-9]+$ ]] || (( PORT < 1 || PORT > 65535 )); then
  echo "Erreur : port invalide '$PORT'." >&2
  exit 2
fi

if [[ -z "$SCENARIO" ]]; then
  echo "Erreur : scénario vide." >&2
  exit 2
fi

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "Erreur : '$PYTHON_BIN' est introuvable. Installez Python 3.10+ (aucune installation automatique)." >&2
  exit 1
fi

if ! "$PYTHON_BIN" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
  echo "Erreur : Python 3.10+ requis (trouvé : $("$PYTHON_BIN" --version 2>&1))." >&2
  exit 1
fi

if [[ "$BACKEND" == "pymobiledevice3" || "$BACKEND" == "auto" ]]; then
  if ! "$PYTHON_BIN" -c 'import importlib.util, sys; sys.exit(0 if importlib.util.find_spec("pymobiledevice3") else 1)' >/dev/null 2>&1; then
    if [[ "$BACKEND" == "pymobiledevice3" ]]; then
      cat >&2 <<'EOF'
Erreur : le module pymobiledevice3 n'est pas installé pour ce Python.
Ce script n'installe rien automatiquement. Pour le backend réel, installez-le manuellement :
  python3 -m pip install -r requirements.txt
ou utilisez le mode mock : scripts/run_wsl.sh --backend mock
EOF
      exit 1
    else
      echo "[info] pymobiledevice3 absent : le backend auto basculera sur mock." >&2
    fi
  fi
fi

if [[ "$ALLOW_WRITE" -eq 1 ]]; then
  echo "[attention] Mode ÉCRITURE activé : l'hacktivation locale peut modifier l'appareil et le redémarrer."
  echo "[attention] Elle ne retire pas le verrou iCloud côté serveur Apple et n'exécute pas checkm8 sur l'hôte."
else
  echo "[info] Mode lecture seule : aucune écriture sur l'appareil (ajoutez --allow-write pour activer l'hacktivation locale)."
fi

if [[ "$BACKEND" == "mock" ]]; then
  echo "[info] Backend mock, scénario : $SCENARIO"
fi
echo "[info] Interface : http://$HOST:$PORT  (Ctrl+C pour arrêter)"

ARGS=(--backend "$BACKEND" --scenario "$SCENARIO" --host "$HOST" --port "$PORT")
if [[ "$ALLOW_WRITE" -eq 1 ]]; then
  ARGS+=(--allow-write)
fi

cd "$ROOT_DIR"
export PYTHONPATH="$ROOT_DIR${PYTHONPATH:+:$PYTHONPATH}"
# WSL usbmuxd listens on the local Unix socket, while pymobiledevice3's
# default auto-detection may try 127.0.0.1:27015 (remote/WSL helper).
export USBMUXD_SOCKET_ADDRESS="${USBMUXD_SOCKET_ADDRESS:-/var/run/usbmuxd}"
exec "$PYTHON_BIN" -m a5companion "${ARGS[@]}"
