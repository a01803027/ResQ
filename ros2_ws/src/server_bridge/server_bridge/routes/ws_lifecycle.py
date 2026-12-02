# routes/ws_lifecycle.py
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
import json
from ..ros2_bridge import get_ros2_node
import asyncio
from lifecycle_msgs.srv import GetState, ChangeState
from ..hazmat_process import hazmat_process, qr_process

lifecycle_router = APIRouter()

async def lifecycle_call(node, name, service, kind, request):
    client = node.create_client(kind, f'/{name}/{service}')
    try:
        deadline = asyncio.get_running_loop().time() + 45
        while not client.service_is_ready():
            if asyncio.get_running_loop().time() > deadline:
                raise TimeoutError(f'/{name}/{service} no disponible')
            await asyncio.sleep(0.05)
        future = client.call_async(request)
        while not future.done():
            if asyncio.get_running_loop().time() > deadline:
                future.cancel()
                raise TimeoutError(f'/{name}/{service} sin respuesta')
            await asyncio.sleep(0.05)
        return future.result()
    finally:
        node.destroy_client(client)


async def ensure_active(node, name):
    """Wait for each ROS response; model loading may take several seconds."""
    if name not in ('hazmat_detection_node', 'qr_lifecycle_node'):
        raise ValueError('Nodo de visión inválido')

    state = (await lifecycle_call(node, name, 'get_state', GetState, GetState.Request())).current_state.id
    if state == 1:
        req = ChangeState.Request()
        req.transition.id = 1
        if not (await lifecycle_call(node, name, 'change_state', ChangeState, req)).success:
            raise RuntimeError(f'{name}: configure falló; revisar log del detector')
        state = 2
    if state == 2:
        req = ChangeState.Request()
        req.transition.id = 3
        if not (await lifecycle_call(node, name, 'change_state', ChangeState, req)).success:
            raise RuntimeError(f'{name}: activate falló')
    elif state != 3:
        raise RuntimeError(f'{name}: estado lifecycle inesperado {state}')


async def ensure_inactive(node, name):
    state = (await lifecycle_call(node, name, 'get_state', GetState, GetState.Request())).current_state.id
    if state == 3:
        req = ChangeState.Request()
        req.transition.id = 4
        if not (await lifecycle_call(node, name, 'change_state', ChangeState, req)).success:
            raise RuntimeError(f'{name}: deactivate falló')
    elif state not in (1, 2):
        raise RuntimeError(f'{name}: estado lifecycle inesperado {state}')


@lifecycle_router.websocket("/lifecycle")
async def websocket_lifecycle(websocket: WebSocket):
    await websocket.accept()
    try:
        while True:
            raw = await websocket.receive_text()
            message = {}
            name = None
            try:
                message = json.loads(raw)
                if not isinstance(message, dict):
                    raise ValueError('Mensaje lifecycle inválido')
                data = message.get('data')
                if not isinstance(data, dict) or not isinstance(data.get('node'), str):
                    raise ValueError('Se requiere data.node como texto')
                name = data['node']
                node = get_ros2_node()
                if node is None:
                    raise RuntimeError('Puente ROS 2 no inicializado')
                if message.get('type') in ('vision_start', 'vision_stop'):
                    manager = {'hazmat_detection_node': hazmat_process,
                               'qr_lifecycle_node': qr_process}.get(name)
                    if manager is None:
                        raise ValueError('Nodo de visión no permitido')
                    async with asyncio.timeout(70):
                        async with manager.lock:
                            if message['type'] == 'vision_start':
                                await manager.ensure_running(node)
                                await ensure_active(node, name)
                            else:
                                await ensure_inactive(node, name)
                    await websocket.send_json({'type': 'lifecycle_result', 'node': name,
                                               'request_id': message.get('request_id'),
                                               'success': True})
                else:
                    node.publish_message(raw)
            except Exception as exc:
                error = str(exc) or 'Tiempo máximo de control de visión agotado (70 s)'
                manager = {'hazmat_detection_node': hazmat_process, 'qr_lifecycle_node': qr_process}.get(name)
                if manager is not None:
                    error += '\n' + manager.diagnostic()
                await websocket.send_json({'type': 'lifecycle_result', 'node': name,
                                           'request_id': message.get('request_id') if isinstance(message, dict) else None,
                                           'success': False, 'error': error})
    except WebSocketDisconnect:
        pass
