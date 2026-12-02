"""Temporary detector only; subscribes to the existing camera, never opens hardware.
Run with resq/.venv after sourcing ROS and the workspace. FastAPI must be running.
"""
import asyncio
import base64
import json
import threading
import time

import cv2
import numpy as np
import rclpy
from rclpy.executors import SingleThreadedExecutor
from rclpy.lifecycle import TransitionCallbackReturn as Return
from lifecycle_msgs.srv import ChangeState, GetState
from sensor_msgs.msg import CompressedImage
import websockets
from resQ_cem.hazmat_detection import HazmatDetectionNode
from server_bridge.routes.ws_lifecycle import ensure_active


async def main():
    rclpy.init()
    node = HazmatDetectionNode()
    probe = rclpy.create_node('hazmat_integration_probe')
    executor = SingleThreadedExecutor()
    executor.add_node(node)
    executor.add_node(probe)
    thread = threading.Thread(target=executor.spin)
    thread.start()
    counts = {'inference': 0, 'detections': 0, 'ros_output': 0}
    original = node.run_inference

    def inference(frame):
        result = original(frame)
        counts['inference'] += 1
        counts['detections'] += len(result)
        return result

    node.run_inference = inference
    probe.create_subscription(CompressedImage, '/detection/hazmat/compressed',
                              lambda msg: counts.update(ros_output=counts['ros_output'] + 1), 10)

    async def call(kind, service, request):
        client = probe.create_client(kind, '/hazmat_detection_node/' + service)
        try:
            assert client.wait_for_service(timeout_sec=3)
            future = client.call_async(request)
            deadline = time.monotonic() + 60
            while not future.done():
                assert time.monotonic() < deadline, service
                await asyncio.sleep(.05)
            return future.result()
        finally:
            probe.destroy_client(client)

    async def transition(identifier):
        req = ChangeState.Request()
        req.transition.id = identifier
        assert (await call(ChangeState, 'change_state', req)).success, identifier

    async def state(expected):
        assert (await call(GetState, 'get_state', GetState.Request())).current_state.id == expected

    try:
        async with websockets.connect('ws://127.0.0.1:8000/ws/connection/img/raw') as raw, websockets.connect('ws://127.0.0.1:8000/ws/connection/img/hazmat') as hazmat:
            raw_message = json.loads(await asyncio.wait_for(raw.recv(), 10))
            assert raw_message['type'] == 'image_raw'
            await state(1)
            await transition(1)
            await state(2)
            await asyncio.sleep(.3)
            assert counts['inference'] == 0
            for cycle in range(2):
                await ensure_active(probe, 'hazmat_detection_node')
                await ensure_active(probe, 'hazmat_detection_node')
                await state(3)
                start = counts['inference']
                deadline = time.monotonic() + 15
                while counts['inference'] == start:
                    assert time.monotonic() < deadline, 'No llegan frames de cámara'
                    await asyncio.sleep(.1)
                assert str(node.model.predictor.device) == node.device
                await transition(4)
                await state(2)
                stopped = counts['inference']
                await asyncio.sleep(.4)
                assert counts['inference'] == stopped
                assert node.timer is None
            # Explicit fixture tests the entire ROS -> existing FastAPI -> React payload
            # independently of whether a HAZMAT sign is present in the live scene.
            await transition(3)
            fixture = np.zeros((120, 320, 3), dtype=np.uint8)
            cv2.putText(fixture, 'HAZMAT TRANSPORT TEST', (5, 65), 0, .6, (0, 255, 0), 1)
            node.publish_detection(fixture)
            payload = json.loads(await asyncio.wait_for(hazmat.recv(), 15))
            assert payload['type'] == 'image_hazmat'
            decoded = cv2.imdecode(np.frombuffer(base64.b64decode(payload['data']), np.uint8), 1)
            assert decoded is not None
            await transition(4)
            await transition(2)
            await state(1)
            assert node.model is None and node.publisher is None and node.subscriber is None
            assert len(list(node.timers)) == 0
            # Reconfigure after full cleanup, then final shutdown.
            await transition(1)
            await transition(2)
            await transition(5)
            await state(4)
            assert counts['ros_output'] > 0
            print(json.dumps({'passed': True, 'device': node.device, 'raw_ws': True, 'hazmat_ws_fixture': True, 'lifecycle_cycles': 2, **counts}, indent=2))
    finally:
        executor.shutdown()
        thread.join(timeout=10)
        node.destroy_node()
        probe.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    asyncio.run(main())
