# Entorno HAZMAT de Kauil

Registro histórico de la ASUS. Para instalar o arrancar el sistema actual, consulta la [guía del repositorio](../../../README.md).

Preparación para Ubuntu 24.04, ROS 2 Jazzy y Python 3.12. Las bibliotecas ROS,
CvBridge y NumPy se obtienen del sistema mediante un entorno con
`--system-site-packages`. No se modifica el entorno de Ubuntu.

## Versiones principales

| Dependencia | Versión |
| --- | --- |
| torch | 2.7.1+cu118 |
| torchvision | 0.22.1+cu118 |
| ultralytics | 8.4.210 |
| opencv-python | 4.11.0.86 |
| sympy | 1.14.0 |
| mpmath | 1.3.0 |
| numpy | 1.26.4 |

Se eligió CUDA 11.8 para conservar la combinación probada en la GTX 1050
(Pascal, capacidad 6.1, 4 GB). El controlador NVIDIA debe ser compatible;
el toolkit CUDA del sistema no necesita coincidir con el runtime del wheel.

## Preparar otra computadora

Con ROS 2 Jazzy, CvBridge y NumPy 1.26.4 ya disponibles:

```bash
cd ~/resq
source /opt/ros/jazzy/setup.bash
# Crear solamente si todavía no existe:
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
python -m pip install --dry-run -r ros2_ws/src/resQ_cem/requirements-hazmat.txt -c ros2_ws/src/resQ_cem/constraints-hazmat.txt
# Revisar cambios de dependencias antes de instalar en un entorno existente.
python -m pip install -r ros2_ws/src/resQ_cem/requirements-hazmat.txt -c ros2_ws/src/resQ_cem/constraints-hazmat.txt
```

`requirements-hazmat.txt` fija las versiones principales e incluye el índice
oficial de PyTorch para los wheels `cu118`. Las dependencias transitivas también
son necesarias y sus versiones probadas están en `constraints-hazmat.txt`.
No copiar ni activar el entorno antiguo de `~/kauil_ws`.

## Prueba aislada reproducible

```bash
cd ~/resq
source /opt/ros/jazzy/setup.bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python ros2_ws/src/resQ_cem/tools/verify_hazmat_environment.py
```

El script no inicia ROS ni abre cámaras. Guarda configuración, cachés y el
informe `hazmat-validation.json` dentro de `.venv`. Comprueba imports, una
operación CUDA, NMS CUDA de torchvision, conversión JPEG de CvBridge e inferencia
de `best.pt` con una imagen geométrica de 320 × 320 en memoria. No guarda imágenes.

Validación completada en esta computadora el 2026-11-12:

- GTX 1050 reconocida, capacidad 6.1, runtime CUDA 11.8.
- Predictor y tensores de resultados en `cuda:0`.
- Imports ROS 2, FastAPI, Uvicorn, OpenCV, PyTorch, torchvision y Ultralytics correctos.
- `pip check`: sin requisitos rotos.
- Clases conservadas antes y después de predecir: `blasting_agents`, `combustible`,
  `corrosive`, `dangerous`, `explosives`, `flammable_gas`, `flammable_solid`,
  `fuel_oil`, `inhalation_hazard`, `non_flammable_gas`, `organic_peroxide`,
  `oxidizer`, `oxygen`, `poison`, `radioactive`.

La imagen geométrica produjo una detección; esto no demuestra precisión ni una
detección HAZMAT real. Los tiempos de una sola prueba tampoco son una medida
de rendimiento sostenido con la cámara.

## Modelo y límites de esta etapa

El modelo está en `ros2_ws/src/resQ_cem/resQ_cem/weights/best.pt`.
La prueba aislada debe cargar ese archivo, usar una imagen de prueba en memoria
y ejecutar la predicción sin abrir cámaras, crear nodos ROS ni guardar resultados.
Una imagen de prueba comprueba la ejecución; no valida la precisión HAZMAT.

La integración actual resuelve el modelo instalado en `share/resQ_cem/weights/best.pt`
(o el archivo junto al módulo al ejecutar desde fuentes), publica en
`/detection/hazmat/compressed` y exige `device=cuda:0` por defecto. Los recortes
se publican únicamente cuando hay detecciones por encima del umbral.

Consultar `docs/HAZMAT_INTEGRATION.md` desde la raíz de `~/resq` para ejecución,
pruebas lifecycle y límites de la validación de extremo a extremo.
