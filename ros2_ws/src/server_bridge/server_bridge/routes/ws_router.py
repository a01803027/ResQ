# routes/ws_router.py — Control del brazo (arm_target, set_mode, jog_mode, cmd_vel, gripper)
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from typing import Set
import asyncio
import json
from ..ros2_bridge import get_ros2_node
from ..app_globals import globals

pos_router = APIRouter()
active_connections: Set[WebSocket] = set()


async def send_to_websockets(message: str):
    disconnected = set()
    for ws in active_connections.copy():
        try:
            await ws.send_text(message)
        except Exception as e:
            print(f"[ws_router] send error: {e}")
            disconnected.add(ws)
    active_connections.difference_update(disconnected)


def register_ros2_callback():
    """Registra el push de pose (ROS2 → WS)."""
    node = get_ros2_node()
    if node is None:
        raise RuntimeError("ROS2 node not initialized")

    def push_to_ws(msg: str):
        loop = getattr(globals, "loop", None)
        if loop and loop.is_running():
            asyncio.run_coroutine_threadsafe(send_to_websockets(msg), loop)
        else:
            print("WARN: No running event loop")

    node.register_callback(push_to_ws)


@pos_router.websocket("/move")
async def websocket_endpoint(websocket: WebSocket):
    """
    Endpoint bidireccional:
      WS → ROS2 : arm_target | set_mode | jog_mode | cmd_vel | gripper
      ROS2 → WS : pose (10 Hz)

    Formato JSON de entrada:
      { "type": "arm_target",  "data": {"x":0.2,"y":0.0,"z":0.15,"pitch":0.0} }
      { "type": "set_mode",    "data": "trajectory" }
      { "type": "jog_mode",    "data": "cartesian" }
      { "type": "cmd_vel",     "data": {"vx":0.05,"vy":0.0,"vz":0.0,"vpitch":0.0} }
      { "type": "gripper",     "data": 1.0 }
    """
    await websocket.accept()
    active_connections.add(websocket)
    print(f"🤖 Arm client connected ({len(active_connections)} total)")

    try:
        while True:
            raw = await websocket.receive_text()
            node = get_ros2_node()
            if node is None:
                await websocket.send_text(
                    json.dumps({"error": "ROS2 node not available"}))
                continue
            try:
                node.publish_message(raw)
            except Exception as e:
                await websocket.send_text(json.dumps({"error": str(e)}))

    except WebSocketDisconnect:
        pass
    finally:
        active_connections.discard(websocket)
        print(f"🤖 Arm client disconnected ({len(active_connections)} remaining)")