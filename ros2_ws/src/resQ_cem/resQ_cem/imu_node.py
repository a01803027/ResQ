import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Imu
import serial

class YostImuNode(Node):
    def __init__(self):
        super().__init__('yost_imu_node')
        self.publisher_ = self.create_publisher(Imu, 'imu/data', 10)
        
        # Abrir el puerto serial
        try:
            self.ser = serial.Serial('/dev/ttyACM0', 115200, timeout=0.05)
            self.get_logger().info('Puerto Serial ACM0 abierto con éxito.')
        except serial.SerialException as e:
            self.get_logger().error(f'Error al abrir puerto: {e}')
            
        # Temporizador a 50Hz (0.02 segundos)
        self.timer = self.create_timer(0.02, self.timer_callback)

    def ask_sensor(self, command):
        """Envía un comando ASCII y devuelve una lista de floats"""
        self.ser.write(command.encode('utf-8'))
        response = self.ser.readline().decode('utf-8').strip()
        if response:
            try:
                return [float(x) for x in response.split(',')]
            except ValueError:
                pass
        return None

    def timer_callback(self):
        msg = Imu()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = 'imu_link' # Vital para el árbol TF de Nav2

        # 1. Leer Orientación (Cuaternión)
        quat = self.ask_sensor(':0\n')
        if quat and len(quat) == 4:
            msg.orientation.x = quat[0]
            msg.orientation.y = quat[1]
            msg.orientation.z = quat[2]
            msg.orientation.w = quat[3]

        # 2. Leer Giroscopio (Radianes/segundo)
        gyro = self.ask_sensor(':38\n')
        if gyro and len(gyro) == 3:
            msg.angular_velocity.x = gyro[0]
            msg.angular_velocity.y = gyro[1]
            msg.angular_velocity.z = gyro[2]

        # 3. Leer Acelerómetro (m/s^2)
        # Nota: Yost envía en G's, ROS 2 requiere m/s^2. Multiplicamos por 9.80665
        accel = self.ask_sensor(':39\n')
        if accel and len(accel) == 3:
            msg.linear_acceleration.x = accel[0] * 9.80665
            msg.linear_acceleration.y = accel[1] * 9.80665
            msg.linear_acceleration.z = accel[2] * 9.80665

        # Publicar el mensaje
        self.publisher_.publish(msg)

def main(args=None):
    rclpy.init(args=args)
    node = YostImuNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.ser.close()
        node.destroy_node()
        rclpy.shutdown()

if __name__ == '__main__':
    main()