
from rclpy.qos import qos_profile_sensor_data
from lifecycle_msgs.srv import GetState, ChangeState
# ros2_bridge.py — Nuevo robot (brazo 4-DOF Dynamixel X430)
#
# ROS2 → WS  : current_pose, temperatura, humedad, gas (bool), campo_mag (bool), imágenes
# WS  → ROS2 : arm_cartesian/target, arm_mode/set, arm_jog/mode,
#              cmd_vel/arm (jog), arm_teleop/gripper

import json
import base64
from threading import Thread, Lock
from typing import Callable, List, Dict

import cv2
import rclpy
from rclpy.node import Node
from rclpy.executors import SingleThreadedExecutor

from std_msgs.msg import Bool, Float32, Float64, String
from geometry_msgs.msg import Pose, Twist
from sensor_msgs.msg import Image, CompressedImage


class ROS2Bridge(Node):
    def __init__(self):
        super().__init__('fastapi_ros2_bridge')

        # ---------------------------------------------------------------
        # Callbacks hacia WebSocket
        # ---------------------------------------------------------------
        self._pose_callbacks:  List[Callable[[str], None]] = []
        self._lab_callbacks:   List[Callable[[str], None]] = []
        self._image_callbacks: Dict[str, List[Callable[[str], None]]] = {
            "raw":    [],
            "qr":     [],
            "hazmat": [],
            "zed_left": [],
            "zed_right": [],
        }

        # ---------------------------------------------------------------
        # Estado interno
        # ---------------------------------------------------------------
        self._pose_lock  = Lock()
        self._temp:       float = 0.0
        self._hum:        float = 0.0
        self._gas:        bool  = False
        self._campo_mag:  bool  = False

        # ---------------------------------------------------------------
        # Publishers  (WS → ROS2)
        # ---------------------------------------------------------------
        self.pub_arm_target  = self.create_publisher(Pose,   '/arm_cartesian/target', 10)
        self.pub_set_mode    = self.create_publisher(String, '/arm_mode/set',          10)
        self.pub_jog_mode    = self.create_publisher(String, '/arm_jog/mode',          10)
        self.pub_cmd_vel     = self.create_publisher(Twist,  '/cmd_vel/arm',           10)
        self.pub_gripper     = self.create_publisher(Float64,'/arm_teleop/gripper',    10)

        # ---------------------------------------------------------------
        # Subscribers  (ROS2 → WS)
        # ---------------------------------------------------------------
        self.create_subscription(
            Pose, '/arm_cartesian/current_pose', self._on_pose, 10)

        self.create_subscription(
            Float32, 'sensores/temperatura', self._on_temp,      10)
        self.create_subscription(
            Float32, 'sensores/humedad',     self._on_hum,       10)
        self.create_subscription(
            Bool,    'sensores/gas',         self._on_gas,       10)
        self.create_subscription(
            Bool,    'sensores/campo_mag',   self._on_campo_mag, 10)
        
        self.create_subscription(
            CompressedImage, '/zed/zed_node/left/color/rect/image/compressed',
            lambda m: self._on_compressed_image("zed_left", m), qos_profile_sensor_data)

        self.create_subscription(
            CompressedImage, '/zed/zed_node/right/color/rect/image/compressed',
            lambda m: self._on_compressed_image("zed_right", m), qos_profile_sensor_data)

        # raw usa CompressedImage (jpeg comprimido desde el nodo de cámara)
        camera_topic = self.declare_parameter('camera_topic', '/camera/endo/compressed').value
        self.create_subscription(
            CompressedImage, camera_topic,
            lambda m: self._on_compressed_image("raw", m), qos_profile_sensor_data)
        self.create_subscription(
            CompressedImage, '/codes/qr/compressed',
            lambda m: self._on_compressed_image("qr",     m), qos_profile_sensor_data)
        self.create_subscription(
            CompressedImage, '/detection/hazmat/compressed',
            lambda m: self._on_compressed_image("hazmat", m), qos_profile_sensor_data)

        # ---------------------------------------------------------------
        # Timers de push periódico a WS
        # ---------------------------------------------------------------
        # Pose a 10 Hz
        self.create_timer(0.1,  self._push_pose_to_ws)
        # Gas + magnet a 1 Hz
        self.create_timer(1.0,  self._push_lab_to_ws)

        self.get_logger().info("🚀 ROS2Bridge (4-DOF arm) iniciado")

    # ===================================================================
    # SUBSCRIBERS — ROS2 → estado interno
    # ===================================================================

    def _on_pose(self, msg: Pose):
        with self._pose_lock:
            self._current_pose = {
                "x":     msg.position.x,
                "y":     msg.position.y,
                "z":     msg.position.z,
                "pitch": msg.orientation.y,   # convención del ArmModeManager
            }

    def _on_temp(self, msg: Float32):
        self._temp = msg.data

    def _on_hum(self, msg: Float32):
        self._hum = msg.data

    def _on_gas(self, msg: Bool):
        self._gas = msg.data

    def _on_campo_mag(self, msg: Bool):
        self._campo_mag = msg.data

    def _on_compressed_image(self, stream_key: str, msg: CompressedImage):
        """
        CompressedImage ya viene en JPEG/PNG — solo re-encodear a JPEG si hace falta
        y pasar directo como base64. Mucho más eficiente que _on_image.
        """
        try:
            import numpy as np
            np_arr = np.frombuffer(msg.data, dtype=np.uint8)
            frame  = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
            if frame is None:
                self.get_logger().warn(f"No se pudo decodificar CompressedImage [{stream_key}]")
                return
            _, jpeg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
            b64     = base64.b64encode(jpeg.tobytes()).decode("utf-8")
            payload = json.dumps({"type": f"image_{stream_key}", "data": b64})
            for cb in self._image_callbacks.get(stream_key, []):
                try:
                    cb(payload)
                except Exception as e:
                    self.get_logger().warn(f"Image callback error [{stream_key}]: {e}")
        except Exception as e:
            self.get_logger().error(f"_on_compressed_image error [{stream_key}]: {e}")

    def _on_image(self, stream_key: str, msg: Image):
        """Convierte Image ROS2 → JPEG base64 y notifica callbacks."""
        try:
            if msg.encoding in ("rgb8", "bgr8", "mono8"):
                np_arr = self._ros_image_to_numpy(msg)
                if msg.encoding == "rgb8":
                    np_arr = cv2.cvtColor(np_arr, cv2.COLOR_RGB2BGR)
            else:
                self.get_logger().warn(f"Encoding no soportado: {msg.encoding}")
                return

            _, jpeg = cv2.imencode(".jpg", np_arr, [cv2.IMWRITE_JPEG_QUALITY, 70])
            b64 = base64.b64encode(jpeg.tobytes()).decode("utf-8")
            payload = json.dumps({"type": f"image_{stream_key}", "data": b64})

            for cb in self._image_callbacks.get(stream_key, []):
                try:
                    cb(payload)
                except Exception as e:
                    self.get_logger().warn(f"Image callback error [{stream_key}]: {e}")

        except Exception as e:
            self.get_logger().error(f"_on_image error [{stream_key}]: {e}")

    @staticmethod
    def _ros_image_to_numpy(msg: Image):
        import numpy as np
        return np.frombuffer(msg.data, dtype=np.uint8).reshape(
            msg.height, msg.width, -1 if msg.encoding != "mono8" else 1
        )

    # ===================================================================
    # TIMERS — push periódico a WS
    # ===================================================================

    def _push_pose_to_ws(self):
        if not self._pose_callbacks:
            return
        with self._pose_lock:
            pose = getattr(self, "_current_pose", None)
        if pose is None:
            return
        payload = json.dumps({"type": "pose", "data": pose})
        for cb in self._pose_callbacks:
            try:
                cb(payload)
            except Exception as e:
                self.get_logger().warn(f"Pose WS callback error: {e}")

    def _push_lab_to_ws(self):
        if not self._lab_callbacks:
            return
        payload = json.dumps({
            "type": "sensor_data",
            "data": {
                "temperatura": round(self._temp,      2),
                "humedad":     round(self._hum,       2),
                "gas":         self._gas,
                "campo_mag":   self._campo_mag,
            }
        })
        for cb in self._lab_callbacks:
            try:
                cb(payload)
            except Exception as e:
                self.get_logger().warn(f"Lab WS callback error: {e}")

    # ===================================================================
    # REGISTRO DE CALLBACKS (llamados desde las rutas FastAPI)
    # ===================================================================

    def register_callback(self, cb: Callable[[str], None]):
        """Callback para pose → ws_router."""
        self._pose_callbacks.append(cb)

    def register_lab_callback(self, cb: Callable[[str], None]):
        """Callback para lab data → lab_router."""
        self._lab_callbacks.append(cb)

    def register_image_callback(self, stream_key: str, cb: Callable[[str], None]):
        """
        Callback para imágenes.
        stream_key: "raw" | "qr" | "hazmat"
        """
        if stream_key not in self._image_callbacks:
            raise ValueError(f"stream_key inválido: {stream_key}. Usa: raw | qr | hazmat")
        self._image_callbacks[stream_key].append(cb)

    # ===================================================================
    # PUBLISHERS — WS → ROS2
    # ===================================================================

    def publish_arm_target(self, data: dict):
        """
        Publica /arm_cartesian/target (Pose).
        Espera dict con keys: x, y, z, pitch
        """
        msg = Pose()
        msg.position.x    = float(data.get("x",     0.0))
        msg.position.y    = float(data.get("y",     0.0))
        msg.position.z    = float(data.get("z",     0.0))
        msg.orientation.y = float(data.get("pitch", 0.0))  # rad
        self.pub_arm_target.publish(msg)

    def publish_set_mode(self, mode: str):
        """
        Publica /arm_mode/set.
        Valores válidos: joint | jog | trajectory | idle
        """
        msg = String()
        msg.data = mode.strip().lower()
        self.pub_set_mode.publish(msg)

    def publish_jog_mode(self, mode: str):
        """
        Publica /arm_jog/mode.
        Valores válidos: cartesian | relative
        """
        msg = String()
        msg.data = mode.strip().lower()
        self.pub_jog_mode.publish(msg)

    def publish_cmd_vel(self, data: dict):
        """
        Publica /cmd_vel/arm (Twist).
        Espera dict con cualquier subset de: vx, vy, vz, vpitch
        """
        msg = Twist()
        msg.linear.x  = float(data.get("vx",     0.0))
        msg.linear.y  = float(data.get("vy",     0.0))
        msg.linear.z  = float(data.get("vz",     0.0))
        msg.angular.y = float(data.get("vpitch", 0.0))
        self.pub_cmd_vel.publish(msg)

    def publish_gripper(self, value: float):
        """
        Publica /arm_teleop/gripper (Float64).
        Rango típico: 0.0 (cerrado) – 1.0 (abierto), ajusta según tu hardware.
        """
        msg = Float64()
        msg.data = float(value)
        self.pub_gripper.publish(msg)
        
    def publish_change_state(self, data: dict):
        """
        Llama al servicio /<node_name>/change_state
        Espera dict con: node, transition_id, transition_label
        """
        node_name = data.get("node")
        t_id = data.get("transition_id")
        t_label = data.get("transition_label")

        if not node_name or t_id is None:
            self.get_logger().error("Faltan datos para change_state (node o transition_id)")
            return

        # Arma el nombre del servicio dinámicamente
        service_name = f'/{node_name}/change_state'
        
        # Crea el cliente
        client = self.create_client(ChangeState, service_name)
        
        # Espera hasta 1 segundo para no bloquear si el nodo no existe
        if not client.wait_for_service(timeout_sec=1.0):
            self.get_logger().error(f"Servicio {service_name} NO disponible.")
            self.destroy_client(client)
            return

        # Arma la petición
        req = ChangeState.Request()
        req.transition.id = int(t_id)
        req.transition.label = str(t_label)
        
        # Envía la petición de forma asíncrona (fire and forget)
        future = client.call_async(req)
        
        # Opcional: Agregar un callback para saber cuándo terminó en la terminal
        future.add_done_callback(
            lambda f: self.get_logger().info(f"[{node_name}] Transición '{t_label}' enviada con éxito.")
        )

    def publish_message(self, raw: str):
        """
        Entry-point genérico desde ws_router.
        Despacha por campo 'type' del JSON.

        Tipos soportados:
          arm_target  → { type, data: {x,y,z,pitch} }
          set_mode    → { type, data: "joint|jog|trajectory|idle" }
          jog_mode    → { type, data: "cartesian|relative" }
          cmd_vel     → { type, data: {vx,vy,vz,vpitch} }
          gripper     → { type, data: 0.0–1.0 }
        """
        try:
            msg  = json.loads(raw)
            mtype = msg.get("type", "")
            data  = msg.get("data")

            if mtype == "arm_target":
                self.publish_arm_target(data)
            elif mtype == "set_mode":
                self.publish_set_mode(str(data))
            elif mtype == "jog_mode":
                self.publish_jog_mode(str(data))
            elif mtype == "cmd_vel":
                self.publish_cmd_vel(data)
            elif mtype == "gripper":
                self.publish_gripper(data)
            elif mtype == "change_state":
                self.publish_change_state(data)
            else:
                self.get_logger().warn(f"Tipo de mensaje no soportado: '{mtype}'")

        except (json.JSONDecodeError, TypeError, ValueError) as e:
            self.get_logger().error(f"publish_message error: {e} | raw='{raw}'")


# =======================================================================
# Singleton + spin
# =======================================================================
ros2_node: ROS2Bridge = None
executor  = None


def start_ros2():
    global ros2_node, executor
    rclpy.init()
    ros2_node = ROS2Bridge()
    executor  = SingleThreadedExecutor()
    executor.add_node(ros2_node)
    thread = Thread(target=executor.spin, daemon=True)
    thread.start()


def stop_ros2():
    global ros2_node, executor
    if executor is not None:
        executor.shutdown()
    if ros2_node is not None:
        ros2_node.destroy_node()
    try:
        rclpy.shutdown()
    except Exception:
        pass


def get_ros2_node() -> ROS2Bridge:
    return ros2_node
