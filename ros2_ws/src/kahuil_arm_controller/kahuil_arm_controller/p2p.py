#!/usr/bin/env python3
"""
Mueve el brazo de un punto A a un punto B indefinidamente.
Espera a que el brazo llegue al destino antes de mandar el siguiente.

Uso:
  ros2 run <paquete> p2p
"""

import rclpy
from rclpy.node import Node
from geometry_msgs.msg import Pose
from control_msgs.msg import JointTrajectoryControllerState
import math


# ── Puntos entre los que va a oscilar ─────────────────────────
POINT_A = {'x': 0.15, 'y': 0.0, 'z': 0.10, 'pitch': 0.0}
POINT_B = {'x': 0.20, 'y': 0.0, 'z': 0.20, 'pitch': 0.0}

# Tolerancia para considerar que llegó al destino (rad)
POSITION_TOLERANCE = 0.05

# Tiempo de espera entre llegada y siguiente movimiento (s)
DWELL_TIME = 1.0


class ArmBackAndForth(Node):
    def __init__(self):
        super().__init__('arm_back_and_forth')

        self.pub_target = self.create_publisher(
            Pose, '/arm_cartesian/target', 10)

        self.create_subscription(
            JointTrajectoryControllerState,
            '/arm_controller/controller_state',
            self._state_cb, 10)

        self.current_positions   = []
        self.reference_positions = []

        self.points      = [POINT_A, POINT_B]
        self.idx         = 0
        self.waiting     = False
        self.dwell_start = None
        self.started     = False

        self.create_timer(2.0, self._start)   # espera inicial
        self.create_timer(0.1, self._loop)    # loop de control

        self.get_logger().info(
            f'Back-and-forth listo | '
            f'A=({POINT_A["x"]}, {POINT_A["y"]}, {POINT_A["z"]}) '
            f'B=({POINT_B["x"]}, {POINT_B["y"]}, {POINT_B["z"]})')

    # ── Arranque inicial ───────────────────────────────────────
    def _start(self):
        if not self.started:
            self.started = True
            self._send_target(self.points[self.idx])

    # ── Feedback del controller ────────────────────────────────
    def _state_cb(self, msg: JointTrajectoryControllerState):
        self.current_positions   = list(msg.feedback.positions)
        self.reference_positions = list(msg.reference.positions)

    # ── Loop principal ─────────────────────────────────────────
    def _loop(self):
        if not self.started:
            return
        if not self.current_positions or not self.reference_positions:
            return

        # Dwell: espera antes de mandar el siguiente punto
        if self.waiting:
            elapsed = (self.get_clock().now() - self.dwell_start).nanoseconds / 1e9
            if elapsed >= DWELL_TIME:
                self.waiting = False
                self.idx     = 1 - self.idx      # alterna 0↔1
                self._send_target(self.points[self.idx])
            return

        # Chequea si llegó al destino
        if self._reached_goal():
            target = self.points[self.idx]
            self.get_logger().info(
                f'✅ Llegó a punto {"A" if self.idx == 0 else "B"}: '
                f'({target["x"]}, {target["y"]}, {target["z"]}) '
                f'— esperando {DWELL_TIME}s...')
            self.waiting     = True
            self.dwell_start = self.get_clock().now()

    def _reached_goal(self) -> bool:
        if len(self.current_positions) != len(self.reference_positions):
            return False
        return all(
            abs(c - r) < POSITION_TOLERANCE
            for c, r in zip(self.current_positions, self.reference_positions)
        )

    # ── Publicar target ────────────────────────────────────────
    def _send_target(self, point: dict):
        msg = Pose()
        msg.position.x    = point['x']
        msg.position.y    = point['y']
        msg.position.z    = point['z']
        msg.orientation.y = point['pitch']
        self.pub_target.publish(msg)
        self.get_logger().info(
            f'→ Enviando punto {"A" if self.idx == 0 else "B"}: '
            f'({point["x"]}, {point["y"]}, {point["z"]}) '
            f'pitch={math.degrees(point["pitch"]):.1f}°')


def main(args=None):
    rclpy.init(args=args)
    node = ArmBackAndForth()
    rclpy.spin(node)
    node.destroy_node()
    rclpy.shutdown()


if __name__ == '__main__':
    main()