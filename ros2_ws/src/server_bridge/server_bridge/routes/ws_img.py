# routes/ws_img.py — 3 streams de imagen: raw, qr, hazmat
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from typing import Set
import asyncio
from ..ros2_bridge import get_ros2_node
from ..app_globals import globals

img_router = APIRouter()

# Un set de conexiones por stream
_connections: dict[str, Set[WebSocket]] = {
    "raw":    set(),
    "qr":     set(),
    "hazmat": set(),
    "zed_left": set(),
    "zed_right": set(),
}


async def _send_to_stream(stream_key: str, payload: str):
    disconnected = set()
    for ws in _connections[stream_key].copy():
        try:
            await ws.send_text(payload)
        except Exception as e:
            print(f"[img/{stream_key}] send error: {e}")
            disconnected.add(ws)
    _connections[stream_key].difference_update(disconnected)


def register_image_callback():
    node = get_ros2_node()
    if node is None:
        raise RuntimeError("ROS2 node not initialized!")

    for key in ("raw", "qr", "hazmat", "zed_left", "zed_right"):
        stream_key = key  # captura por valor

        def make_cb(sk):
            def on_image(payload: str):
                asyncio.run_coroutine_threadsafe(
                    _send_to_stream(sk, payload), globals.loop
                )
            return on_image

        node.register_image_callback(stream_key, make_cb(stream_key))


def _ws_endpoint(stream_key: str):
    """Fábrica de endpoints WebSocket por stream."""

    async def websocket_endpoint(websocket: WebSocket):
        await websocket.accept()
        _connections[stream_key].add(websocket)
        print(f"📷 [{stream_key}] client connected "
              f"({len(_connections[stream_key])} total)")
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            _connections[stream_key].discard(websocket)
            print(f"📷 [{stream_key}] client disconnected "
                  f"({len(_connections[stream_key])} remaining)")

    return websocket_endpoint


# Registrar los 3 endpoints
img_router.websocket("/img/raw")   (_ws_endpoint("raw"))
img_router.websocket("/img/qr")    (_ws_endpoint("qr"))
img_router.websocket("/img/hazmat")(_ws_endpoint("hazmat"))
img_router.websocket("/img/zed_left")(_ws_endpoint("zed_left"))
img_router.websocket("/img/zed_right")(_ws_endpoint("zed_right"))
