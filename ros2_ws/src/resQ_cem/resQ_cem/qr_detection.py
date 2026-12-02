"""QR lifecycle detector: consumes the existing compressed camera, never opens it."""
import math

import cv2
import numpy as np
import rclpy
from cv_bridge import CvBridge
from rclpy.lifecycle import LifecycleNode, TransitionCallbackReturn as Return
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CompressedImage
from std_msgs.msg import String


class QRDetectionNode(LifecycleNode):
    def __init__(self):
        super().__init__('qr_lifecycle_node')
        self.declare_parameter('input_topic', '/camera/endo/compressed')
        self.declare_parameter('output_topic', '/codes/qr/compressed')
        self.declare_parameter('data_topic', '/codes/qr/data')
        self.declare_parameter('processing_hz', 5.0)
        self.detector = self.bridge = self.subscription = None
        self.image_publisher = self.data_publisher = self.timer = None
        self.latest = None
        self.active = False

    def on_configure(self, state):
        try:
            self.rate = float(self.get_parameter('processing_hz').value)
            if not math.isfinite(self.rate) or not 0 < self.rate <= 30:
                raise ValueError('processing_hz debe ser mayor que 0 y <= 30')
            self.detector = cv2.QRCodeDetector()
            self.bridge = CvBridge()
            self.image_publisher = self.create_lifecycle_publisher(
                CompressedImage, self.get_parameter('output_topic').value, 1)
            self.data_publisher = self.create_lifecycle_publisher(
                String, self.get_parameter('data_topic').value, 10)
            self.subscription = self.create_subscription(
                CompressedImage, self.get_parameter('input_topic').value,
                self.receive, qos_profile_sensor_data)
            self.get_logger().info('QR configurado: imágenes /codes/qr/compressed y texto /codes/qr/data')
            return super().on_configure(state)
        except Exception as exc:
            self.get_logger().error(f'QR configure falló: {exc}')
            self.on_cleanup(state)
            return Return.FAILURE

    def on_activate(self, state):
        result = super().on_activate(state)
        if result == Return.SUCCESS:
            self.latest = None
            self.timer = self.create_timer(1 / self.rate, self.process)
            self.active = True
        return result

    def on_deactivate(self, state):
        self.active = False
        self.latest = None
        if self.timer is not None:
            self.destroy_timer(self.timer)
            self.timer = None
        return super().on_deactivate(state)

    def on_cleanup(self, state):
        self.active = False
        self.latest = None
        if self.timer is not None:
            self.destroy_timer(self.timer)
            self.timer = None
        if self.subscription is not None:
            self.destroy_subscription(self.subscription)
            self.subscription = None
        for name in ('image_publisher', 'data_publisher'):
            publisher = getattr(self, name)
            if publisher is not None:
                self.destroy_lifecycle_publisher(publisher)
                setattr(self, name, None)
        self.detector = self.bridge = None
        return super().on_cleanup(state)

    def on_shutdown(self, state):
        self.on_cleanup(state)
        return super().on_shutdown(state)

    def receive(self, message):
        if self.active:
            self.latest = message

    def process(self):
        if not self.active or self.latest is None:
            return
        message, self.latest = self.latest, None
        try:
            frame = self.bridge.compressed_imgmsg_to_cv2(message, 'bgr8')
            _, texts, points, _ = self.detector.detectAndDecodeMulti(frame)
            if points is None or not any(texts):
                text, single_points, _ = self.detector.detectAndDecode(frame)
                if single_points is not None:
                    texts, points = (text,), np.asarray(single_points).reshape(1, 4, 2)
            published = set()
            if points is not None:
                for index, polygon in enumerate(points):
                    corners = np.asarray(polygon, dtype=np.int32).reshape(-1, 2)
                    cv2.polylines(frame, [corners], True, (0, 255, 0), 2)
                    text = texts[index] if index < len(texts) else ''
                    label = ''.join(c if 32 <= ord(c) < 127 else '?' for c in text)[:80]
                    cv2.putText(frame, label or 'QR (sin decodificar)',
                                (max(0, int(corners[0, 0])), max(20, int(corners[0, 1]) - 8)),
                                cv2.FONT_HERSHEY_SIMPLEX, .55, (0, 180, 0), 2)
                    if text and text not in published:
                        self.data_publisher.publish(String(data=text))
                        published.add(text)
            # Keep QR view live even with no QR in the scene. Preserve camera stamp.
            output = self.bridge.cv2_to_compressed_imgmsg(frame, dst_format='jpeg')
            output.header = message.header
            self.image_publisher.publish(output)
        except Exception as exc:
            self.get_logger().warning(f'QR frame descartado: {exc}', throttle_duration_sec=5)


def main(args=None):
    rclpy.init(args=args)
    node = QRDetectionNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.on_cleanup(None)
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
