"""Real WS -> subprocess -> ROS lifecycle test on a private temporary HTTP port.
Requires existing camera + FastAPI on 8000 and NO pre-existing HAZMAT node.
Closes only its own server/child. Run with resq/.venv and ROS workspace sourced.
"""
import asyncio
import json
from pathlib import Path
import socket
import signal
import sys
import time

import uvicorn
import websockets
from lifecycle_msgs.srv import GetState, ChangeState
from rcl_interfaces.msg import Parameter, ParameterValue
from rcl_interfaces.srv import SetParameters
from server_bridge.main import app
from server_bridge.hazmat_process import hazmat_process
from server_bridge.ros2_bridge import get_ros2_node


async def main():
    # Unique bridge name; no duplicate of the running production bridge.
    sys.argv = [sys.argv[0], '--ros-args', '-r', '__node:=hazmat_start_test_bridge']
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level='warning'))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    child_pid = None
    external = None
    report = {}
    try:
        deadline = time.monotonic() + 10
        while not server.started:
            assert not task.done(), 'Temporary server failed'
            assert time.monotonic() < deadline
            await asyncio.sleep(.05)
        node = get_ros2_node()
        # Refuse to alter an externally running detector.
        discovery = node.create_client(GetState, '/hazmat_detection_node/get_state')
        try:
            await asyncio.sleep(2)
            assert not discovery.service_is_ready(), 'Existing detector: test aborted without changing it'
        finally:
            node.destroy_client(discovery)

        async def call(kind, service, request):
            client = node.create_client(kind, '/hazmat_detection_node/' + service)
            try:
                future = client.call_async(request)
                deadline = time.monotonic() + 10
                while not future.done():
                    assert time.monotonic() < deadline, service
                    await asyncio.sleep(.05)
                return future.result()
            finally:
                node.destroy_client(client)

        async def state(expected):
            result = await call(GetState, 'get_state', GetState.Request())
            assert result.current_state.id == expected, result

        async def transition(identifier):
            request = ChangeState.Request()
            request.transition.id = identifier
            assert (await call(ChangeState, 'change_state', request)).success

        async def model_path(value):
            request = SetParameters.Request()
            request.parameters = [Parameter(name='model_path', value=ParameterValue(type=4, string_value=str(value)))]
            assert (await call(SetParameters, 'set_parameters', request)).results[0].successful

        async with websockets.connect(f'ws://127.0.0.1:{port}/ws/connection/lifecycle') as ws, websockets.connect('ws://127.0.0.1:8000/ws/connection/img/raw') as raw:
            async def start(identifier, success=True):
                started = time.monotonic()
                await ws.send(json.dumps({'type': 'vision_start', 'request_id': identifier,
                                          'data': {'node': 'hazmat_detection_node'}}))
                result = json.loads(await asyncio.wait_for(ws.recv(), 72))
                assert result['request_id'] == identifier, result
                assert result['success'] == success, result
                assert time.monotonic() - started < 70
                return result

            # A real external detector with a mismatched name must not be killed
            # or duplicated; its missing expected service must yield a bounded error.
            external = await asyncio.create_subprocess_exec(
                sys.executable, '-m', 'resQ_cem.hazmat_detection', '--ros-args',
                '-r', '__node:=hazmat_wrong_name_test',
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
            error = await start('external-wrong-name', False)
            assert str(external.pid) in error['error'], error
            assert external.returncode is None
            assert hazmat_process.process is None, 'Must not duplicate an existing detector'
            external.send_signal(signal.SIGINT)
            await asyncio.wait_for(external.wait(), 10)
            external = None
            await start('cold-start')
            child_pid = hazmat_process.process.pid
            await state(3)
            command = Path(f'/proc/{child_pid}/cmdline').read_bytes().replace(b'\0', b' ').decode()
            assert f'{sys.executable} -m resQ_cem.hazmat_detection' in command, command
            assert 'Inferencia verificada en ' in hazmat_process.log_path.read_text()
            assert node.count_publishers('/camera/endo/compressed') == 1
            assert node.count_publishers('/detection/hazmat/compressed') == 1
            await start('repeat-start')
            assert hazmat_process.process.pid == child_pid
            await transition(4)
            await state(2)
            await start('resume-start')
            await state(3)
            assert hazmat_process.process.pid == child_pid
            await transition(4)
            await transition(2)
            await state(1)
            await model_path('/nonexistent-hazmat-test/best.pt')
            error = await start('invalid-model', False)
            assert 'configure' in error['error'] and '/nonexistent-hazmat-test/best.pt' in error['error'], error
            await state(1)
            root = next(p for p in Path(__file__).resolve().parents if (p / '.venv').is_dir())
            await model_path(root / 'ros2_ws/src/resQ_cem/resQ_cem/weights/best.pt')
            await start('recover-start')
            await state(3)
            assert json.loads(await asyncio.wait_for(raw.recv(), 5))['type'] == 'image_raw'
            await transition(4)
            await transition(2)
            report = {'passed': True, 'cold_start_pid': child_pid, 'command': command,
                      'model_warmup': True, 'repeat_start_same_pid': True,
                      'pause_resume': True, 'real_configure_error_to_ws': True,
                      'recovery_after_error': True, 'camera_publishers': 1,
                      'external_wrong_name_error_no_duplicate': True,
                      'raw_ws': True, 'detector_log': str(hazmat_process.log_path)}
    finally:
        if external is not None and external.returncode is None:
            external.send_signal(signal.SIGINT)
            await asyncio.wait_for(external.wait(), 10)
        server.should_exit = True
        await asyncio.wait_for(task, 30)
        sock.close()
        if child_pid:
            assert hazmat_process.process.returncode is not None, 'Owned test child still running'
            report['owned_child_closed'] = True
    if report:
        root = next(p for p in Path(__file__).resolve().parents if (p / '.venv').is_dir())
        (root / 'logs/hazmat-start-validation.json').write_text(json.dumps(report, indent=2) + '\n')
        print(json.dumps(report, indent=2))


if __name__ == '__main__':
    asyncio.run(main())
