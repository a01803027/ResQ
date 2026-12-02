#!/usr/bin/env python3

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data

from sensor_msgs.msg import Joy
from geometry_msgs.msg import Twist


class XboxRescueTeleop(Node):
    def __init__(self):
        super().__init__('xbox_rescue_teleop')

        # =========================================================
        # MAPEOS FIJOS
        # Ajusta SOLO estas constantes si tu /joy sale distinto
        # =========================================================
        self.AXIS_LEFT_X = 3       # giro izquierda/derecha
        self.AXIS_LEFT_Y = 1       # avanzar/reversa

        self.BUTTON_RB = 5         # ejemplo típico en joy_node; cambia si tu índice es otro

        # Cruz / D-pad como axis vertical
        self.AXIS_DPAD_Y = 7       # típico en muchos mandos Linux, pero revisa /joy


        self.DPAD_UP_VALUE = 1.0
        self.DPAD_DOWN_VALUE = -1.0

        # =========================================================
        # AJUSTES DE CONTROL
        # =========================================================
        self.DEADZONE_LINEAR = 0.15
        self.DEADZONE_ANGULAR = 0.15

        self.MIN_SPEED = 0.05
        self.MAX_SPEED = 1.5
        self.SPEED_STEP = 0.1

        self.linear_limit = 0.5    # m/s
        self.angular_limit = 0.8   # rad/s

        self.prev_buttons = []
        self.prev_axes = []

        self.pub_cmd = self.create_publisher(Twist, '/cmd_vel_joy', 10)
        self.sub_joy = self.create_subscription(
            Joy,
            '/joy',
            self.joy_callback,
            qos_profile_sensor_data
        )

        self.get_logger().info('Nodo xbox_rescue_teleop iniciado')
        self.get_logger().info('Suscrito a /joy y publicando en /cmd_vel')
        self.get_logger().info('El robot SOLO se mueve mientras RB esté presionado')

    def clamp(self, value, min_value, max_value):
        return max(min_value, min(value, max_value))

    def deadzone(self, value, threshold):
        if abs(value) < threshold:
            return 0.0
        return value

    def get_axis(self, axes, idx):
        if 0 <= idx < len(axes):
            return float(axes[idx])
        return 0.0

    def get_button(self, buttons, idx):
        if 0 <= idx < len(buttons):
            return int(buttons[idx])
        return 0

    def axis_pressed_edge(self, axes, idx, target_value):
        current = self.get_axis(axes, idx)
        previous = 0.0
        if self.prev_axes:
            previous = self.get_axis(self.prev_axes, idx)

        # Detecta flanco al pasar de "no presionado" a valor objetivo
        return current == target_value and previous != target_value

    def publish_stop(self):
        msg = Twist()
        msg.linear.x = 0.0
        msg.angular.z = 0.0
        self.pub_cmd.publish(msg)

    def update_speed_limits(self, axes):
        changed = False

        # Cruz arriba
        if self.axis_pressed_edge(axes, self.AXIS_DPAD_Y, self.DPAD_UP_VALUE):
            self.linear_limit = round(
                self.clamp(self.linear_limit + self.SPEED_STEP, self.MIN_SPEED, self.MAX_SPEED), 2
            )
            self.angular_limit = round(
                self.clamp(self.angular_limit + self.SPEED_STEP, self.MIN_SPEED, self.MAX_SPEED), 2
            )
            changed = True

        # Cruz abajo
        if self.axis_pressed_edge(axes, self.AXIS_DPAD_Y, self.DPAD_DOWN_VALUE):
            self.linear_limit = round(
                self.clamp(self.linear_limit - self.SPEED_STEP, self.MIN_SPEED, self.MAX_SPEED), 2
            )
            self.angular_limit = round(
                self.clamp(self.angular_limit - self.SPEED_STEP, self.MIN_SPEED, self.MAX_SPEED), 2
            )
            changed = True

        if changed:
            self.get_logger().info(
                f'Nueva velocidad límite -> linear: {self.linear_limit:.2f} m/s, '
                f'angular: {self.angular_limit:.2f} rad/s'
            )

    def joy_callback(self, msg: Joy):
        buttons = list(msg.buttons)
        axes = list(msg.axes)

        # Actualizar límites con la cruz
        self.update_speed_limits(axes)

        # RB obligatorio
        rb_pressed = self.get_button(buttons, self.BUTTON_RB) == 1
        if not rb_pressed:
            self.publish_stop()
            self.prev_buttons = buttons
            self.prev_axes = axes
            return

        linear_input = self.get_axis(axes, self.AXIS_LEFT_Y)
        angular_input = self.get_axis(axes, self.AXIS_LEFT_X)

        linear_input = self.deadzone(linear_input, self.DEADZONE_LINEAR)
        angular_input = self.deadzone(angular_input, self.DEADZONE_ANGULAR)

        cmd = Twist()

        # Nunca avanzar y girar al mismo tiempo
        if linear_input == 0.0 and angular_input == 0.0:
            cmd.linear.x = 0.0
            cmd.angular.z = 0.0

        elif linear_input != 0.0 and angular_input == 0.0:
            cmd.linear.x = linear_input * self.linear_limit
            cmd.angular.z = 0.0

        elif angular_input != 0.0 and linear_input == 0.0:
            cmd.linear.x = 0.0
            cmd.angular.z = angular_input * self.angular_limit

        else:
            # Si mete diagonal, solo se toma el eje dominante
            if abs(linear_input) >= abs(angular_input):
                cmd.linear.x = linear_input * self.linear_limit
                cmd.angular.z = 0.0
            else:
                cmd.linear.x = 0.0
                cmd.angular.z = angular_input * self.angular_limit

        self.pub_cmd.publish(cmd)

        self.prev_buttons = buttons
        self.prev_axes = axes


def main(args=None):
    rclpy.init(args=args)
    node = XboxRescueTeleop()

    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.publish_stop()
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()