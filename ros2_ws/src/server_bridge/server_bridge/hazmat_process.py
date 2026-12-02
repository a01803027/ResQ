"""Own only the detector started by this backend; never start camera/hardware."""
import asyncio
import os
from pathlib import Path
import signal
from datetime import datetime


class HazmatProcess:
    node_name = 'hazmat_detection_node'
    module = 'resQ_cem.hazmat_detection'
    executable = 'hazmat_detection'
    label = 'HAZMAT'
    log_key = 'hazmat'

    def __init__(self):
        self.process = None
        self.log_path = None
        self.lock = asyncio.Lock()

    def diagnostic(self):
        if self.log_path and self.log_path.exists():
            tail = self.log_path.read_text(errors='replace')[-3000:]
            return f'Log: {self.log_path}\n{tail}'
        return 'No hay log del detector administrado por este backend.'

    def external_detector_pid(self):
        # An external detector may still be importing torch before ROS services exist.
        # Do not start a competing process in that interval.
        for entry in Path('/proc').iterdir():
            if not entry.name.isdigit():
                continue
            try:
                args = (entry / 'cmdline').read_bytes().split(b'\0')
                if self.module.encode() in args or any(
                    arg.endswith(('/' + self.executable).encode()) for arg in args):
                    environ = (entry / 'environ').read_bytes().split(b'\0')
                    domain = next((v.split(b'=', 1)[1] for v in environ
                                   if v.startswith(b'ROS_DOMAIN_ID=')), b'0')
                    if domain == os.environ.get('ROS_DOMAIN_ID', '0').encode():
                        return int(entry.name)
            except (OSError, PermissionError):
                continue
        return None

    async def ensure_running(self, node):
        from lifecycle_msgs.srv import GetState
        # The caller holds lock through startup AND lifecycle transitions.
        client = node.create_client(GetState, f'/{self.node_name}/get_state')
        try:
            # Reuse externally started detectors, without taking ownership.
            for _ in range(20):
                if client.service_is_ready():
                    return
                await asyncio.sleep(.1)
            external_pid = None
            if self.process is None or self.process.returncode is not None:
                external_pid = self.external_detector_pid()
            if (self.process is None or self.process.returncode is not None) and external_pid is None:
                root = next((p for p in Path(__file__).resolve().parents
                             if (p / '.venv/bin/python').is_file()
                             and (p / 'ros2_ws/src/resQ_cem').is_dir()), None)
                if root is None:
                    raise RuntimeError('No se encontró el entorno del proyecto; inicia el puente con start.sh.')
                python = root / '.venv/bin/python'
                env = os.environ.copy()
                env.update(YOLO_CONFIG_DIR=str(root / '.venv/yolo-config'),
                           MPLCONFIGDIR=str(root / '.venv/matplotlib'),
                           YOLO_AUTOINSTALL='false', PYTHONUNBUFFERED='1')
                log_dir = root / 'logs' / self.log_key
                log_dir.mkdir(parents=True, exist_ok=True)
                self.log_path = log_dir / f"detector-{datetime.now():%Y%m%d-%H%M%S-%f}.log"
                with self.log_path.open('a') as output:
                    self.process = await asyncio.create_subprocess_exec(
                        str(python), '-m', self.module,
                        cwd=str(root), env=env, stdout=output, stderr=output,
                        start_new_session=True)
            deadline = asyncio.get_running_loop().time() + 20
            while not client.service_is_ready():
                if external_pid is None and self.process.returncode is not None:
                    raise RuntimeError(f'{self.label} terminó con código {self.process.returncode}. {self.diagnostic()}')
                if asyncio.get_running_loop().time() >= deadline:
                    raise TimeoutError(f'{self.label} no ofrece /{self.node_name}/get_state tras 20 s. '
                                       f'PID externo: {external_pid}. No se inició otro detector. {self.diagnostic()}')
                await asyncio.sleep(.1)
        finally:
            node.destroy_client(client)

    async def close(self):
        # Only a child created here, never an existing external detector.
        if self.process and self.process.returncode is None:
            try:
                self.process.send_signal(signal.SIGINT)
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(self.process.wait(), 10)
            except asyncio.TimeoutError:
                # Leave it alive rather than forcibly terminate a CUDA operation.
                print(f'{self.label} PID {self.process.pid} sigue vivo; revisar {self.log_path}')


hazmat_process = HazmatProcess()


class QRProcess(HazmatProcess):
    node_name = 'qr_lifecycle_node'
    module = 'resQ_cem.qr_detection'
    executable = 'qr_detection'
    label = 'QR'
    log_key = 'qr'


qr_process = QRProcess()
