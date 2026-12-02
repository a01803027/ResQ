from pathlib import Path
import os
from .model import model_path, select_device
import rclpy
from rclpy.lifecycle import LifecycleNode, TransitionCallbackReturn, State
from sensor_msgs.msg import CompressedImage
from rclpy.qos import qos_profile_sensor_data
from cv_bridge import CvBridge
import cv2
import numpy as np
from ultralytics import YOLO


class HazmatDetectionNode(LifecycleNode):
    """
    Nodo ROS2 Lifecycle para detección de señales HAZMAT usando YOLO.

    Estados del Lifecycle:
    ┌─────────────┐     on_configure()    ┌─────────────┐
    │ Unconfigured│ ──────────────────▶  │  Inactive   │
    └─────────────┘                       └──────┬──────┘
                                                 │ on_activate()
                                                 ▼
                                          ┌─────────────┐
                                          │   Active    │  ◀── Procesando frames
                                          └──────┬──────┘
                                                 │ on_deactivate()
                                                 ▼
                                          ┌─────────────┐
                                          │  Inactive   │
                                          └──────┬──────┘
                                                 │ on_cleanup()
                                                 ▼
                                          ┌─────────────┐
                                          │ Unconfigured│
                                          └─────────────┘
    """

    def __init__(self):
        super().__init__('hazmat_detection_node')

        # Declarar parámetros configurables
        self.declare_parameter('model_path', str(model_path()))
        self.declare_parameter('device', os.environ.get('RESQ_DEVICE', 'auto'))
        self.declare_parameter('confidence_threshold', 0.5)
        self.declare_parameter('input_topic', '/camera/endo/compressed')
        self.declare_parameter('output_topic', '/detection/hazmat/compressed')
        
        self.bridge = None
        self.model = None
        self.subscriber = None
        self.publisher = None
        self.latest_frame = None
        self.timer = None
        self._active = False

        self.get_logger().info('Nodo HAZMAT creado. Estado: Unconfigured')

    # ──────────────────────────────────────────────
    # TRANSICIONES DEL LIFECYCLE
    # ──────────────────────────────────────────────

    def on_configure(self, state: State) -> TransitionCallbackReturn:
        """
        Configura recursos: carga modelo, crea bridge y publisher.
        Se ejecuta al llamar lifecycle_manager configure.
        """
        self.get_logger().info('Configurando nodo HAZMAT...')

        try:
            # Leer parámetros
            model_path = self.get_parameter('model_path').get_parameter_value().string_value
            self.conf_threshold = self.get_parameter('confidence_threshold').get_parameter_value().double_value
            input_topic = self.get_parameter('input_topic').get_parameter_value().string_value
            output_topic = self.get_parameter('output_topic').get_parameter_value().string_value

            self.device = select_device(self.get_parameter('device').value)
            if not Path(model_path).is_file():
                raise FileNotFoundError(model_path)

            # Inicializar CvBridge
            self.bridge = CvBridge()

            # Cargar modelo YOLO
            self.get_logger().info(f'Cargando modelo desde: {model_path}')
            self.model = YOLO(model_path)
            self.model.to(self.device)
            self.model.predict(np.zeros((320, 320, 3), dtype=np.uint8),
                               device=self.device, imgsz=320, verbose=False)
            self.get_logger().info(f'Inferencia verificada en {self.model.predictor.device}')
            self.get_logger().info('Modelo YOLO cargado exitosamente.')

            # Crear publisher (se activa en on_activate)
            self.publisher = self.create_lifecycle_publisher(
                CompressedImage,
                output_topic,
                10
            )

            # Crear subscriber (se activa en on_activate)
            self.subscriber = self.create_subscription(
                CompressedImage,
                input_topic,
                self.image_callback,
                qos_profile_sensor_data
            )

            self.get_logger().info(
                f'Suscrito a: {input_topic} | Publicando en: {output_topic}'
            )

            return super().on_configure(state)

        except Exception as e:
            self.get_logger().error(f'Error en configuración: {str(e)}')
            self.on_cleanup(state)
            return TransitionCallbackReturn.FAILURE

    def on_activate(self, state: State) -> TransitionCallbackReturn:
        """
        Activa el nodo: comienza a procesar imágenes.
        """
        self.get_logger().info('Activando nodo HAZMAT... Iniciando detección.')
        self.latest_frame = None

        result = super().on_activate(state)
        if result != TransitionCallbackReturn.SUCCESS:
            return result

        # Timer para procesar a 10 Hz
        self.timer = self.create_timer(0.1, self.timer_callback)
        self._active = True

        return result

    def on_deactivate(self, state: State) -> TransitionCallbackReturn:
        """
        Desactiva el nodo: pausa el procesamiento sin liberar recursos.
        """
        self.get_logger().info('Desactivando nodo HAZMAT. Pausando detección.')
        self._active = False

        if self.timer is not None:
            self.destroy_timer(self.timer)
            self.timer = None

        self.latest_frame = None

        return super().on_deactivate(state)

    def on_cleanup(self, state: State) -> TransitionCallbackReturn:
        """
        Limpia todos los recursos. Regresa a Unconfigured.
        """
        self.get_logger().info('Limpiando recursos del nodo HAZMAT...')
        self._active = False

        self.model = None
        self.bridge = None
        self.latest_frame = None

        if self.timer is not None:
            self.destroy_timer(self.timer)
            self.timer = None

        if self.subscriber is not None:
            self.destroy_subscription(self.subscriber)
            self.subscriber = None

        if self.publisher is not None:
            self.destroy_lifecycle_publisher(self.publisher)
            self.publisher = None

        return super().on_cleanup(state)

    def on_shutdown(self, state: State) -> TransitionCallbackReturn:
        """
        Apagado definitivo del nodo.
        """
        self.get_logger().info('Apagando nodo HAZMAT.')
        self.on_cleanup(state)
        return super().on_shutdown(state)

    # ──────────────────────────────────────────────
    # CALLBACKS DE PROCESAMIENTO
    # ──────────────────────────────────────────────

    def image_callback(self, msg: CompressedImage):
        """
        Recibe el frame comprimido y lo almacena para procesamiento.
        Solo almacena si el nodo está activo.
        """
        if not self.is_active:
            return
        try:
            self.latest_frame = self.bridge.compressed_imgmsg_to_cv2(msg, 'bgr8')
        except Exception as e:
            self.get_logger().warn(f'Error al decodificar imagen: {str(e)}')

    def timer_callback(self):
        """
        Procesamiento principal: inferencia YOLO + recorte ROI + publicación.
        Se ejecuta a 10 Hz cuando el nodo está activo.
        """
        if not self._active or self.latest_frame is None:
            return

        frame = self.latest_frame
        self.latest_frame = None

        try:
            detections = self.run_inference(frame)
        except Exception as e:
            self.get_logger().error(f'Error en inferencia: {str(e)}')
            return

        if not detections:
            return

        # Procesar cada detección encontrada
        for det in detections:
            roi_frame = self.crop_roi(frame, det)
            if roi_frame is None:
                continue

            annotated_roi = self.annotate_frame(roi_frame, det)
            self.publish_detection(annotated_roi)

            self.get_logger().info(
                f"HAZMAT detectado: '{det['label']}' "
                f"conf={det['confidence']:.2f} "
                f"bbox={det['bbox']}"
            )

    # ──────────────────────────────────────────────
    # LÓGICA DE DETECCIÓN
    # ──────────────────────────────────────────────

    def run_inference(self, frame: np.ndarray) -> list:
        """
        Ejecuta YOLO sobre el frame completo.

        Returns:
            Lista de dicts con keys: label, confidence, bbox (x1,y1,x2,y2)
        """
        results = self.model.predict(frame, device=self.device, conf=self.conf_threshold,
                                     show=False, verbose=False)
        detections = []

        for result in results:
            boxes = result.boxes
            if boxes is None:
                continue

            for box in boxes:
                conf = float(box.conf[0])
                if conf < self.conf_threshold:
                    continue

                x1, y1, x2, y2 = map(int, box.xyxy[0])
                class_id = int(box.cls[0])
                label = result.names[class_id]

                detections.append({
                    'label': label,
                    'confidence': conf,
                    'bbox': (x1, y1, x2, y2)
                })

        return detections

    def crop_roi(self, frame: np.ndarray, det: dict) -> np.ndarray:
        """
        Recorta la región de interés (ROI) donde se detectó el HAZMAT.
        Agrega un padding alrededor del bounding box para contexto visual.

        Args:
            frame: Frame completo BGR
            det:   Diccionario de detección con 'bbox'

        Returns:
            ROI recortada o None si el bbox es inválido
        """
        x1, y1, x2, y2 = det['bbox']
        h, w = frame.shape[:2]

        # Padding proporcional al tamaño del bbox
        pad_x = int((x2 - x1) * 0.15)
        pad_y = int((y2 - y1) * 0.15)

        # Asegurar que el recorte no salga del frame
        rx1 = max(0, x1 - pad_x)
        ry1 = max(0, y1 - pad_y)
        rx2 = min(w, x2 + pad_x)
        ry2 = min(h, y2 + pad_y)

        if rx2 <= rx1 or ry2 <= ry1:
            self.get_logger().warn('ROI inválida, se omite detección.')
            return None

        return frame[ry1:ry2, rx1:rx2].copy()

    def annotate_frame(self, roi: np.ndarray, det: dict) -> np.ndarray:
        """
        Dibuja bounding box y etiqueta sobre el ROI recortado.

        El bbox se re-calcula en coordenadas locales del ROI
        (relativo al padding aplicado en crop_roi).

        Args:
            roi: Imagen recortada (ROI)
            det: Diccionario con 'label' y 'confidence'

        Returns:
            ROI anotada con bbox y texto
        """
        annotated = roi.copy()
        h, w = annotated.shape[:2]

        # En el ROI recortado el hazmat ocupa casi todo; dibujamos bbox interior
        margin = 5
        x1, y1, x2, y2 = margin, margin, w - margin, h - margin

        label_text = f"{det['label']} {det['confidence']:.2f}"

        # ── Bounding box ──────────────────────────────
        cv2.rectangle(annotated, (x1, y1), (x2, y2), (0, 255, 0), 2)

        # ── Fondo del texto ───────────────────────────
        font = cv2.FONT_HERSHEY_SIMPLEX
        font_scale = 0.6
        thickness = 2
        (text_w, text_h), baseline = cv2.getTextSize(
            label_text, font, font_scale, thickness
        )

        text_x = x1
        text_y = max(y1 - 5, text_h + baseline)

        cv2.rectangle(
            annotated,
            (text_x, text_y - text_h - baseline),
            (text_x + text_w, text_y + baseline),
            (0, 255, 0),
            cv2.FILLED
        )

        # ── Texto ─────────────────────────────────────
        cv2.putText(
            annotated,
            label_text,
            (text_x, text_y),
            font,
            font_scale,
            (0, 0, 0),
            thickness,
            cv2.LINE_AA
        )

        return annotated

    def publish_detection(self, roi: np.ndarray):
        """
        Comprime y publica el ROI anotado como CompressedImage.
        """
        try:
            msg = self.bridge.cv2_to_compressed_imgmsg(roi, dst_format='jpeg')
            msg.header.stamp = self.get_clock().now().to_msg()
            msg.header.frame_id = 'hazmat_detection'
            self.publisher.publish(msg)
        except Exception as e:
            self.get_logger().error(f'Error al publicar detección: {str(e)}')

    @property
    def is_active(self) -> bool:
        """Verifica si el nodo está en estado Active."""
        return self._active


# ──────────────────────────────────────────────
# MAIN
# ──────────────────────────────────────────────

def main(args=None):
    rclpy.init(args=args)
    node = HazmatDetectionNode()

    executor = rclpy.executors.SingleThreadedExecutor()
    executor.add_node(node)

    try:
        executor.spin()
    except KeyboardInterrupt:
        node.get_logger().info('Nodo detenido por el usuario.')
    finally:
        executor.shutdown()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
