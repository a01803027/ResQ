# Cargar desde install.sh o start.sh, con ROOT establecido al clon.
# Jazzy instala módulos Python y bibliotecas nativas bajo su propio prefijo.
node_bin=$(command -v node || true)
npm_bin=$(command -v npm || true)
export PATH="/usr/bin:/bin:/usr/local/bin"
if [[ -n $npm_bin ]]; then PATH="$(dirname "$npm_bin"):$PATH"; fi
if [[ -n $node_bin ]]; then PATH="$(dirname "$node_bin"):$PATH"; fi
unset PIP_TARGET PIP_PREFIX PIP_USER PYTHONUSERBASE
unset VIRTUAL_ENV PYTHONHOME PYTHONPATH AMENT_PREFIX_PATH COLCON_PREFIX_PATH CMAKE_PREFIX_PATH LD_LIBRARY_PATH ROS_PACKAGE_PATH COLCON_CURRENT_PREFIX AMENT_CURRENT_PREFIX
unset COLCON_DEFAULTS_FILE COLCON_DEFAULTS_PATH
export COLCON_HOME="$ROOT/.resq-local/colcon"
export PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
export ROS_HOME="$ROOT/logs/ros" ROS_LOG_DIR="$ROOT/logs/ros"
export XDG_CACHE_HOME="$ROOT/.resq-local/cache" TMPDIR="$ROOT/.resq-local/tmp"
export PIP_CACHE_DIR="$XDG_CACHE_HOME/pip" npm_config_cache="$XDG_CACHE_HOME/npm"
export PIP_DISABLE_PIP_VERSION_CHECK=1
export YOLO_CONFIG_DIR="$ROOT/.venv/yolo-config" MPLCONFIGDIR="$ROOT/.venv/matplotlib"
export TORCH_HOME="$XDG_CACHE_HOME/torch" CUDA_CACHE_PATH="$XDG_CACHE_HOME/cuda" YOLO_AUTOINSTALL=false
mkdir -p "$TMPDIR" "$ROS_LOG_DIR" "$XDG_CACHE_HOME"
if [[ ! -r /opt/ros/jazzy/setup.bash ]]; then
    echo "Falta ROS 2 Jazzy en /opt/ros/jazzy. Consulta los requisitos en README.md." >&2
    exit 1
fi
source /opt/ros/jazzy/setup.bash
