"""
ROS2 Node: Arm Mode Manager (4-DOF — Dynamixel X430)

Modos de control:
  - JOINT      : ángulos directos por joint en grados (frame cinemático)
  - JOG        : velocidad cartesiana vía /cmd_vel/arm
      - cartesian: velocidad en world-frame XYZ + pitch
      - relative : velocidad rotada por q1 (X=adelante, Y=lateral)
  - TRAJECTORY : punto a punto cartesiano vía /arm_cartesian/target
                 (sin interpolación — envía el goal directo)
  - IDLE       : sin movimiento

Offsets de hardware:
  joint2_hardware = q2_cinematico + π
  joint3_hardware = q3_cinematico - π

Feedback : /arm_controller/controller_state  (JointTrajectoryControllerState, rad)
Salida   : /arm_controller/joint_trajectory  (JointTrajectory, rad con offsets)
           → sin velocidades, time_from_start fijo para todos los modos
"""

import math
import threading

import rclpy
from rclpy.node import Node
from rclpy.action import ActionClient
from builtin_interfaces.msg import Duration
from control_msgs.action import GripperCommand
from control_msgs.msg import JointTrajectoryControllerState
from geometry_msgs.msg import Pose, Twist
from std_msgs.msg import Bool, Float64MultiArray, String, Float64
from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint

JOINT_NAMES = ['joint1', 'joint2', 'joint3', 'joint4']

OFFSETS_HW_TO_KIN = {'q1': 0.0, 'q2': 0.0, 'q3': 0.0, 'q4': 0.0}
OFFSETS_KIN_TO_HW = {'q1': 0.0, 'q2': 0.0, 'q3': 0.0, 'q4': 0.0}

# Signo de cada joint: 1 = dirección correcta, -1 = invertido
JOINT_SIGN = {'q1': 1, 'q2': -1,    'q3': -1, 'q4': -1}

# Posiciones del gripper (metros)
GRIPPER_OPEN   =  0.019
GRIPPER_CLOSED = -0.010


def duration_from_sec(t: float) -> Duration:
    return Duration(sec=int(t), nanosec=int((t % 1.0) * 1e9))


# ============================================================
# Cinemática analítica 4-DOF
# ============================================================
class ArmKinematics4DOF:
    def __init__(self, l1, l2, l3, l4):
        self.l1, self.l2, self.l3, self.l4 = l1, l2, l3, l4

    def inverse(self, x, y, z, pitch) -> dict | None:
        """Devuelve {'q1'...'q4'} en GRADOS cinemáticos, o None."""
        q1 = math.atan2(y, x)
        a  = math.sqrt(x**2 + y**2) - self.l4 * math.cos(pitch)
        b  = z - self.l4 * math.sin(pitch) - self.l1
        d  = (a**2 + b**2 - self.l2**2 - self.l3**2) / (2 * self.l2 * self.l3)
        if abs(d) > 1.0:
            return None
        d  = max(-1.0, min(1.0, d))
        q3 = -math.atan2(math.sqrt(1.0 - d**2), d)
        q2 = (math.atan2(b, a) -
              math.atan2(self.l3 * math.sin(q3),
                         self.l2 + self.l3 * math.cos(q3)))
        q4 = pitch - q2 - q3
        return {
            'q1': math.degrees(q1), 'q2': math.degrees(q2),
            'q3': math.degrees(q3), 'q4': math.degrees(q4),
        }

    def forward(self, q1_deg, q2_deg, q3_deg, q4_deg) -> dict:
        """Devuelve {'x','y','z','pitch'} (m / rad)."""
        q1    = math.radians(q1_deg)
        q2    = math.radians(q2_deg)
        q3    = math.radians(q3_deg)
        q4    = math.radians(q4_deg)
        pitch = q2 + q3 + q4
        r     = (self.l2 * math.cos(q2) +
                 self.l3 * math.cos(q2 + q3) +
                 self.l4 * math.cos(pitch))
        return {
            'x':     r * math.cos(q1),
            'y':     r * math.sin(q1),
            'z':     (self.l1 + self.l2 * math.sin(q2) +
                      self.l3 * math.sin(q2 + q3) +
                      self.l4 * math.sin(pitch)),
            'pitch': pitch,
        }


# ============================================================
class ArmModeManager(Node):
    def __init__(self):
        super().__init__('arm_mode_manager')

        # --------------------------------------------------------
        # Parámetros
        # --------------------------------------------------------
        self.declare_parameter('l1', 0.077)
        self.declare_parameter('l2', 0.128)
        self.declare_parameter('l3', 0.124)
        self.declare_parameter('l4', 0.126)

        self.declare_parameter('move_time', 2.0)

        self.declare_parameter('jog_rate',        10.0)
        self.declare_parameter('max_linear_vel',   0.5)
        self.declare_parameter('max_angular_vel',  1.0)
        self.declare_parameter('deadzone',         0.001)
        self.declare_parameter('vel_timeout',      0.5)
        self.declare_parameter('default_jog_mode', 'cartesian')

        self.declare_parameter('home_q1', 0.0)
        self.declare_parameter('home_q2', 0.0)
        self.declare_parameter('home_q3', 0.0)
        self.declare_parameter('home_q4', 0.0)

        self.declare_parameter('x_min',     -1.0)
        self.declare_parameter('x_max',      1.0)
        self.declare_parameter('y_min',     -1.0)
        self.declare_parameter('y_max',      1.0)
        self.declare_parameter('z_min',     -1.0)
        self.declare_parameter('z_max',      1.0)
        self.declare_parameter('pitch_min', -1.57)
        self.declare_parameter('pitch_max',  1.57)

        self.declare_parameter('feedback_timeout', 5.0)
        self.declare_parameter('default_mode',     'idle')

        # -- leer --
        p = self.get_parameter
        l1 = p('l1').value;  l2 = p('l2').value
        l3 = p('l3').value;  l4 = p('l4').value

        self.move_time        = p('move_time').value
        self.jog_rate         = p('jog_rate').value
        self.max_lin_vel      = p('max_linear_vel').value
        self.max_ang_vel      = p('max_angular_vel').value
        self.deadzone         = p('deadzone').value
        self.vel_timeout      = p('vel_timeout').value
        self.jog_mode         = p('default_jog_mode').value

        self.home_joints = {
            'q1': p('home_q1').value, 'q2': p('home_q2').value,
            'q3': p('home_q3').value, 'q4': p('home_q4').value,
        }
        self.workspace = {
            'x_min':     p('x_min').value,   'x_max':     p('x_max').value,
            'y_min':     p('y_min').value,   'y_max':     p('y_max').value,
            'z_min':     p('z_min').value,   'z_max':     p('z_max').value,
            'pitch_min': p('pitch_min').value,
            'pitch_max': p('pitch_max').value,
        }
        self.feedback_timeout = p('feedback_timeout').value
        default_mode          = p('default_mode').value

        self.kin    = ArmKinematics4DOF(l1, l2, l3, l4)
        self.jog_dt = 1.0 / self.jog_rate

        # --------------------------------------------------------
        # Estado
        # --------------------------------------------------------
        self.mode        = default_mode
        self.initialized = False

        self.current_joints: dict[str, float | None] = {
            'q1': None, 'q2': None, 'q3': None, 'q4': None,
        }
        self.current_pose: dict | None = None

        # Jog
        self.cmd_vx = self.cmd_vy = self.cmd_vz = self.cmd_vpitch = 0.0
        self.last_cmd_time = self.get_clock().now()

        # Gripper — evita reenviar el mismo comando continuamente
        self._last_gripper_cmd: float | None = None

        # --------------------------------------------------------
        # Action client — gripper
        # --------------------------------------------------------
        self._gripper_client = ActionClient(
            self, GripperCommand, '/gripper_controller/gripper_cmd')

        # --------------------------------------------------------
        # Subscribers
        # --------------------------------------------------------
        self.create_subscription(
            JointTrajectoryControllerState,
            '/arm_controller/controller_state',
            self._feedback_cb, 10)

        self.create_subscription(String,  '/arm_mode/set',          self.cb_set_mode,    10)
        self.create_subscription(String,  '/arm_jog/mode',          self.cb_jog_mode,    10)
        self.create_subscription(Twist,   '/cmd_vel/arm',           self.cb_cmd_vel,     10)
        self.create_subscription(Pose,    '/arm_cartesian/target',  self.cb_target,      10)
        self.create_subscription(Bool,    '/arm_cartesian/go_home', self.cb_go_home,     10)
        self.create_subscription(Float64, '/arm_teleop/gripper',    self.cb_gripper,     10)
        self.create_subscription(
            Float64MultiArray, '/arm_joints/target', self.cb_joint_target, 10)

        # --------------------------------------------------------
        # Publishers
        # --------------------------------------------------------
        self.pub_traj = self.create_publisher(
            JointTrajectory, '/arm_controller/joint_trajectory', 10)

        self.pub_joints_current = self.create_publisher(
            Float64MultiArray, '/arm_joints/current', 10)
        self.pub_mode     = self.create_publisher(String, '/arm_mode/current',          10)
        self.pub_jog_mode = self.create_publisher(String, '/arm_jog/mode/current',      10)
        self.pub_pose     = self.create_publisher(Pose,   '/arm_cartesian/current_pose', 10)

        # --------------------------------------------------------
        # Timers
        # --------------------------------------------------------
        self.create_timer(self.jog_dt, self.jog_loop)
        self.create_timer(0.1, self.publish_status)

        self.init_start_time = self.get_clock().now()
        self.init_timer = self.create_timer(0.1, self._check_init)

        self.get_logger().info(
            f'Arm mode manager (4-DOF) | modo: {default_mode} | '
            f'move_time={self.move_time}s')

    # ============================================================
    # OFFSETS — única fuente de verdad para la transformación
    # ============================================================
    @staticmethod
    def _hw_rad_to_kin_deg(key: str, hw_rad: float) -> float:
        """Hardware (rad) → cinemático (grados)."""
        return JOINT_SIGN[key] * math.degrees(hw_rad) + OFFSETS_HW_TO_KIN[key]

    @staticmethod
    def _kin_deg_to_hw_rad(key: str, kin_deg: float) -> float:
        """Cinemático (grados) → hardware (rad)."""
        return JOINT_SIGN[key] * math.radians(kin_deg) + math.radians(OFFSETS_KIN_TO_HW[key])

    # ============================================================
    # FEEDBACK
    # ============================================================
    def _feedback_cb(self, msg: JointTrajectoryControllerState):
        for i, _ in enumerate(msg.joint_names):
            key = f'q{i + 1}'
            if key in self.current_joints and i < len(msg.feedback.positions):
                self.current_joints[key] = self._hw_rad_to_kin_deg(
                    key, msg.feedback.positions[i]
                )
        if self.initialized:
            self._update_pose_from_joints()

    # ============================================================
    # INICIALIZACIÓN
    # ============================================================
    def _check_init(self):
        if all(v is not None for v in self.current_joints.values()):
            self._update_pose_from_joints()
            self.initialized = True
            self.init_timer.cancel()
            j = self.current_joints
            self.get_logger().info(
                f' Inicializado: '
                f'q=({j["q1"]:.1f}°, {j["q2"]:.1f}°, '
                f'{j["q3"]:.1f}°, {j["q4"]:.1f}°) | '
                f'xyz=({self.current_pose["x"]:.3f}, '
                f'{self.current_pose["y"]:.3f}, '
                f'{self.current_pose["z"]:.3f})')
            return

        elapsed = (self.get_clock().now() - self.init_start_time).nanoseconds / 1e9
        if elapsed > self.feedback_timeout:
            missing = [k for k, v in self.current_joints.items() if v is None]
            self.get_logger().warn(f' Timeout. Joints sin feedback: {missing}. Usando ceros.')
            for k in self.current_joints:
                if self.current_joints[k] is None:
                    self.current_joints[k] = 0.0
            self._update_pose_from_joints()
            self.initialized = True
            self.init_timer.cancel()

    def _update_pose_from_joints(self):
        fk = self.kin.forward(
            self.current_joints['q1'], self.current_joints['q2'],
            self.current_joints['q3'], self.current_joints['q4'],
        )
        self.current_pose = {
            'x': fk['x'], 'y': fk['y'],
            'z': fk['z'], 'pitch': fk['pitch'],
        }

    def _sync_pose_from_feedback(self):
        self._update_pose_from_joints()
        self.get_logger().info(
            f'Pose: ({self.current_pose["x"]:.3f}, '
            f'{self.current_pose["y"]:.3f}, '
            f'{self.current_pose["z"]:.3f}) '
            f'pitch={math.degrees(self.current_pose["pitch"]):.1f}°')

    # ============================================================
    # CAMBIO DE MODO
    # ============================================================
    def cb_set_mode(self, msg: String):
        new_mode = msg.data.strip().lower()
        if new_mode not in ('joint', 'jog', 'trajectory', 'idle'):
            self.get_logger().warn(
                f'Modo desconocido: "{new_mode}". '
                f'Usa: joint | jog | trajectory | idle')
            return
        if not self.initialized:
            self.get_logger().warn('Aún no inicializado.')
            return
        if new_mode == self.mode:
            return

        old_mode = self.mode
        if old_mode == 'jog':
            self.cmd_vx = self.cmd_vy = self.cmd_vz = self.cmd_vpitch = 0.0

        self._sync_pose_from_feedback()
        self.mode = new_mode
        self.get_logger().info(f' Modo: {old_mode} → {new_mode}')

    def cb_jog_mode(self, msg: String):
        mode = msg.data.strip().lower()
        if mode not in ('cartesian', 'relative', 'joint4'):
            self.get_logger().warn(f'Sub-modo desconocido: "{mode}". Usa: cartesian | relative | joint4')
            return
        if mode == self.jog_mode:
            return
        if self.initialized:
            self._sync_pose_from_feedback()
        self.jog_mode = mode
        self.get_logger().info(f' Jog sub-modo: {self.jog_mode}')

    # ============================================================
    # GRIPPER
    # ============================================================
    def cb_gripper(self, msg: Float64):
        value = msg.data
        if value == 0.0:
            return
        position = GRIPPER_OPEN if value > 0.0 else GRIPPER_CLOSED
        if self._last_gripper_cmd == position:
            return
        self._last_gripper_cmd = position
        if not self._gripper_client.wait_for_server(timeout_sec=0.5):
            self.get_logger().warn('Gripper action server no disponible.')
            return
        goal = GripperCommand.Goal()
        goal.command.position = position
        goal.command.max_effort = 0.3
        label = 'ABIERTO' if position == GRIPPER_OPEN else 'CERRADO'
        self.get_logger().info(f'[GRIPPER] -> {label} ({position:.3f} m)')
        self._gripper_client.send_goal_async(goal)

    # ============================================================
    # MODO JOINT
    # ============================================================
    def cb_joint_target(self, msg: Float64MultiArray):
        """
        [q1, q2, q3, q4] en GRADOS cinemáticos.

        ros2 topic pub --once /arm_joints/target \
          std_msgs/msg/Float64MultiArray "{data: [0.0, 45.0, -90.0, 30.0]}"
        """
        if self.mode != 'joint':
            self.get_logger().warn('Cambia a modo joint primero: /arm_mode/set "{data: joint}"')
            return
        if not self.initialized:
            return
        if len(msg.data) < 4:
            self.get_logger().warn(f'Se esperan 4 valores, recibidos: {len(msg.data)}')
            return

        result = {
            'q1': msg.data[0], 'q2': msg.data[1],
            'q3': msg.data[2], 'q4': msg.data[3],
        }
        self.get_logger().info(
            f'[JOINT] q1={result["q1"]:.1f}° q2={result["q2"]:.1f}° '
            f'q3={result["q3"]:.1f}° q4={result["q4"]:.1f}°')

        self._publish_joints(result)
        self.current_joints.update(result)
        self._update_pose_from_joints()

    # ============================================================
    # MODO JOG
    # ============================================================
    def cb_cmd_vel(self, msg: Twist):
        if self.mode != 'jog':
            return
        self.cmd_vx     = self._clamp(msg.linear.x,  -self.max_lin_vel, self.max_lin_vel)
        self.cmd_vy     = self._clamp(msg.linear.y,  -self.max_lin_vel, self.max_lin_vel)
        self.cmd_vz     = self._clamp(msg.linear.z,  -self.max_lin_vel, self.max_lin_vel)
        self.cmd_vpitch = self._clamp(msg.angular.y, -self.max_ang_vel, self.max_ang_vel)
        self.last_cmd_time = self.get_clock().now()

    def jog_loop(self):
        if self.mode != 'jog' or not self.initialized:
            return
        elapsed = (self.get_clock().now() - self.last_cmd_time).nanoseconds / 1e9
        if elapsed > self.vel_timeout:
            return
        total = (abs(self.cmd_vx) + abs(self.cmd_vy) +
                 abs(self.cmd_vz)  + abs(self.cmd_vpitch))
        if total < self.deadzone:
            return
        if self.jog_mode == 'relative':
            self._jog_relative()
        elif self.jog_mode == 'joint4':
            self._jog_joint4()
        else:
            self._jog_cartesian()
            
    def _jog_joint4(self):
        new_q4 = self.current_joints['q4'] + math.degrees(self.cmd_vpitch * self.jog_dt)
        result = {
            'q1': self.current_joints['q1'],
            'q2': self.current_joints['q2'],
            'q3': self.current_joints['q3'],
            'q4': new_q4
        }
        self._publish_joints(result, time_sec=self.jog_dt * 1.5)
        self.current_joints.update(result)
        self._update_pose_from_joints()

    def _jog_cartesian(self):
        new_x     = self.current_pose['x']     + self.cmd_vx     * self.jog_dt
        new_y     = self.current_pose['y']     + self.cmd_vy     * self.jog_dt
        new_z     = self.current_pose['z']     + self.cmd_vz     * self.jog_dt
        new_pitch = self.current_pose['pitch'] + self.cmd_vpitch * self.jog_dt
        new_x     = self._clamp(new_x,     self.workspace['x_min'], self.workspace['x_max'])
        new_y     = self._clamp(new_y,     self.workspace['y_min'], self.workspace['y_max'])
        new_z     = self._clamp(new_z,     self.workspace['z_min'], self.workspace['z_max'])
        new_pitch = self._clamp(new_pitch, self.workspace['pitch_min'], self.workspace['pitch_max'])
        result = self.kin.inverse(new_x, new_y, new_z, new_pitch)
        if result is None:
            return
        self._publish_joints(result, time_sec=self.jog_dt * 1.5)
        self.current_pose   = {'x': new_x, 'y': new_y, 'z': new_z, 'pitch': new_pitch}
        self.current_joints.update(result)

    def _jog_relative(self):
        q1_rad   = math.radians(self.current_joints['q1'])
        cos_q1   = math.cos(q1_rad)
        sin_q1   = math.sin(q1_rad)
        world_vx = self.cmd_vx * cos_q1 - self.cmd_vy * sin_q1
        world_vy = self.cmd_vx * sin_q1 + self.cmd_vy * cos_q1
        new_x     = self.current_pose['x']     + world_vx        * self.jog_dt
        new_y     = self.current_pose['y']     + world_vy        * self.jog_dt
        new_z     = self.current_pose['z']     + self.cmd_vz     * self.jog_dt
        new_pitch = self.current_pose['pitch'] + self.cmd_vpitch * self.jog_dt
        new_x     = self._clamp(new_x,     self.workspace['x_min'], self.workspace['x_max'])
        new_y     = self._clamp(new_y,     self.workspace['y_min'], self.workspace['y_max'])
        new_z     = self._clamp(new_z,     self.workspace['z_min'], self.workspace['z_max'])
        new_pitch = self._clamp(new_pitch, self.workspace['pitch_min'], self.workspace['pitch_max'])
        result = self.kin.inverse(new_x, new_y, new_z, new_pitch)
        if result is None:
            return
        self._publish_joints(result, time_sec=self.jog_dt * 1.5)
        self.current_pose   = {'x': new_x, 'y': new_y, 'z': new_z, 'pitch': new_pitch}
        self.current_joints.update(result)

    # ============================================================
    # MODO TRAJECTORY — IK directo, sin interpolación
    # ============================================================
    def cb_target(self, msg: Pose):
        """
        ros2 topic pub --once /arm_cartesian/target geometry_msgs/msg/Pose "{
          position: {x: 0.2, y: 0.0, z: 0.15},
          orientation: {y: 0.0}
        }"
        """
        if self.mode != 'trajectory':
            self.get_logger().warn('Cambia a modo trajectory: /arm_mode/set "{data: trajectory}"')
            return
        if not self.initialized:
            return

        x     = msg.position.x
        y     = msg.position.y
        z     = msg.position.z
        pitch = msg.orientation.y   # rad

        result = self.kin.inverse(x, y, z, pitch)
        if result is None:
            self.get_logger().warn(
                f'Pose inalcanzable: ({x:.3f}, {y:.3f}, {z:.3f}) '
                f'pitch={math.degrees(pitch):.1f}°')
            return

        self.get_logger().info(
            f'[TRAJ] → ({x:.3f}, {y:.3f}, {z:.3f}) '
            f'pitch={math.degrees(pitch):.1f}° | '
            f'q=({result["q1"]:.1f}°, {result["q2"]:.1f}°, '
            f'{result["q3"]:.1f}°, {result["q4"]:.1f}°)')

        self._publish_joints(result)
        self.current_joints.update(result)
        self.current_pose = {'x': x, 'y': y, 'z': z, 'pitch': pitch}

    def cb_go_home(self, msg: Bool):
        """
        ros2 topic pub --once /arm_cartesian/go_home std_msgs/msg/Bool "{data: true}"
        """
        if not msg.data or self.mode != 'trajectory':
            return
        home_fk = self.kin.forward(
            self.home_joints['q1'], self.home_joints['q2'],
            self.home_joints['q3'], self.home_joints['q4'],
        )
        target = Pose()
        target.position.x    = home_fk['x']
        target.position.y    = home_fk['y']
        target.position.z    = home_fk['z']
        target.orientation.y = home_fk['pitch']
        self.get_logger().info(' Yendo a home...')
        self.cb_target(target)

    # ============================================================
    # PUBLICACIÓN — un solo punto, sin velocidades
    # ============================================================
    def _publish_joints(self, ik_result: dict, time_sec: float = None):
        msg             = JointTrajectory()
        msg.joint_names = JOINT_NAMES
        pt = JointTrajectoryPoint()
        pt.positions = [
            self._kin_deg_to_hw_rad('q1', ik_result['q1']),
            self._kin_deg_to_hw_rad('q2', ik_result['q2']),
            self._kin_deg_to_hw_rad('q3', ik_result['q3']),
            self._kin_deg_to_hw_rad('q4', ik_result['q4']),
        ]
        t = time_sec if time_sec is not None else self.move_time
        pt.time_from_start = duration_from_sec(t)
        msg.points = [pt]
        self.pub_traj.publish(msg)

    # ============================================================
    # STATUS
    # ============================================================
    def publish_status(self):
        mode_msg = String(); mode_msg.data = self.mode
        self.pub_mode.publish(mode_msg)

        jog_msg = String(); jog_msg.data = self.jog_mode
        self.pub_jog_mode.publish(jog_msg)

        if self.current_pose:
            pose = Pose()
            pose.position.x    = self.current_pose['x']
            pose.position.y    = self.current_pose['y']
            pose.position.z    = self.current_pose['z']
            pose.orientation.y = self.current_pose['pitch']
            self.pub_pose.publish(pose)

        if all(v is not None for v in self.current_joints.values()):
            jc = Float64MultiArray()
            jc.data = [
                self.current_joints['q1'], self.current_joints['q2'],
                self.current_joints['q3'], self.current_joints['q4'],
            ]
            self.pub_joints_current.publish(jc)

    @staticmethod
    def _clamp(val, lo, hi):
        return max(lo, min(hi, val))


def main(args=None):
    rclpy.init(args=args)
    node = ArmModeManager()
    rclpy.spin(node)
    node.destroy_node()
    rclpy.shutdown()


if __name__ == '__main__':
    main()
