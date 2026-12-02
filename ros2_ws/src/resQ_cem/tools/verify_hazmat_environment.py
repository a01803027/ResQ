"""Prueba aislada de imports, CUDA y best.pt; no inicia ROS ni abre cámaras."""
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[4]
VENV = ROOT / '.venv'
if Path(sys.prefix).resolve() != VENV.resolve():
    raise RuntimeError('Ejecuta esta prueba con .venv/bin/python del clon')
sys.dont_write_bytecode = True
for key, directory in {
    'YOLO_CONFIG_DIR': 'yolo-config',
    'MPLCONFIGDIR': 'matplotlib',
    'XDG_CACHE_HOME': 'cache',
    'TORCH_HOME': 'torch-cache',
    'TMPDIR': 'tmp',
}.items():
    target = VENV / directory
    target.mkdir(exist_ok=True)
    os.environ[key] = str(target)
os.environ['YOLO_AUTOINSTALL'] = 'false'

import importlib
import importlib.metadata as metadata
import json

for name in ('rclpy', 'sensor_msgs.msg', 'lifecycle_msgs.msg', 'cv_bridge',
             'fastapi', 'uvicorn', 'cv2', 'torch', 'torchvision', 'ultralytics'):
    module = importlib.import_module(name)
    print(f'OK import {name}: {module.__file__}', flush=True)

import cv2
import numpy as np
import torch
import torchvision
from cv_bridge import CvBridge
from ultralytics import YOLO

from resQ_cem.model import model_path as find_model, select_device
from ament_index_python.packages import get_package_prefix
for package in ('resQ_cem', 'server_bridge'):
    assert Path(get_package_prefix(package)).is_relative_to(ROOT / 'ros2_ws/install'), package
device = select_device(os.environ.get('RESQ_DEVICE', 'auto'))
kind = torch.device(device).type
operation = (torch.ones(2, device=device) + 1).cpu().tolist()
assert operation == [2.0, 2.0]
boxes = torch.tensor([[0., 0., 10., 10.]], device=device)
scores = torch.tensor([0.9], device=device)
assert torchvision.ops.nms(boxes, scores, 0.5).cpu().tolist() == [0]

# Imagen geométrica de prueba: comprueba ejecución, no precisión HAZMAT.
image = np.full((320, 320, 3), 255, dtype=np.uint8)
diamond = np.array([[160, 40], [280, 160], [160, 280], [40, 160]])
cv2.polylines(image, [diamond], True, (0, 0, 0), 5)
cv2.putText(image, 'TEST', (105, 170), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 0), 2)
bridge = CvBridge()
compressed = bridge.cv2_to_compressed_imgmsg(image, dst_format='jpeg')
decoded = bridge.compressed_imgmsg_to_cv2(compressed, 'bgr8')
assert decoded.shape == image.shape

model_path = find_model()
import hashlib
assert hashlib.sha256(model_path.read_bytes()).hexdigest() == '35d01753d0024248a8c9838c20ce83a8acb5fa104c54714769539112402ccf6c'
model = YOLO(str(model_path))
names_before = dict(model.names)
assert names_before, 'El modelo no contiene clases'
results = model.predict(decoded, imgsz=320, device=device, save=False, show=False, verbose=False)
if kind == 'cuda':
    torch.cuda.synchronize()
assert len(results) == 1
assert model.predictor.device.type == kind
assert model.predictor.model.device.type == kind
assert results[0].boxes.data.device.type == kind
assert results[0].names == names_before == model.names

report = {
    'versions': {name: metadata.version(name) for name in (
        'torch', 'torchvision', 'ultralytics', 'opencv-python', 'sympy', 'mpmath', 'numpy')},
    'gpu': torch.cuda.get_device_name(0) if kind == 'cuda' else None,
    'compute_capability': torch.cuda.get_device_capability(0) if kind == 'cuda' else None,
    'cuda_runtime': torch.version.cuda,
    'tensor_operation': operation,
    'nms': 'OK',
    'cv_bridge_jpeg_roundtrip': 'OK',
    'model': str(model_path),
    'model_device': str(model.predictor.model.device),
    'classes': names_before,
    'detections_on_test_image': len(results[0].boxes),
    'speed_ms': results[0].speed,
}
(VENV / 'hazmat-validation.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report, indent=2), flush=True)
