import rclpy
from rclpy.node import Node
from sensor_msgs.msg import CompressedImage
from cv_bridge import CvBridge
import cv2
 
 
class WebcamPublisherNode(Node):
    def __init__(self):
        super().__init__('webcam_publisher')
 
        self.declare_parameter('device_id', 0)
        self.declare_parameter('fps', 10.0)
        self.declare_parameter('topic', '/camera/endo/compressed')
 
        device_id = self.get_parameter('device_id').get_parameter_value().integer_value
        fps = self.get_parameter('fps').get_parameter_value().double_value
        topic = self.get_parameter('topic').get_parameter_value().string_value
 
        self.bridge = CvBridge()
        self.cap = cv2.VideoCapture(device_id, cv2.CAP_V4L2)
 
        if not self.cap.isOpened():
            self.get_logger().error(f'No se pudo abrir la webcam (device_id={device_id})')
            raise RuntimeError('Webcam no disponible')
 
        self.publisher = self.create_publisher(CompressedImage, topic, 10)
        self.timer = self.create_timer(1.0 / fps, self.timer_callback)
 
        self.get_logger().info(f'Publicando webcam en: {topic} a {fps} FPS')
 
    def timer_callback(self):
        ret, frame = self.cap.read()
        if not ret:
            self.get_logger().warn('No se pudo leer frame de la webcam')
            return
 
        msg = self.bridge.cv2_to_compressed_imgmsg(frame, dst_format='jpeg')
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = 'webcam'
        self.publisher.publish(msg)
 
    def destroy_node(self):
        if self.cap.isOpened():
            self.cap.release()
        super().destroy_node()
 
 
def main(args=None):
    rclpy.init(args=args)
    node = None
    try:
        node = WebcamPublisherNode()
        rclpy.spin(node)
    except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
        pass
    finally:
        if node is not None:
            node.destroy_node()
        rclpy.try_shutdown()
 
 
if __name__ == '__main__':
    main()
