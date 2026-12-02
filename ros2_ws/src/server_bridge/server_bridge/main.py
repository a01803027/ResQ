# main.py
import asyncio
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, APIRouter
from fastapi.middleware.cors import CORSMiddleware

from .app_globals import globals
from .ros2_bridge import start_ros2, stop_ros2
from .hazmat_process import hazmat_process, qr_process
from .routes.ws_router import pos_router, register_ros2_callback
from .routes.lab import lab_router, register_ros2_callback as register_lab_ros2_callback
from .routes.ws_img import img_router, register_image_callback
from .routes.ws_lifecycle import lifecycle_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    globals.loop = asyncio.get_running_loop()
    start_ros2()
    await asyncio.sleep(0.1)
    register_ros2_callback()          # pose → ws_router
    register_lab_ros2_callback()      # gas + magnet → lab_router
    register_image_callback()         # imágenes → ws_img (raw, qr, hazmat)
    try:
        yield
    finally:
        await qr_process.close()
        await hazmat_process.close()
        stop_ros2()


app = FastAPI(lifespan=lifespan)
api = APIRouter()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/healthz")
async def healthz():
    return {"ok": True}


# Rutas
api.include_router(pos_router, prefix="/ws/connection", tags=["arm"])
api.include_router(lab_router, prefix="/ws/connection", tags=["lab"])
api.include_router(img_router, prefix="/ws/connection", tags=["images"])
app.include_router(lifecycle_router, prefix="/ws/connection", tags=["lifecycle"])

app.include_router(api)


def main():
    uvicorn.run(app, host="0.0.0.0", port=8000)


if __name__ == "__main__":
    main()