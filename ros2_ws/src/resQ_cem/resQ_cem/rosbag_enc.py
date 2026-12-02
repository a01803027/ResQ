import rclpy
from rclpy.node import Node
from rclpy.serialization import serialize_message
from std_msgs.msg import Float32
from geometry_msgs.msg import Twist
import rosbag2_py
from rclpy.qos import qos_profile_sensor_data 
import os

class AutoExperimentNode(Node):
    def __init__(self):
        super().__init__('rosbag_enc')
        
        self.velocity = 1.0
        self.num_runs = 5
        self.run_duration = 10.0
        self.current_run = 1
        
        
        # Publicador y Suscriptores
        self.cmd_pub = self.create_publisher(Twist, '/cmd_vel', 10)
        self.sub_right = self.create_subscription(Float32, '/VelocityEncR', self.right_cb, qos_profile_sensor_data)
        self.sub_left = self.create_subscription(Float32, '/VelocityEncL', self.left_cb, qos_profile_sensor_data)

        self.start_new_run()

    def start_new_run(self):

        bag_name = f'experimento_piso_1.0_{self.current_run}_bag'
        self.get_logger().info(f'>>> INICIANDO PASADA {self.current_run}/5: {bag_name}')

        # Configurar Writer
        self.writer = rosbag2_py.SequentialWriter()
        storage_options = rosbag2_py._storage.StorageOptions(uri=bag_name, storage_id='sqlite3')
        converter_options = rosbag2_py._storage.ConverterOptions('', '')
        self.writer.open(storage_options, converter_options)

        # Registrar tópicos
        self.register_topic(self.topic_right, 'std_msgs/msg/Float32')
        self.register_topic(self.topic_left, 'std_msgs/msg/Float32')

        # Timers
        self.cmd_timer = self.create_timer(0.1, self.publish_twist)
        self.stop_timer = self.create_timer(self.run_duration, self.finish_run_callback)

    def register_topic(self, name, type_str):
        topic_info = rosbag2_py._storage.TopicMetadata(name=name, type=type_str, serialization_format='cdr')
        self.writer.create_topic(topic_info)

    def publish_twist(self):
        msg = Twist()
        msg.linear.x = self.velocity
        self.cmd_pub.publish(msg)

    def right_cb(self, msg):
        self.writer.write(self.topic_right, serialize_message(msg), self.get_clock().now().nanoseconds)

    def left_cb(self, msg):
        self.writer.write(self.topic_left, serialize_message(msg), self.get_clock().now().nanoseconds)

    def finish_run_callback(self):
        """Detiene la pasada actual y decide si inicia la siguiente"""
        self.stop_timer.cancel()
        self.cmd_timer.cancel()
        
        # Frenar robot
        self.cmd_pub.publish(Twist())
        
        # Cerrar Bag
        del self.writer
        self.get_logger().info(f'Pasadada {self.current_run} finalizada y guardada.')

        if self.current_run < self.num_runs:
            self.current_run += 1
            # 5 segundos entre experimentos para estabilización
            self.get_logger().info('Esperando 5 segundos para la siguiente pasada...')
            import time
            time.sleep(5.0)
            self.start_new_run()
        else:
            raise SystemExit

def main():
    rclpy.init()
    node = AutoExperimentNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        rclpy.shutdown()

if __name__ == '__main__':
    main()