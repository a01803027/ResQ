"""Supervisa exclusivamente los procesos hijos de este arranque."""
import argparse
import asyncio
import base64
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
LOGS = ROOT / 'logs'
API_PORT = 8000
WEB_PORT = 5173
TOPIC = '/camera/endo/compressed'


def camera_index(value):
    index = str(value).removeprefix('/dev/video')
    if not index.isascii() or not index.isdecimal():
        raise argparse.ArgumentTypeError('Usa un índice o /dev/videoN.')
    return int(index)


def check_port(port):
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(('127.0.0.1', port))
        except OSError as exc:
            raise RuntimeError(f'Puerto {port} ocupado o inaccesible. Revisa ss -ltnp.') from exc


def need_camera(index):
    import rclpy
    device = Path(f'/dev/video{index}')
    if not device.is_char_device():
        raise RuntimeError(f'{device} ausente. Selecciona --camera N o usa --no-camera.')
    if not os.access(device, os.R_OK | os.W_OK):
        raise RuntimeError(f'Sin permiso de acceso a {device}.')
    rclpy.init(args=[])
    node = rclpy.create_node(f'resq_camera_check_{os.getpid()}')
    try:
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            rclpy.spin_once(node, timeout_sec=0.1)
        publishers = node.get_publishers_info_by_topic(TOPIC)
        names = node.get_node_names()
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
    users = subprocess.run(['fuser', str(device)], capture_output=True, text=True)
    if users.returncode not in (0, 1) or (users.returncode and users.stderr.strip()):
        raise RuntimeError(f'Error comprobando {device}: {users.stderr.strip()}')
    # Reutilizar sólo el publicador local del dispositivo elegido.
    if (len(publishers) == 1 and publishers[0].node_name == 'webcam_publisher'
            and publishers[0].topic_type == 'sensor_msgs/msg/CompressedImage'):
        for pid in users.stdout.split():
            try:
                args = Path('/proc', pid, 'cmdline').read_bytes().split(b'\0')
            except OSError:
                continue
            if b'resQ_cem.cam_publisher' in args or any(a.endswith(b'/cam_publisher') for a in args):
                print(f'Reutilizando cámara {device}, PID {pid}.')
                return False
    if publishers or 'webcam_publisher' in names or users.returncode == 0:
        raise RuntimeError(f'{device} o {TOPIC} ya en uso. Publicadores: {len(publishers)}, PID en dispositivo: {users.stdout.strip() or "ninguno"}.')
    return True


def launch(children, name, command, cwd=ROOT):
    log = LOGS / f'{name}.log'
    with log.open('ab') as output:
        proc = subprocess.Popen(command, cwd=cwd, stdin=subprocess.DEVNULL,
                                stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
    children[name] = proc
    print(f'{name}: PID {proc.pid}, {log}')


def check_children(children):
    for name, child in children.items():
        if child.poll() is not None:
            log = LOGS / f'{name}.log'
            with log.open('rb') as stream:
                stream.seek(max(0, log.stat().st_size - 3000))
                tail = stream.read().decode(errors='replace')
            raise RuntimeError(f'{name} terminó ({child.returncode}). {log}\n{tail}')


def wait_http(children, url, check):
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        check_children(children)
        try:
            with urlopen(url, timeout=1) as response:
                if check(response.read()):
                    return
        except (URLError, TimeoutError, ConnectionError):
            pass
        time.sleep(0.2)
    raise RuntimeError(f'Sin respuesta válida en {url}. Revisa {LOGS}.')


async def verify_raw():
    import cv2
    import numpy as np
    from websockets.asyncio.client import connect
    async with asyncio.timeout(12):
        async with connect(f'ws://127.0.0.1:{API_PORT}/ws/connection/img/raw', max_size=16 * 1024 * 1024) as ws:
            message = json.loads(await ws.recv())
            frame = cv2.imdecode(np.frombuffer(base64.b64decode(message['data'], validate=True), np.uint8), 1)
            if message['type'] != 'image_raw' or frame is None:
                raise RuntimeError('El WebSocket Raw entregó una imagen inválida.')
            print(f'Raw Camera verificada: {frame.shape[1]} × {frame.shape[0]}.')


def stop(children):
    for name, proc in reversed(children.items()):
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT if name == 'cam_publisher' else signal.SIGTERM)
    for name, proc in children.items():
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            print(f'{name} PID {proc.pid} sigue cerrándose. Consulta {LOGS}.', file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description='Kauil local. Ctrl+C cierra los procesos de esta sesión.')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--camera', type=camera_index, default=2, metavar='N')
    group.add_argument('--no-camera', action='store_true', help='Inicia sólo la interfaz y el puente.')
    options = parser.parse_args()
    children = {}
    with socket.socket(socket.AF_UNIX) as session, socket.socket(socket.AF_UNIX) as lock:
        try:
            session.bind(f'\0resq-web-127.0.0.1-{API_PORT}')
        except OSError as exc:
            raise RuntimeError('Ya hay una sesión de start.sh en ese puerto.') from exc
        check_port(API_PORT)
        check_port(WEB_PORT)
        if not options.no_camera:
            try:
                lock.bind(f'\0resq-camera-{options.camera}')
            except OSError as exc:
                raise RuntimeError('Otro arranque de ResQ está usando esa cámara.') from exc
        camera = not options.no_camera and need_camera(options.camera)
        try:
            if camera:
                launch(children, 'cam_publisher', [sys.executable, '-u', '-m', 'resQ_cem.cam_publisher',
                                                   '--ros-args', '-p', f'device_id:={options.camera}'])
            launch(children, 'fastapi', [sys.executable, '-u', '-m', 'uvicorn', 'server_bridge.main:app',
                                         '--host', '127.0.0.1', '--port', str(API_PORT)])
            api = f'http://127.0.0.1:{API_PORT}'
            wait_http(children, api + '/healthz', lambda body: json.loads(body).get('ok') is True)
            launch(children, 'vite', ['node', 'node_modules/vite/bin/vite.js', '--host', '127.0.0.1',
                                      '--port', str(WEB_PORT), '--strictPort'], ROOT / 'kauil_interface')
            web = f'http://127.0.0.1:{WEB_PORT}'
            wait_http(children, web, lambda body: b'/src/main.tsx' in body)
            if not options.no_camera:
                try:
                    asyncio.run(verify_raw())
                except TimeoutError as exc:
                    raise RuntimeError(f'Sin imágenes Raw tras 12 s. Revisa {LOGS}.') from exc
            print(f'Interfaz {web}/cameras   FastAPI {api}/healthz   Ctrl+C para detener.')
            while True:
                check_children(children)
                time.sleep(0.5)
        finally:
            stop(children)


if __name__ == '__main__':
    def interrupt(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupt)
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (OSError, RuntimeError, ValueError) as error:
        sys.exit(f'Error: {error}')
