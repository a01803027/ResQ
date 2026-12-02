"""Real QR subprocess/lifecycle/ROS/WS test; never opens a camera.
Requires original camera+FastAPI+active HAZMAT; refuses to alter an existing QR.
Uses an isolated input topic for deterministic QR images after testing live camera.
"""
import asyncio
import base64
from collections import deque
import json
from pathlib import Path
import socket
import sys
import time

import cv2
import numpy as np
import uvicorn
import websockets
from cv_bridge import CvBridge
from lifecycle_msgs.srv import GetState, ChangeState
from rcl_interfaces.msg import Parameter, ParameterValue
from rcl_interfaces.srv import SetParameters
from sensor_msgs.msg import CompressedImage
from std_msgs.msg import String
from server_bridge.main import app
from server_bridge.hazmat_process import hazmat_process, qr_process
from server_bridge.ros2_bridge import get_ros2_node
from server_bridge.routes.ws_lifecycle import lifecycle_call


def qr_image(text):
    code = cv2.QRCodeEncoder_create().encode(text)
    code = cv2.copyMakeBorder(code, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255)
    return cv2.cvtColor(cv2.resize(code, (330, 330), interpolation=cv2.INTER_NEAREST), cv2.COLOR_GRAY2BGR)


async def main():
    sys.argv = [sys.argv[0], '--ros-args', '-r', '__node:=qr_integration_test_bridge']
    root = next(p for p in Path(__file__).resolve().parents if (p / '.venv').is_dir())
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level='warning'))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    report = {}
    try:
        deadline = time.monotonic() + 10
        while not server.started:
            assert not task.done() and time.monotonic() < deadline
            await asyncio.sleep(.05)
        node = get_ros2_node()
        probe = node.create_client(GetState, '/qr_lifecycle_node/get_state')
        try:
            await asyncio.sleep(2)
            assert not probe.service_is_ready(), 'Existing QR detector: test aborted without changing it'
        finally:
            node.destroy_client(probe)

        async def state(name, expected):
            result = await lifecycle_call(node, name, 'get_state', GetState, GetState.Request())
            assert result.current_state.id == expected, result

        async def transition(identifier):
            req = ChangeState.Request()
            req.transition.id = identifier
            assert (await lifecycle_call(node, 'qr_lifecycle_node', 'change_state', ChangeState, req)).success

        async def parameters(**values):
            req = SetParameters.Request()
            req.parameters = [Parameter(name=k, value=ParameterValue(
                type=4 if isinstance(v, str) else 3,
                **({'string_value': v} if isinstance(v, str) else {'double_value': v}))) for k, v in values.items()]
            result = await lifecycle_call(node, 'qr_lifecycle_node', 'set_parameters', SetParameters, req)
            assert all(r.successful for r in result.results)

        await state('hazmat_detection_node', 3)
        texts = deque(maxlen=100)
        images = deque(maxlen=100)
        node.create_subscription(String, '/codes/qr/data', lambda msg: texts.append(msg.data), 10)
        node.create_subscription(CompressedImage, '/codes/qr/compressed', lambda msg: images.append(msg), 10)
        publisher = node.create_publisher(CompressedImage, '/resq_test/qr/input', 1)
        async with websockets.connect(f'ws://127.0.0.1:{port}/ws/connection/lifecycle') as ws, websockets.connect('ws://127.0.0.1:8000/ws/connection/img/qr') as qr_ws, websockets.connect('ws://127.0.0.1:8000/ws/connection/img/raw') as raw_ws:
            async def control(action, name='qr_lifecycle_node', success=True):
                identifier = str(time.monotonic_ns())
                await ws.send(json.dumps({'type': action, 'request_id': identifier, 'data': {'node': name}}))
                result = json.loads(await asyncio.wait_for(ws.recv(), 72))
                assert result['request_id'] == identifier and result['success'] == success, result
                return result

            await control('vision_start')
            pid = qr_process.process.pid
            await state('qr_lifecycle_node', 3)
            assert sys.executable in Path(f'/proc/{pid}/cmdline').read_bytes().decode()
            payload = json.loads(await asyncio.wait_for(qr_ws.recv(), 15))
            assert payload['type'] == 'image_qr'
            assert cv2.imdecode(np.frombuffer(base64.b64decode(payload['data']), np.uint8), 1) is not None
            assert node.count_publishers('/camera/endo/compressed') == 1
            await control('vision_start')
            assert qr_process.process.pid == pid
            # Reuse HAZMAT without changing its state or owning its process.
            await control('vision_start', 'hazmat_detection_node')
            assert hazmat_process.process is None
            await state('hazmat_detection_node', 3)
            await control('vision_stop')
            await state('qr_lifecycle_node', 2)
            await asyncio.sleep(.3)
            count = len(images)
            await asyncio.sleep(.5)
            assert len(images) == count, 'QR continues publishing while inactive'
            await transition(2)
            await parameters(processing_hz=0.0)
            error = await control('vision_start', success=False)
            assert 'processing_hz' in error['error'] and 'configure' in error['error'], error
            await state('qr_lifecycle_node', 1)
            await parameters(processing_hz=5.0, input_topic='/resq_test/qr/input')
            await control('vision_start')
            assert qr_process.process.pid == pid
            await asyncio.sleep(.5)
            bridge = CvBridge()
            fixture = qr_image('KAUIL-QR-LOCAL-TEST')
            assert cv2.imwrite(str(root / 'docs/qr-test.png'), fixture)

            async def send_until(frame, expected, marker):
                msg = bridge.cv2_to_compressed_imgmsg(frame)
                msg.header.frame_id = marker
                msg.header.stamp.sec = 123
                texts.clear()
                images.clear()
                deadline = time.monotonic() + 12
                while not (set(expected).issubset(set(texts)) and any(m.header.frame_id == marker for m in images)):
                    assert time.monotonic() < deadline, (list(texts), len(images))
                    publisher.publish(msg)
                    await asyncio.sleep(.25)
                output = next(m for m in images if m.header.frame_id == marker)
                assert output.header.stamp.sec == 123
                annotated = bridge.compressed_imgmsg_to_cv2(output)
                assert np.any((annotated[:, :, 1].astype(int) - annotated[:, :, 0].astype(int)) > 80), 'Missing green annotations'

            await send_until(fixture, ['KAUIL-QR-LOCAL-TEST'], 'single_qr_test')
            multi = np.full((420, 800, 3), 255, np.uint8)
            multi[45:375, 25:355] = qr_image('KAUIL-QR-A')
            multi[45:375, 445:775] = qr_image('KAUIL-QR-B')
            await send_until(multi, ['KAUIL-QR-A', 'KAUIL-QR-B'], 'multi_qr_test')
            deadline = time.monotonic() + 10
            while True:
                assert time.monotonic() < deadline, 'No llega imagen QR anotada al WebSocket de producción'
                payload = json.loads(await asyncio.wait_for(qr_ws.recv(), 5))
                decoded = cv2.imdecode(np.frombuffer(base64.b64decode(payload['data']), np.uint8), 1)
                if decoded.shape == multi.shape:
                    assert np.any((decoded[:, :, 1].astype(int) - decoded[:, :, 0].astype(int)) > 80)
                    break
            assert json.loads(await asyncio.wait_for(raw_ws.recv(), 5))['type'] == 'image_raw'
            await control('vision_stop')
            await transition(2)
            await parameters(input_topic='/camera/endo/compressed')
            await control('vision_start')
            await state('qr_lifecycle_node', 3)
            await state('hazmat_detection_node', 3)
            assert node.count_publishers('/camera/endo/compressed') == 1
            await control('vision_stop')
            await transition(2)
            report = {'passed': True, 'qr_pid': pid, 'camera_qr_ws': True,
                      'fixture_annotated_production_ws': True, 'single_qr_ros_text': True, 'multi_qr_ros_text': True,
                      'annotated_jpeg_and_header': True, 'configure_error_to_ws': True,
                      'pause_resume_reconfigure': True, 'repeat_start_same_pid': True,
                      'raw_ws': True, 'hazmat_stays_active_external_process': True,
                      'camera_publishers': 1, 'qr_log': str(qr_process.log_path)}
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, 30)
        sock.close()
        if qr_process.process:
            assert qr_process.process.returncode is not None, 'Owned QR process still running'
    if report:
        report['test_process_closed'] = True
        (root / 'logs/qr-validation.json').write_text(json.dumps(report, indent=2) + '\n')
        print(json.dumps(report, indent=2))


if __name__ == '__main__':
    asyncio.run(main())
