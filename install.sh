#!/usr/bin/env bash
set -eo pipefail
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
cd "$ROOT"
mode=${RESQ_DEVICE:-auto}
case ${1:-} in
    --cpu) mode=cpu ;;
    --cuda) mode=cuda ;;
    --help|-h) echo 'Uso: ./install.sh [--cpu | --cuda]'; exit ;;
    '') ;;
    *) echo 'Uso: ./install.sh [--cpu | --cuda]' >&2; exit 2 ;;
esac
[[ $# -le 1 && $mode =~ ^(auto|cpu|cuda)$ ]] || exit 2
source /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 24.04 ]] || { echo 'Se requiere Ubuntu 24.04.' >&2; exit 1; }
source scripts/environment.sh
export PIP_DEFAULT_TIMEOUT=${PIP_DEFAULT_TIMEOUT:-90}
exec 8>"$ROOT/.resq-local/install.lock"
flock -n 8 || { echo 'El proyecto está en uso por start.sh u otra instalación.' >&2; exit 1; }
missing=()
for spec in 'git git' 'node Node.js' 'npm npm' 'colcon python3-colcon-common-extensions' 'fuser psmisc'; do
    read -r program package <<< "$spec"
    command -v "$program" >/dev/null || missing+=("$package")
done
if [[ ! -x /usr/bin/python3.12 ]]; then
    missing+=(python3.12)
else
    for spec in 'ensurepip python3.12-venv' 'colcon_core python3-colcon-common-extensions' \
        'rclpy ros-jazzy-rclpy' 'cv_bridge ros-jazzy-cv-bridge' 'geometry_msgs.msg ros-jazzy-geometry-msgs' \
        'sensor_msgs.msg ros-jazzy-sensor-msgs' 'std_msgs.msg ros-jazzy-std-msgs' 'lifecycle_msgs.srv ros-jazzy-lifecycle-msgs' \
        'ament_index_python ros-jazzy-ament-index-python' 'matplotlib python3-matplotlib' 'scipy python3-scipy'; do
        read -r module package <<< "$spec"
        /usr/bin/python3.12 -c "import $module" >/dev/null 2>&1 || missing+=("$package")
    done
fi
if (( ${#missing[@]} )); then
    echo "Dependencias del sistema pendientes: ${missing[*]}. Consulta README.md." >&2
    exit 1
fi
node -e 'const [m,n]=process.versions.node.split(".").map(Number); process.exit((m===20 && n>=19)||(m===22 && n>=12)||m>22 ? 0 : 1)' || {
    echo 'Vite requiere Node 20.19+ (serie 20) o 22.12+. Instala una versión compatible.' >&2; exit 1; }
if [[ ! -e .venv/pyvenv.cfg && ! -e .venv/bin/python ]]; then
    /usr/bin/python3.12 -m venv --system-site-packages .venv
fi
PY="$ROOT/.venv/bin/python"
"$PY" -c 'import sys,pip, pathlib; assert sys.version_info[:2]==(3,12) and pathlib.Path(sys.prefix)==pathlib.Path.cwd()/".venv" and "include-system-site-packages = true" in pathlib.Path(".venv/pyvenv.cfg").read_text()' || {
    echo 'Se requiere .venv local de Python 3.12 con pip y --system-site-packages (python3.12-venv).' >&2; exit 1; }
source .venv/bin/activate
mkdir -p "$YOLO_CONFIG_DIR" "$MPLCONFIGDIR"
flavor=cpu
if [[ $mode != cpu ]] && command -v nvidia-smi >/dev/null; then
    cap=$(nvidia-smi --query-gpu=compute_cap --format=csv,noheader 2>/dev/null | head -n1) || cap=''
    if [[ $cap =~ ^([0-9]+)\. ]]; then
        if (( BASH_REMATCH[1] >= 10 )); then flavor=cu128; else flavor=cu118; fi
    fi
fi
if [[ $mode == cuda && $flavor == cpu ]]; then echo 'No se detecta una GPU con controlador NVIDIA operativo.' >&2; exit 1; fi

install_python() {
    local flavor=$1
    local torch="torch==2.7.1+$flavor" vision="torchvision==0.22.1+$flavor"
    if [[ $flavor == cpu && $(uname -m) == aarch64 ]]; then
        # El wheel oficial ARM64 de torchvision 0.22.1 no lleva sufijo +cpu.
        vision="torchvision==0.22.1"
    fi
    local wheels="$XDG_CACHE_HOME/wheels/$flavor"
    mkdir -p "$wheels"
    if ! "$PY" -c 'from importlib.metadata import version; import sys; sys.exit(not all(version(s.split("==")[0])==s.split("==")[1] for s in sys.argv[1:]))' "$torch" "$vision" 2>/dev/null; then
        "$PY" -m pip download --only-binary=:all: --no-deps --dest "$wheels" \
            --index-url "https://download.pytorch.org/whl/$flavor" "$torch" "$vision" || return 1
    fi
    "$PY" -m pip install --find-links "$wheels" -c constraints.txt -r requirements.txt "$torch" "$vision"
}
if ! install_python "$flavor"; then
    if [[ $mode != auto || $flavor == cpu ]]; then exit 1; fi
    echo "Falló la instalación $flavor. Probando los wheels CPU." >&2
    flavor=cpu
    install_python cpu
fi
"$PY" -m pip check
# Compilar los paquetes del workspace sin ejecutar sus nodos. El overlay se genera
# a partir de Jazzy; local_setup evita encadenar otro workspace del usuario.
ws="$ROOT/ros2_ws"
fingerprint=$(find ros2_ws/src/{resQ_cem,server_bridge,kahuil_arm_controller} -type f \
    \( -name '*.py' -o -name '*.pt' -o -name 'package.xml' -o -name 'setup.cfg' -o -path '*/resource/*' \) \
    -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum)
marker="$ROOT/.resq-local/workspace.sha256"
if [[ ! -r $marker || $(cat "$marker") != "$fingerprint" || ! -f "$ws/install/local_setup.bash" \
      || ! -x "$ws/install/server_bridge/lib/server_bridge/server_bridge" \
      || ! -x "$ws/install/kahuil_arm_controller/lib/kahuil_arm_controller/arm_controller" \
      || ! -x "$ws/install/resQ_cem/lib/resQ_cem/cam_publisher" \
      || ! -f "$ws/install/resQ_cem/share/resQ_cem/weights/best.pt" ]]; then
    "$PY" -m colcon --log-base "$ROOT/logs/colcon" build --base-paths "$ws/src" \
        --build-base "$ws/build" --install-base "$ws/install" --packages-select resQ_cem server_bridge kahuil_arm_controller
    echo "$fingerprint" > "$marker"
else
    echo 'Workspace ROS ya compilado.'
fi
source "$ws/install/local_setup.bash"
device=cpu
if [[ $flavor != cpu ]]; then device=cuda:0; fi
check_model() { RESQ_DEVICE="$1" "$PY" "$ROOT/ros2_ws/src/resQ_cem/tools/verify_hazmat_environment.py"; }
if ! check_model "$device"; then
    if [[ $mode != auto || $device == cpu ]]; then exit 1; fi
    echo 'No se pudo validar HAZMAT con CUDA. Verificando inferencia con CPU.' >&2
    device=cpu
    check_model cpu
fi
echo "$device" > "$ROOT/.venv/hazmat-device"
cd "$ROOT/kauil_interface"
if [[ ! -d node_modules ]]; then
    npm ci --include=dev --no-audit --no-fund
elif ! npm ls --depth=0 >/dev/null 2>&1 || ! node - <<'JS'
const fs = require('node:fs');
const lock = require('./package-lock.json').packages;
const installed = require('./node_modules/.package-lock.json').packages;
const matches = Object.entries(installed).every(([name, entry]) =>
  lock[name]?.integrity === entry.integrity && fs.existsSync(name));
const complete = Object.keys(lock).every(name => !name || lock[name].optional || installed[name]);
process.exit(matches && complete ? 0 : 1);
JS
then
    # Conservar dependencias previas y sincronizar con el lock.
    saved=$(mktemp -d "$ROOT/.resq-local/npm-previo.XXXXXXXX")
    mv node_modules "$saved/"
    echo "node_modules anterior conservado en $saved"
    npm ci --include=dev --no-audit --no-fund
fi
npm run build
echo "Instalación validada. HAZMAT: $device. Para arrancar, ejecuta ./start.sh desde el clon."
