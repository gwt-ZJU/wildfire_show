# webapp/tile_cache.py
"""瓦片磁盘缓存：write-through，永久保留；无覆盖瓦片写 1x1 透明占位防反复回源。"""
from __future__ import annotations

import shutil
from pathlib import Path

# 标准 1x1 RGBA 全透明 PNG
TRANSPARENT_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d4944415478da63f8ffff3f0005fe02fea735c9a40000000049454e44ae426082"
)


def tile_path(root: Path, fire: str, phase: str, z: int, x: int, y: int) -> Path:
    return Path(root) / f"{fire}_{phase}" / str(z) / str(x) / f"{y}.png"


def load_tile(path: Path) -> bytes | None:
    return path.read_bytes() if path.exists() else None


def save_tile(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def clear_cache(root: Path) -> None:
    shutil.rmtree(root, ignore_errors=True)
