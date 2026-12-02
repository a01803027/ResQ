# QR en Kauil / resq — 2026-11-13

Registro histórico de la ASUS. Para instalar o arrancar el sistema actual, consulta la [guía del repositorio](../README.md).

## Qué se reutilizó y qué se añadió

No había un detector QR en los fuentes de los paquetes de `~/resq`. Ya existían
la suscripción del puente a `/codes/qr/compressed`, el endpoint
`/ws/connection/img/qr` y el panel QR Detection en Cameras: se conservaron.

Se añadió `resQ_cem.qr_detection`, con nodo lifecycle `qr_lifecycle_node` y OpenCV
`QRCodeDetector`. No necesita YOLO, PyTorch, CUDA, paquetes nuevos ni acceso a
VideoCapture. Recibe únicamente imágenes de la cámara USB existente.

| Dirección | Tópico | Tipo |
| --- | --- | --- |
| Entrada | `/camera/endo/compressed` | `sensor_msgs/msg/CompressedImage` |
| Imagen anotada | `/codes/qr/compressed` | `sensor_msgs/msg/CompressedImage` (JPEG) |
| Texto decodificado | `/codes/qr/data` | `std_msgs/msg/String` |

El texto no se envía a servicios externos, no se interpreta como comando y no
se abren las URLs de los QR. Cada mensaje String contiene el texto íntegro de
un código; pueden publicarse varios mensajes por frame. Códigos iguales dentro
del mismo frame se deduplican; un código visible se vuelve a publicar en frames
sucesivos. Los consumidores futuros pueden aplicar su propia deduplicación.
El texto dibujado en la imagen se limita a 80 caracteres imprimibles; el tópico
de datos conserva el contenido original.

Se intenta detección múltiple y, si no hay texto decodificado, detección simple.
Se marcan también códigos localizados que aún no se consiguen decodificar.
Se conserva el header de cámara. El panel QR transmite incluso sin códigos;
la ausencia de códigos por sí sola no deja este panel en Waiting for frames.

## Lifecycle y ejecución

Servicios: `/qr_lifecycle_node/get_state` y `/qr_lifecycle_node/change_state`.
Configuración crea detector, suscripción QoS sensor data y publishers lifecycle;
inactive no procesa ni publica. Active procesa el último mensaje pendiente a
5 Hz; no acumula imágenes ni repite indefinidamente el último frame. Stop
(desactivar) destruye el timer y vacía la imagen pendiente. Cleanup libera todos
los recursos; se puede configurar y activar de nuevo.

Parámetros: `input_topic`, `output_topic`, `data_topic` (valores de la tabla) y
`processing_hz` (double, predeterminado 5.0; mayor que cero y hasta 30).

El supervisor existente de HAZMAT se parametrizó para reutilizarlo en QR: cada
nodo tiene su propio proceso, lock y log. QR se ejecuta con
`~/resq/.venv/bin/python -m resQ_cem.qr_detection` y escribe en
`log/qr/detector-*.log`. Detectores externos se reutilizan sin apropiarse de ellos;
un proceso todavía arrancando impide crear un duplicado. Al cerrar FastAPI solo
se cierran con SIGINT los hijos creados por ese FastAPI; no se fuerza su cierre.
Usar un único worker de FastAPI para el supervisor local.

## React y FastAPI

Se extrajo el control HAZMAT a `VisionControl.tsx`, reutilizado para HAZMAT y QR.
Cada control tiene su conexión WebSocket, solicitudes, estado y watchdog propios.
Start QR no envía nada al nodo HAZMAT y Stop QR tampoco lo modifica.

- `vision_start`, `data.node=qr_lifecycle_node`: inicia proceso si hace falta,
  espera servicios, configura y activa. Repetir Start reutiliza el PID.
- `vision_stop`: desactiva, sin cerrar proceso ni cámara. Start reanuda.
- Ambos contestan `lifecycle_result` con `request_id`, `success` y, si falla,
  `error` con diagnóstico/log. HAZMAT acepta el mismo protocolo con su nombre.
- Límite del backend: 70 s; límite de React: 75 s. Errores de proceso,
  configuración, servicios y conexión terminan la espera con mensaje útil.
- Se conserva `change_state` para los clientes anteriores.

## Aplicar cambios sin tocar los procesos desde esta sesión

Se recompilaron `resQ_cem` y `server_bridge` con `.venv`, y React con
`npm run build`. No se reinició el FastAPI ni React que estaban ejecutándose.
El FastAPI actual conserva su código anterior en memoria: **debe reiniciarlo el
operador en su terminal habitual** para que Start QR exista en ese proceso.

Después de cerrar normalmente el FastAPI desde su propia terminal, ejecutar:

```bash
cd ~/resq
source /opt/ros/jazzy/setup.bash
source ros2_ws/install/setup.bash
.venv/bin/python -m server_bridge.main
```

No abrir una segunda instancia en el puerto 8000. No reiniciar la cámara.
Si el FastAPI anterior administra HAZMAT, su cierre normal puede cerrar también
su hijo HAZMAT; después del reinicio, Start HAZMAT vuelve a iniciarlo.

Con Vite en desarrollo, los cambios de React se recargan automáticamente;
recargar Cameras para montar ambos controles. Si se usa una compilación estática,
servir el `dist` actualizado mediante el procedimiento habitual.

## Prueba con un QR frente a la cámara

1. Abrir Cameras y mantener un panel Raw Camera.
2. Añadir otro panel y elegir QR Detection.
3. Pulsar Start QR y esperar “QR activo”. Debe verse vídeo aunque no haya QR.
4. Mostrar a la cámara [qr-test.png](qr-test.png), por ejemplo desde otra pantalla
   o impreso, con buen enfoque, iluminación y el borde blanco completo visible.
   El código contiene `KAUIL-QR-LOCAL-TEST`.
5. Debe aparecer el contorno verde y su texto. En una terminal con ROS y workspace
   cargados comprobar:

```bash
ros2 lifecycle get /qr_lifecycle_node
ros2 topic info /codes/qr/compressed --verbose
ros2 topic echo /codes/qr/data std_msgs/msg/String
```

Se espera `active`, un publisher de imagen y `data: KAUIL-QR-LOCAL-TEST` repetido
mientras sea visible. Stop QR deja la imagen anterior congelada con FPS cero;
Start vuelve a procesar. Raw Camera y HAZMAT tienen controles independientes.

Arranque manual opcional, solamente si no hay ya un detector QR:

```bash
cd ~/resq
source /opt/ros/jazzy/setup.bash
source ros2_ws/install/setup.bash
.venv/bin/python -m resQ_cem.qr_detection
# En otra terminal con el mismo entorno:
ros2 lifecycle set /qr_lifecycle_node configure
ros2 lifecycle set /qr_lifecycle_node activate
```

## Pruebas ejecutadas

`ros2_ws/src/server_bridge/tools/verify_qr_integration.py` levanta un FastAPI de
prueba en un puerto local libre, con nombre ROS propio, sin sustituir el de 8000.
Requiere cámara, FastAPI original y HAZMAT activo, y rechaza un QR preexistente
para no modificarlo. No usa mocks.

```bash
cd ~/resq
source /opt/ros/jazzy/setup.bash
source ros2_ws/install/setup.bash
.venv/bin/python ros2_ws/src/server_bridge/tools/verify_qr_integration.py
```

Verificado:

- Arranque QR real por WebSocket, intérprete `.venv`, estado active y mismo PID
  al repetir Start.
- Imágenes de la cámara existente recibidas en el WebSocket QR del FastAPI
  original; una sola instancia publicadora de cámara.
- Decodificación real de uno y dos QR generados localmente por OpenCV. Para esta
  parte se reconfigura solo el QR temporal a `/resq_test/qr/input`; **no se
  inyectan imágenes falsas en el tópico de cámara**.
- Strings ROS exactos, JPEG con anotaciones verdes, header conservado y JPEG
  anotado recibido a través del WebSocket QR del FastAPI original.
- Stop sin publicaciones mientras está inactivo; reanudación, cleanup,
  reconfiguración y restauración al tópico de cámara.
- Fallo real de configure por tasa inválida, error útil recibido por WebSocket
  y recuperación al corregir el parámetro.
- Raw Camera sigue enviando imágenes. HAZMAT sigue active y con su proceso
  externo existente, que el backend de prueba no tomó ni cerró.
- Colcon de ambos paquetes, TypeScript/Vite y compilación Python correctos.
- Servidor, detector y tópico de prueba cerrados al finalizar.

Informe: `log/qr-validation.json`. La prueba es real hasta ROS y el protocolo
WebSocket que consume React; no se observaron clics en navegador ni se presentó
físicamente un QR a la cámara. La prueba física pendiente es la descrita arriba.

No se modificaron `~/kauil_ws`, respaldos, ZED, sensores ni brazo. No se abrieron
cámaras adicionales, no se instalaron paquetes ni se crearon launch.
