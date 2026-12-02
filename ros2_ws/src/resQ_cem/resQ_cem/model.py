"""Modelo local y selección del dispositivo de inferencia."""
from pathlib import Path

import torch
from ament_index_python.packages import get_package_share_directory
from torchvision.ops import nms


def model_path():
    source = Path(__file__).resolve().parent / 'weights' / 'best.pt'
    if source.is_file():
        return source
    return Path(get_package_share_directory('resQ_cem')) / 'weights' / 'best.pt'


def select_device(requested='auto'):
    if requested == 'cpu':
        return 'cpu'
    device = torch.device('cuda:0' if requested == 'auto' else requested)
    if device.type != 'cuda':
        raise ValueError(f'Dispositivo HAZMAT desconocido: {requested}')
    try:
        boxes = torch.tensor([[0., 0., 1., 1.]], device=device)
        nms(boxes, boxes.new_ones(1), 0.5).cpu()
    except (RuntimeError, AssertionError, NotImplementedError) as exc:
        if requested != 'auto':
            raise RuntimeError(f'CUDA no funciona en {device}: {exc}') from exc
        return 'cpu'
    return str(device)
