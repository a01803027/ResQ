# ResQ · Robot de rescate

ResQ reúne el software de nuestro robot de rescate.
Permite ver una cámara y detectar señales de materiales peligrosos (HAZMAT) desde una página web.

## 📁 ¿Qué contiene?

| Carpeta | Para qué sirve |
|---|---|
| `ros2_ws` | Paquetes de ROS 2, que comunica los componentes del robot. |
| ↳ `src/resQ_cem` | Cámara y detección HAZMAT y QR. |
| ↳ `src/server_bridge` | Comunicación entre ROS 2 y la interfaz. |
| ↳ `src/kahuil_arm_controller` | Control del brazo, todavía en desarrollo. |
| `kauil_interface` | Interfaz visual React. |
| `docs` | Documentación y detalles técnicos. |
| `codigosdeale` | Ejemplos originales de Ale: QR y YOLO, conservados aparte del sistema principal. |

## 📦 ¿Qué necesito?

**Obligatorio:** Ubuntu 24.04, Python 3.12, Git, ROS 2 Jazzy, Node.js con npm (20.19+ en la serie 20 o 22.12+ en la serie 22), conexión a Internet y espacio libre.

**Paso manual previo:** instala ROS 2 Jazzy y las herramientas del sistema siguiendo [los requisitos detallados](docs/INSTALACION.md#requisitos). El instalador del proyecto comprueba esos requisitos, pero no instala paquetes del sistema.

**Opcional:** cámara USB para ver vídeo; GPU NVIDIA con controlador compatible para acelerar HAZMAT. Puedes usar CPU sin NVIDIA/CUDA.

## ⬇️ Descargar e instalar

Con los requisitos previos instalados, copia estos comandos:

```bash
git clone https://github.com/a01803027/ResQ.git
cd ResQ
./install.sh --cpu
```

El instalador prepara Python, ROS y React dentro de esta carpeta. Para intentar usar NVIDIA, ejecuta `./install.sh` en lugar de `./install.sh --cpu`.

## ▶️ Ejecutar

Desde la carpeta `ResQ`, conecta la cámara y ejecuta:

```bash
./start.sh --camera 0
```

Abre **http://127.0.0.1:5173/cameras**. Pulsa **+ Add Camera** y elige **Raw Camera**. Añade **Hazmat** y pulsa **Start HAZMAT** para activar el detector.

Sin cámara local, usa `./start.sh --no-camera`. No necesitas activar entornos manualmente.

## ⏹️ Detener

Pulsa **Ctrl + C** en la terminal del arranque. Esto cierra sus servidores y libera la cámara.
Si lo enviaste al segundo plano con `&` desde esa misma terminal, escribe `jobs -l`, recupera su tarea con `fg %N` (sustituye `N` por su número) y pulsa **Ctrl + C**.

## ✅ Estado actual

- **Probado en esta computadora:** instalación CPU, cámara USB/Raw Camera, FastAPI, React, HAZMAT y cierre del arranque. Se comprueba que haya un solo publicador de cámara.
- **Pendiente de validar aquí:** ZED y operación física del brazo. El arranque web no ejecuta motores ni controladores físicos.
- Las pruebas en esta computadora no sustituyen la instalación en un Ubuntu recién instalado.

## 🔧 Si falla

| Problema | Qué hacer |
|---|---|
| Faltan dependencias | Lee el error de `install.sh` y los [requisitos](docs/INSTALACION.md#requisitos). |
| No encuentra cámara | Prueba otro índice con `--camera N`; el ejemplo usa `/dev/video0`. |
| Puerto ocupado | Cierra el arranque anterior con **Ctrl + C**. |
| HAZMAT no inicia | Consulta `logs/hazmat/` y `.venv/hazmat-validation.json`. |
| Otro error | Revisa `logs/fastapi.log`, `logs/vite.log` y `logs/cam_publisher.log`. |

Más detalles: [instalación y arquitectura](docs/INSTALACION.md).
