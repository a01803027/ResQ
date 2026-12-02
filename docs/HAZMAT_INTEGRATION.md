# Integración HAZMAT — 2026-11-12

Registro histórico de la ASUS. Para instalar o arrancar el sistema actual, consulta la [guía del repositorio](../README.md).

Recorrido: cámara existente `/camera/endo/compressed` →
`hazmat_detection_node` (YOLO, CUDA) → `/detection/hazmat/compressed`
(`sensor_msgs/msg/CompressedImage`, JPEG con recorte y etiqueta) → FastAPI
`/ws/connection/img/hazmat` (`image_hazmat`, JPEG base64) → panel Hazmat de Cameras.
Raw Camera conserva su suscripción y endpoint originales.

## Cambios

- Modelo existente instalado con el paquete; ruta portable, sin entrenar ni cambiar pesos.
- CUDA explícito y comprobado con inferencia durante configure. Si falta CUDA o
  el modelo, configure falla y libera recursos; no hay fallback silencioso a CPU.
- Entrada con QoS sensor data compatible con cámara reliable o best effort.
- Cada frame recibido se consume una vez. No se repite indefinidamente el último frame.
- Lifecycle: inactivo no infiere, deactivate destruye timer, cleanup elimina
  suscripción y publisher lifecycle de sus entidades administradas. Permite reconfigurar.
- React usa `hazmat_detection_node`. `vision_start` en FastAPI consulta estado,
  espera configure y luego activate (hasta 45 segundos por servicio), informa
  éxito/error por WebSocket y permite reactivar un nodo inactivo o ya activo.
  Se mantiene el comando anterior `change_state` para Stop y otros clientes.

## Compilación y ejecución sin launch

```bash
cd ~/resq
source /opt/ros/jazzy/setup.bash
.venv/bin/python -m colcon build --base-paths ros2_ws/src/resQ_cem ros2_ws/src/server_bridge --build-base ros2_ws/build --install-base ros2_ws/install --packages-select resQ_cem server_bridge
source ros2_ws/install/setup.bash
export YOLO_CONFIG_DIR="$PWD/.venv/yolo-config"
export MPLCONFIGDIR="$PWD/.venv/matplotlib"
export YOLO_AUTOINSTALL=false
.venv/bin/python -m resQ_cem.hazmat_detection
```

Ese comando inicia solamente el detector, inicialmente unconfigured. No iniciar
otra cámara. En otra terminal con ROS y workspace cargados:

```bash
ros2 lifecycle set /hazmat_detection_node configure
ros2 lifecycle set /hazmat_detection_node activate
ros2 lifecycle get /hazmat_detection_node
ros2 topic info /detection/hazmat/compressed --verbose
```

Para pausarlo y liberar recursos antes de cerrar su terminal:

```bash
ros2 lifecycle set /hazmat_detection_node deactivate
ros2 lifecycle set /hazmat_detection_node cleanup
```

En React, abrir Cameras, Add Camera y seleccionar Hazmat; conservar otro panel
Raw Camera. Mostrar una señal de las clases del modelo y superar el umbral
predeterminado de 0.5. Sin detecciones no se envían recortes y el panel espera
frames o conserva la última detección; el indicador verde representa WebSocket,
no presencia de detecciones.

El FastAPI que ya estaba en ejecución conserva el código anterior en memoria.
La corrección de arranque automático descrita abajo requiere reiniciarlo.
No se detuvo ni reinició ningún proceso existente. Para usar el nuevo botón Start,
el operador debe reiniciar FastAPI en su terminal habitual, cargando el workspace
recompilado, y recargar React. Mientras tanto, las transiciones ROS manuales de
arriba permiten usar el endpoint HAZMAT existente sin reiniciar FastAPI.
Start HAZMAT administra solamente HAZMAT. QR ya no forma parte de este botón.

## Validación realizada

- Colcon: `resQ_cem` y `server_bridge` compilados correctamente; aviso heredado
  por mayúsculas en el nombre del paquete.
- React: `npm run build` (TypeScript y Vite) correcto.
- Cámara real existente: cinco inferencias del detector, predictor `cuda:0`.
  La escena produjo cero detecciones; no se ha validado precisión con señal real.
- Servicios ROS reales: estado inicial, configure, dos ciclos activate/deactivate,
  arranque idempotente mediante la función nueva de FastAPI, cleanup,
  reconfigure, cleanup y shutdown. Sin timers residuales ni inferencia inactiva.
- JPEG de prueba explícito publicado por el detector activo: recibido como
  `image_hazmat` por el WebSocket del FastAPI existente y decodificado con OpenCV.
  Comprueba transporte, no una detección real ni visualización observada en navegador.
- WebSocket Raw Camera recibido durante la prueba; `/healthz` correcto antes/después.
- FastAPI TestClient: lifespan completo, `/healthz` y respuestas éxito/error de
  `vision_start` (función simulada para ese test de ruta). Puente temporal cerrado.
- Tras las pruebas quedan únicamente los nodos originales de cámara y FastAPI;
  ningún detector de prueba en ejecución ni publisher HAZMAT residual.

Prueba reproducible (cámara y FastAPI existentes deben estar ejecutándose;
no ejecutar si ya hay otro detector con el mismo nombre):

```bash
cd ~/resq
source /opt/ros/jazzy/setup.bash
source ros2_ws/install/setup.bash
export YOLO_CONFIG_DIR="$PWD/.venv/yolo-config" MPLCONFIGDIR="$PWD/.venv/matplotlib" YOLO_AUTOINSTALL=false
.venv/bin/python ros2_ws/src/resQ_cem/tools/verify_hazmat_integration.py
```

El script cierra su detector y nodo de prueba en `finally`. No abre dispositivos,
no publica comandos a actuadores y no inicia cámaras ni servidores persistentes.
No se modificó `~/kauil_ws`, respaldos, configuración global ni paquetes globales.


## Corrección del arranque desde React (segunda revisión)

Causa exacta: `vision_start` llamaba únicamente a `ensure_active`, que buscaba
`/hazmat_detection_node/get_state` e intentaba configure/activate. No existía
ninguna creación de proceso. Los detectores de la validación anterior eran
instancias temporales y estaban correctamente cerrados. Por eso la cámara y
FastAPI funcionaban pero ROS contestaba `Node not found`. CUDA y best.pt no eran
la causa. React mantenía el texto Starting sin watchdog, y un backend anterior
podía no responder al comando; además se solicitaba QR aunque no existiera.

Ahora:

- `hazmat_process.py` inicia exclusivamente `.venv/bin/python -m
  resQ_cem.hazmat_detection`, con fuentes de resq y rutas ROS heredadas. No inicia
  cámaras, launch, motores ni controladores. Deshabilita autoinstalación de YOLO.
- Si el servicio ya existe, lo reutiliza sin apropiarse del proceso. Si detecta
  un proceso HAZMAT que todavía no ofrece el servicio esperado, espera hasta 20 s
  y devuelve error con su PID; no inicia un competidor ni termina ese proceso.
- Un lock cubre arranque y transiciones para evitar instancias duplicadas dentro
  del backend. Ejecutar un solo worker de FastAPI para este supervisor local.
- El proceso nuevo escribe stdout/stderr en `log/hazmat/detector-*.log`.
  Los errores de proceso, servicios, CUDA o modelo llegan al WebSocket junto
  con la ruta del log y sus últimos mensajes. Se conserva el proceso si configure
  falla para permitir corregir parámetros y reintentar sin duplicarlo.
- El backend limita Start a 70 s. React correlaciona respuestas con `request_id`,
  deshabilita Start/Pause mientras espera y finaliza en éxito, error,
  desconexión o timeout de 75 s. El timeout explica que se debe comprobar o
  reiniciar FastAPI para cargar la versión nueva.
- El botón se llama Start HAZMAT; Pause HAZMAT desactiva inferencia y permite
  reanudar con Start. No arranca ni controla QR.
- Al cerrar normalmente el backend, solo se envía SIGINT a su propio detector.
  Nunca se termina un detector externo. Si su propio hijo no sale en 10 s,
  se informa su PID y no se fuerza su terminación.

### Aplicar al servicio existente

No se terminó ni reinició el proceso FastAPI existente. El operador debe
reiniciarlo en su terminal habitual después de cargar el workspace actualizado:

```bash
cd ~/resq
source /opt/ros/jazzy/setup.bash
source ros2_ws/install/setup.bash
.venv/bin/python -m server_bridge.main
```

No ejecutar ese comando como segunda instancia si el puerto 8000 sigue ocupado:
primero realizar el reinicio desde la terminal que administra ese FastAPI.
La cámara se deja ejecutándose. Recargar React y pulsar Start HAZMAT; ya no es
necesario ejecutar manualmente el detector. Abrir un panel Hazmat y, en paralelo,
Raw Camera. El estado lifecycle debe quedar `active`:

```bash
ros2 lifecycle get /hazmat_detection_node
ros2 topic info /detection/hazmat/compressed --verbose
```

Waiting for frames puede continuar si no hay detecciones con confianza >= 0.5.
El éxito de Start confirma el proceso y estado active, no una detección.

### Prueba real de arranque

```bash
cd ~/resq
source /opt/ros/jazzy/setup.bash
source ros2_ws/install/setup.bash
.venv/bin/python ros2_ws/src/server_bridge/tools/verify_hazmat_start.py
```

Requiere cámara y FastAPI existentes en 8000 y ningún detector HAZMAT existente.
Abre un FastAPI temporal en un puerto local libre, con nombre ROS de prueba, y
usa el mismo protocolo WebSocket de React. No reemplaza el servidor de 8000.
Prueba un detector externo temporal con nombre incorrecto (error acotado sin
matarlo ni duplicarlo), arranque real desde cero, intérprete `.venv`, carga CUDA,
estado active por servicio ROS, Start repetido con mismo PID, pausa/reanudación,
fallo real de configure por modelo inexistente con error recibido por WebSocket,
recuperación y Raw Camera. Cierra únicamente sus procesos de prueba.
Resultados en `log/hazmat-start-validation.json`; React compila con TypeScript y
Vite. No se realizó una prueba visual de clics en navegador; sí se ejecutó la
petición real equivalente del botón contra el backend nuevo, sin mocks.


Actualización 2026-11-13: se reutilizó el supervisor y se extrajo el control React
para añadir QR independiente. Véase [QR_INTEGRATION.md](QR_INTEGRATION.md).
Start/Stop ahora confirma ambas operaciones por WebSocket; Stop pausa inferencia.
