# Kauil · ResQ

Interfaz local para visualizar una cámara USB y ejecutar el detector HAZMAT desde React. El puente FastAPI conecta los WebSockets con ROS 2 Jazzy. La instalación validada usa Ubuntu 24.04 de 64 bits, arquitectura x86_64 y Python 3.12 de Ubuntu.

## Instalación

Cuando el equipo elija el destino en GitHub, sustituye `<URL>` por la URL del repositorio.

```bash
git clone <URL> resq
cd resq
./install.sh
./start.sh
```

Elige una carpeta donde tu cuenta tenga permiso de escritura. El nombre y la ubicación del clon pueden cambiar. Necesitas conexión para descargar dependencias, espacio para los wheels y el entorno, y una cámara UVC accesible desde Linux. CUDA necesita varios GiB adicionales.

### Requisitos del equipo

- Instala ROS 2 Jazzy en `/opt/ros/jazzy` siguiendo la guía de Ubuntu 24.04. La instalación de ROS y sus fuentes APT requiere autorización administrativa. [Guía oficial de ROS 2](https://docs.ros.org/en/jazzy/Installation/Ubuntu-Install-Debs.html)
- Con los repositorios de ROS configurados, pide a quien administra Ubuntu que instale los paquetes que falten. El script comprueba las herramientas y los imports antes de compilar.

  ```bash
  apt install git psmisc python3.12-venv python3-colcon-common-extensions \
    python3-matplotlib python3-scipy ros-jazzy-ros-base ros-jazzy-cv-bridge \
    ros-jazzy-ament-index-python ros-jazzy-geometry-msgs ros-jazzy-sensor-msgs \
    ros-jazzy-std-msgs ros-jazzy-lifecycle-msgs
  ```

- Instala Node.js con npm, con una versión compatible con Vite 7. La ASUS usa Node 24. Las versiones mínimas admitidas de las series 20 y 22 son 20.19 y 22.12, respectivamente. Asegúrate de que `node` y `npm` estén en tu PATH antes de ejecutar el instalador.
- Python obtiene pip de `python3.12-venv`. El instalador crea `.venv` con acceso a los paquetes de Ubuntu y ROS. Reconstruye el entorno ROS desde Jazzy y los paquetes de este clon.
- Con GPU NVIDIA, el instalador comprueba el controlador, selecciona los wheels oficiales de PyTorch 2.7.1 y torchvision 0.22.1 y prueba NMS y una inferencia real con el modelo. Usa cu118 en la GTX 1050 de la ASUS y cu128 para capacidades de cómputo 10 o mayores. Si la selección automática falla, prueba CPU e informa del resultado. Puedes usar `./install.sh --cpu` o exigir validación CUDA con `./install.sh --cuda`. El controlador NVIDIA es responsabilidad de quien administra el equipo. [Wheels oficiales](https://pytorch.org/get-started/previous-versions/)
- npm instala desde `kauil_interface/package-lock.json`. El instalador comprueba las dependencias reutilizables y compila React. Colcon compila los tres paquetes del workspace. Compilar el paquete del brazo instala sus ejecutables sin iniciarlos. La validación del modelo usa una imagen en memoria. El informe con el dispositivo efectivo queda en `.venv/hazmat-validation.json`.

## Uso

```bash
./start.sh                     # Cámara /dev/video2
./start.sh --camera 0          # Cámara /dev/video0
./start.sh --camera /dev/video2
./start.sh --no-camera         # Sólo servidores, también permite recibir un tópico externo
```

Ejecuta una sola de estas variantes. Abre [Cameras](http://127.0.0.1:5173/cameras), pulsa **+ Add Camera** y selecciona **Raw Camera**. Para detección, añade otro panel, selecciona **Hazmat** y pulsa **Start HAZMAT**. **Stop HAZMAT** pausa la inferencia. El panel Hazmat recibe recortes cuando una detección supera el umbral.

`start.sh` muestra PID, URLs y registros. Supervisa los procesos en primer plano. **Ctrl+C** o SIGTERM al PID del supervisor cierra sus hijos y libera la cámara que abrió. Reutiliza un publicador local reconocible si ya transmite el dispositivo elegido. Detecta puertos o cámaras ocupados y explica el conflicto. El arranque web y el launch `web_interface.launch.py` dejan los controladores del brazo fuera del arranque.

| Flujo | Tópico ROS (`sensor_msgs/msg/CompressedImage`) | WebSocket en el puerto 8000 |
|---|---|---|
| Cámara USB | `/camera/endo/compressed` | `/ws/connection/img/raw` |
| HAZMAT | `/detection/hazmat/compressed` | `/ws/connection/img/hazmat` |

## Diagnóstico

| Síntoma | Comprobación |
|---|---|
| Puerto ocupado | `ss -ltnp` identifica el proceso. La interfaz usa 5173, FastAPI usa 8000. `curl http://127.0.0.1:8000/healthz` debe devolver `{"ok":true}`. |
| Cámara ausente u ocupada | Consulta `ls -l /dev/v4l/by-id/` y `fuser /dev/video2`. Selecciona el índice del dispositivo de captura. Si hay un error de permisos, pide acceso al dispositivo a quien administra la computadora. |
| Raw conectado sin imagen | Revisa `logs/cam_publisher.log` y `logs/fastapi.log`. Con el entorno ROS cargado, `ros2 topic info /camera/endo/compressed --verbose` debe mostrar un publicador y el puente suscrito. El arranque con cámara también decodifica un JPEG recibido en el WebSocket. |
| HAZMAT no arranca | Revisa `logs/hazmat/` y `.venv/hazmat-validation.json`. Comprueba el controlador con `nvidia-smi` o instala en modo CPU. |
| Error de compilación o de dependencias | Revisa el primer error de `install.sh` y `logs/colcon/`. Comprueba versión de Node, paquetes ROS, acceso a PyPI, al índice de PyTorch y al registro npm. |
| Interfaz en blanco o sin conexión | Abre la URL local del puerto 5173. Revisa `logs/vite.log` y la salud de FastAPI. |

Para inspeccionar el grafo en otra terminal, sitúate en el clon y ejecuta:

```bash
source /opt/ros/jazzy/setup.bash
source ros2_ws/install/local_setup.bash
source .venv/bin/activate
ros2 topic info /camera/endo/compressed --verbose
```

## Contenido del repositorio

- `ros2_ws/src/resQ_cem` contiene cámara, QR, HAZMAT y los pesos entrenados. El modelo se instala en `share/resQ_cem/weights/best.pt`. Su SHA-256 es `35d01753d0024248a8c9838c20ce83a8acb5fa104c54714769539112402ccf6c`. El archivo pesa 18,31 MiB y se incluye directamente en Git. [Límites de GitHub](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github)
- `ros2_ws/src/server_bridge` contiene FastAPI, el puente ROS y el control de los detectores. `kahuil_arm_controller` conserva el código del brazo para el equipo. Su operación física queda fuera de esta instalación.
- `kauil_interface` contiene React, recursos, lockfile y los fuentes opcionales de Tauri. Para abrir la aplicación web basta el navegador.
- `docs/` conserva las notas y pruebas históricas de integración. Los comandos de esta página corresponden a la instalación actual. Los antiguos archivos de requisitos CUDA documentan el entorno original de la ASUS.
- Git excluye entornos, cachés, respaldos locales, registros, capturas ROS y productos de compilación. Cada clon genera sus propios archivos.

### Auditoría del árbol original

La mayor parte de los 8,9 GiB originales correspondía a `.venv` (8,5 GiB). También había copias generadas de los paquetes ROS y del modelo en `ros2_ws/install`, de los recursos de React en `dist` y dependencias en `node_modules`. Los marcadores vacíos de los paquetes ament y las pruebas de plantilla repetidas se conservan en cada paquete.

`server_bridge` tenía un repositorio anidado con modificaciones locales. El repositorio principal incorpora los archivos de trabajo, incluidos esos cambios. En la ASUS se conservan los metadatos Git originales en `.resq-local/server_bridge.git`, fuera del contenido versionado. Los prefijos absolutos de colcon y de Python se regeneran al instalar. El checkpoint conserva como metadato una ruta del entrenamiento en Colab. La ejecución resuelve los pesos que se entregan con el paquete.

La revisión de los archivos seleccionados buscó claves privadas, tokens conocidos y credenciales incrustadas en URLs. Queda por acordar con el equipo la licencia de distribución del modelo y de los paquetes que todavía indican `TODO` en su manifiesto.
