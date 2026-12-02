import rclpy
import math
from std_msgs.msg import Float64, String
from geometry_msgs.msg import Twist
from sensor_msgs.msg import Joy
from rclpy.node import Node

def my_map(x, in_min, in_max, out_min, out_max):
    return (x - in_min) * (out_max - out_min) / (in_max - in_min) + out_min

class ArmTeleop(Node):
    def __init__(self):
        super().__init__('arm_teleop_joy')

        self.declare_parameter('linear_velocity', 0.2)
        self.declare_parameter('angular_velocity', 0.5)
        self.declare_parameter('deadzone', 0.1)
        self.declare_parameter('rate', 10.0)

        self.linear_vel  = self.get_parameter('linear_velocity').get_parameter_value().double_value
        self.angular_vel = self.get_parameter('angular_velocity').get_parameter_value().double_value
        self.deadzone    = self.get_parameter('deadzone').get_parameter_value().double_value
        rate             = self.get_parameter('rate').get_parameter_value().double_value

        self.pub_vel             = self.create_publisher(Twist,   '/cmd_vel/arm',                10)
        self.pub_jog_mode        = self.create_publisher(String,  '/arm_jog/mode',               10)
        self.pub_camera_servo    = self.create_publisher(Float64, '/arm_teleop/camera_servo',    10)
        self.pub_gripper         = self.create_publisher(Float64, '/arm_teleop/gripper',         10)
        self.pub_linear_actuator = self.create_publisher(Float64, '/arm_teleop/linear_actuator', 10)

        self.create_subscription(Joy,    'joy',                   self.cb_joy,      10)
        self.create_subscription(String, '/arm_mode/current',     self.cb_mode,     10)
        self.create_subscription(String, '/arm_jog/mode/current', self.cb_jog_mode, 10)

        self.buttons          = [0]   * 11
        self.axes             = [0.0] * 8
        self.current_mode     = 'idle'
        self.current_jog_mode = 'cartesian'

        self.create_timer(1.0 / rate, self.control_loop)
        self.get_logger().info('Arm teleop ready')

    def cb_joy(self, msg: Joy):
        self.buttons = list(msg.buttons)
        self.axes    = list(msg.axes)

    def cb_mode(self, msg: String):
        self.current_mode = msg.data

    def cb_jog_mode(self, msg: String):
        self.current_jog_mode = msg.data

    def _apply_deadzone(self, value: float) -> float:
        return value if abs(value) > self.deadzone else 0.0

    def control_loop(self):
        twist = Twist()

        stick_x = self._apply_deadzone(self.axes[1]) if len(self.axes) > 1 else 0.0
        stick_y = self._apply_deadzone(self.axes[0]) if len(self.axes) > 0 else 0.0
        stick_z = self._apply_deadzone(self.axes[4]) if len(self.axes) > 4 else 0.0

        twist.linear.x = stick_x * self.linear_vel
        twist.linear.y = stick_y * self.linear_vel
        twist.linear.z = stick_z * self.linear_vel

        right_trigger = self.axes[5] if len(self.axes) > 5 else 1.0
        left_trigger  = self.axes[2] if len(self.axes) > 2 else 1.0

        pitch_pos = (1.0 - right_trigger) / 2.0
        pitch_neg = (1.0 - left_trigger)  / 2.0
        pitch_val = pitch_pos - pitch_neg
        
        twist.angular.y = self._apply_deadzone(pitch_val) * self.angular_vel

        self.pub_vel.publish(twist)

        if len(self.axes) > 3:
            cam_msg      = Float64()
            cam_msg.data = my_map(self.axes[3], -1.0, 1.0, -90.0, 90.0)
            self.pub_camera_servo.publish(cam_msg)

        if len(self.buttons) > 3:
            mode_msg = String()
            if self.buttons[1]:
                mode_msg.data = 'cartesian'
                self.pub_jog_mode.publish(mode_msg)
            elif self.buttons[2]:
                mode_msg.data = 'relative'
                self.pub_jog_mode.publish(mode_msg)
            elif self.buttons[3]:
                mode_msg.data = 'joint4'
                self.pub_jog_mode.publish(mode_msg)

        grip_msg = Float64()
        if len(self.buttons) > 5:
            if self.buttons[5]:
                grip_msg.data = 1.0
            elif self.buttons[4]:
                grip_msg.data = -1.0
            else:
                grip_msg.data = 0.0
        self.pub_gripper.publish(grip_msg)

        la_msg = Float64()
        if len(self.buttons) > 8:
            if self.buttons[7]:
                la_msg.data = 1.0
            elif self.buttons[8]:
                la_msg.data = -1.0
            else:
                la_msg.data = 0.0
        self.pub_linear_actuator.publish(la_msg)

def main(args=None):
    rclpy.init(args=args)
    node = ArmTeleop()
    rclpy.spin(node)
    node.destroy_node()
    rclpy.shutdown()

if __name__ == '__main__':
    main()
