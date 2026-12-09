# ResQ

ResQ es un sistema para ver la cámara de un robot desde una interfaz web y probar detección de materiales peligrosos (HAZMAT). ROS 2 conecta la cámara y los nodos del robot; FastAPI comunica ROS con la página web, hecha con React.

Este repositorio está preparado para Ubuntu 24.04. La instalación descarga las dependencias y compila el proyecto en la computadora de cada integrante. No subas al repositorio tus entornos virtuales, archivos de compilación, claves ni configuraciones privadas.

## Qué contiene

- `ros2_ws/src/resQ_cem`: nodos ROS 2 para la cámara, lectura de códigos QR y detección HAZMAT. Incluye el modelo entrenado que usa el detector.
- `ros2_ws/src/server_bridge`: servidor FastAPI, conexión con ROS 2 y controles para iniciar y detener HAZMAT.
- `ros2_ws/src/kahuil_arm_controller`: código ROS 2 para el controlador del brazo. El arranque descrito aquí no mueve el brazo.
- `kauil_interface`: interfaz web React. Se abre en un navegador; no hace falta instalar la aplicación opcional de escritorio.
- `install.sh`: prepara las dependencias y compila el proyecto.
- `start.sh`: inicia FastAPI, la página web y, por defecto, un solo publicador de cámara.
- `scripts/`: configuración local y supervisor de los procesos.

## Requisitos

- Ubuntu 24.04 de 64 bits y Python 3.12.
- ROS 2 Jazzy instalado en `/opt/ros/jazzy`.
- Node.js y npm. Para Vite se requiere Node 20.19 o superior en la serie 20, Node 22.12 o superior en la serie 22, o una versión posterior compatible.
- Git, `psmisc`, `python3.12-venv`, `python3-colcon-common-extensions`, `python3-matplotlib`, `python3-scipy` y los paquetes ROS indicados abajo.
- Una cámara USB UVC para usar el modo con cámara.
- Conexión a Internet y espacio libre para descargar e instalar las dependencias.

Instala ROS 2 Jazzy siguiendo la [guía oficial para Ubuntu](https://docs.ros.org/en/jazzy/Installation/Ubuntu-Install-Debs.html). Después, instala los paquetes del sistema. Este paso requiere permisos de administración:

```bash
sudo apt update
sudo apt install git psmisc python3.12-venv python3-colcon-common-extensions \
  python3-matplotlib python3-scipy ros-jazzy-ros-base ros-jazzy-cv-bridge \
  ros-jazzy-ament-index-python ros-jazzy-geometry-msgs ros-jazzy-sensor-msgs \
  ros-jazzy-std-msgs ros-jazzy-lifecycle-msgs
```

Instala Node.js con npm si aún no están disponibles. El script comprueba los requisitos antes de empezar y señala los que falten.

## Descargar e instalar

```bash
git clone https://github.com/a01803027/ResQ.git
cd ResQ
./install.sh
```

La instalación crea `.venv` para Python, instala las bibliotecas del servidor y del detector, instala las dependencias de React usando el lockfile, compila los paquetes ROS y construye la interfaz web. No es necesario crear esos entornos manualmente.

Por defecto, el instalador elige CPU o GPU NVIDIA automáticamente. Para elegir CPU explícitamente:

```bash
./install.sh --cpu
```

Para exigir una instalación con CUDA:

```bash
./install.sh --cuda
```

CUDA requiere una GPU NVIDIA y un controlador compatible ya instalado. El instalador valida el detector y guarda el dispositivo que usará al arrancar.

## Iniciar el sistema

```bash
./start.sh
```

El modo predeterminado intenta usar `/dev/video2`. Cuando los servidores estén listos, abre <http://127.0.0.1:5173/cameras>. En la página, añade **Raw Camera** para ver la cámara. Para probar el detector, añade **Hazmat** y pulsa **Start HAZMAT**. Pulsa **Stop HAZMAT** para detenerlo.

Si la cámara aparece con otro índice, indícalo al iniciar. También puedes arrancar la interfaz y el servidor sin abrir una cámara local:

```bash
./start.sh --camera 0
./start.sh --camera /dev/video2
./start.sh --no-camera
```

Usa una sola sesión de `start.sh` a la vez. El programa detecta si el puerto o la cámara ya están ocupados. Muestra los registros en `logs/`. Para cerrar los procesos que inició, pulsa **Ctrl+C** en esa terminal.

El único launch ROS del proyecto, `web_interface.launch.py`, utiliza este mismo arranque. Si prefieres iniciarlo con ROS, después de instalar ejecuta esta alternativa:

```bash
source /opt/ros/jazzy/setup.bash
source ros2_ws/install/local_setup.bash
ros2 launch resQ_cem web_interface.launch.py device_id:=0
```

El arranque carga el entorno ROS y Python, inicia `webcam_publisher`, el nodo `fastapi_ros2_bridge` y React. Los nodos de HAZMAT y QR se crean al activarlos desde la interfaz. Los controladores físicos del brazo, joystick e IMU requieren su hardware y configuración propios; no forman parte del arranque web.

## Dependencias principales

- **ROS 2 Jazzy y colcon:** nodos, mensajes y compilación de los paquetes ROS.
- **Python 3.12:** FastAPI, Uvicorn, OpenCV, Ultralytics y PyTorch para el servidor y HAZMAT. Las versiones de Python se fijan en `requirements.txt`, `constraints.txt` y los requisitos del paquete ROS.
- **PyTorch y torchvision:** inferencia del modelo; se instalan en una variante CPU o CUDA.
- **Node.js, npm, React y Vite:** desarrollo y ejecución local de la interfaz web. `kauil_interface/package-lock.json` fija las dependencias JavaScript.
- **Cámara UVC:** fuente de vídeo opcional para el modo local con cámara.

## Datos de la cámara y comunicación

La cámara publica imágenes comprimidas en `/camera/endo/compressed`. La interfaz recibe la imagen original por `/ws/connection/img/raw`. HAZMAT publica sus resultados en `/detection/hazmat/compressed`, que la interfaz recibe por `/ws/connection/img/hazmat`. FastAPI está disponible localmente en el puerto `8000` y Vite en el `5173`.

## Ayuda rápida

- **Faltan dependencias:** vuelve a ejecutar `./install.sh` y revisa el mensaje que indica qué instalar.
- **No aparece la cámara:** revisa los dispositivos con `ls -l /dev/v4l/by-id/` y quién usa la cámara con `fuser /dev/video2`; prueba el índice correcto con `--camera N`.
- **Puerto ocupado:** los puertos locales son `8000` y `5173`. Revisa los procesos con `ss -ltnp`.
- **No inicia HAZMAT:** revisa `logs/` y `.venv/hazmat-validation.json`. Si no tienes GPU NVIDIA, ejecuta `./install.sh --cpu`.
- **Más detalles:** consulta [el puente FastAPI](../ros2_ws/src/server_bridge/README.md) y [el entorno HAZMAT](../ros2_ws/src/resQ_cem/HAZMAT_ENV.md).

## Nota de distribución

El repositorio incluye el modelo HAZMAT y código de terceros. Antes de distribuirlo fuera del equipo, Rescue debe confirmar la licencia aplicable al modelo y completar los campos de licencia que siguen como `TODO` en algunos manifiestos ROS.
