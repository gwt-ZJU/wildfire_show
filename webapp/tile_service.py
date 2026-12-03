# webapp/tile_service.py
"""TileService：磁盘缓存未命中 → getMapId（带 TTL）→ 上游瓦片 → write-through 落盘。

上游 4xx/5xx/空体 → mapId 失效重取再试一次 → 仍失败写透明占位（永久落盘，
不反复回源）。同步实现（FastAPI 把 def 路由放线程池跑）。"""
from __future__ import annotations

from pathlib import Path

import httpx

from webapp.ee_layers import MapIdCache, build_tile_url
from webapp.tile_cache import TRANSPARENT_PNG, load_tile, save_tile, tile_path


class UpstreamError(Exception):
    """上游传输层失败（超时/连接中断）——不落盘不占位，路由层映射 504，保留重试。"""


class TileService:
    def __init__(self, cache_root: Path, fetch_map_id, client: httpx.Client,
                 mapid_cache: MapIdCache | None = None):
        self._root = Path(cache_root)
        self._fetch_map_id = fetch_map_id
        self._client = client
        self._mapid = mapid_cache or MapIdCache()

    def get_tile(self, fire: str, phase: str, z: int, x: int, y: int) -> bytes:
        path = tile_path(self._root, fire, phase, z, x, y)
        cached = load_tile(path)
        if cached is not None:
            return cached
        key = f"{fire}/{phase}"
        url_format = self._mapid.get(key)
        if url_format is None:
            url_format = self._fetch_and_put(key, fire, phase)
        resp = self._get_upstream(build_tile_url(url_format, z, x, y))
        if resp.status_code >= 400:
            self._mapid.invalidate(key)  # mapId 可能已过期 → 重取一次
            url_format = self._fetch_and_put(key, fire, phase)
            resp = self._get_upstream(build_tile_url(url_format, z, x, y))
        if resp.status_code == 200 and resp.content:
            save_tile(path, resp.content)
            return resp.content
        save_tile(path, TRANSPARENT_PNG)
        return TRANSPARENT_PNG

    def _get_upstream(self, url: str):
        """HTTP 状态码正常返回；传输层异常抛 UpstreamError（不落盘，供上层 504）。"""
        try:
            return self._client.get(url)
        except httpx.HTTPError as e:
            raise UpstreamError(f"上游请求失败: {e.__class__.__name__}") from e

    def _fetch_and_put(self, key: str, fire: str, phase: str) -> str:
        fmt = self._fetch_map_id(fire, phase)
        self._mapid.put(key, fmt)
        return fmt
