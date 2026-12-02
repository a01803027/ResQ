#!/usr/bin/env bash
set -eo pipefail
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
cd "$ROOT"
source scripts/environment.sh
exec 8>"$ROOT/.resq-local/install.lock"
flock -sn 8 || { echo 'La instalación está en curso. Espera a que termine.' >&2; exit 1; }
if [[ ! -x .venv/bin/python || ! -f ros2_ws/install/local_setup.bash || ! -f kauil_interface/node_modules/vite/bin/vite.js ]]; then
    echo 'Faltan componentes locales. Ejecuta ./install.sh.' >&2
    exit 1
fi
source .venv/bin/activate
source ros2_ws/install/local_setup.bash
if [[ -z ${RESQ_DEVICE:-} && -s .venv/hazmat-device ]]; then
    read -r RESQ_DEVICE < .venv/hazmat-device
    export RESQ_DEVICE
fi
exec .venv/bin/python -u scripts/start.py "$@"
