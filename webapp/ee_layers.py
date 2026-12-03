# webapp/ee_layers.py
"""EE 薄层：认证（本机用户凭证）、fire×phase NAIP mosaic、getMapId XYZ 模板。

纯函数（build_tile_url/MapIdCache）TDD；init_ee/make_fetch_map_id 是网络边界，
Task 8 集成放行。mapId 数小时过期 → MapIdCache TTL 2h 主动刷新 + TileService 被动刷新。
"""
from __future__ import annotations

import time

NAIP_COLLECTION = "USDA/NAIP/DOQQ"
BANDS = ["R", "G", "B"]
TTL_SECONDS = 2 * 3600.0


def build_tile_url(url_format: str, z: int, x: int, y: int) -> str:
    return (url_format.replace("{z}", str(z))
                      .replace("{x}", str(x))
                      .replace("{y}", str(y)))


class MapIdCache:
    """key -> {url_format, created_at}；get 时惰性过期逐出。"""

    def __init__(self, ttl_seconds: float = TTL_SECONDS):
        self._ttl = ttl_seconds
        self._store: dict[str, dict] = {}

    def get(self, key: str, now: float | None = None) -> str | None:
        rec = self._store.get(key)
        if rec is None:
            return None
        if (now if now is not None else time.time()) - rec["created_at"] >= self._ttl:
            del self._store[key]
            return None
        return rec["url_format"]

    def put(self, key: str, url_format: str, now: float | None = None) -> None:
        self._store[key] = {"url_format": url_format,
                            "created_at": now if now is not None else time.time()}

    def invalidate(self, key: str) -> None:
        self._store.pop(key, None)


# ---- EE 网络薄层（无单元测试，Task 8 集成放行） ----
MSBUILDINGS_CA = "projects/sat-io/open-datasets/MSBuildings/US/California"
MSBUILD_COLOR = "6FB7D9"  # ee style() 的 hex 不接受 # 前缀，带 # 会静默渲成全透明


def init_ee(project: str) -> None:
    import ee
    ee.Initialize(project=project)  # 本机用户凭证（与 scripts/export_naip_to_drive.py 同款）


def make_fetch_msbuild_map_id(fires: list[dict]):
    """微软建筑轮廓图层（社区目录加州资产，filterBounds 火场 bbox，style 渲染）。"""
    def fetch(fire_id: str, phase: str) -> str:
        import ee
        cfg = next(f for f in fires if f["id"] == fire_id)
        fc = (ee.FeatureCollection(MSBUILDINGS_CA)
              .filterBounds(ee.Geometry.Rectangle(cfg["bbox"], proj="EPSG:4326", geodesic=False)))
        img = fc.style(color=MSBUILD_COLOR, fillColor=MSBUILD_COLOR + "20", width=1)
        tf = img.getMapId({})["tile_fetcher"]
        return tf.url_format if hasattr(tf, "url_format") else tf["url_format"]
    return fetch


def make_fetch_map_id(fires: list[dict]):
    """返回 fetch(fire_id, phase) -> url_format。日期窗口用 fires.json 的 ±30 天窗口，
    杜绝 mosaic 混入别期；RGB 可视化，PNG。"""
    def fetch(fire_id: str, phase: str) -> str:
        import ee
        cfg = next(f for f in fires if f["id"] == fire_id)
        w0, w1 = cfg["phases"][phase]["window"]
        col = (ee.ImageCollection(NAIP_COLLECTION)
               .filterBounds(ee.Geometry.Rectangle(cfg["bbox"], proj="EPSG:4326", geodesic=False))
               .filterDate(w0, w1))
        img = col.mosaic().select(BANDS)
        tf = img.getMapId({"min": 0, "max": 255, "format": "png"})["tile_fetcher"]
        # 新版 earthengine-api 返回 TileFetcher 对象（url_format 为属性），旧版为 dict
        return tf.url_format if hasattr(tf, "url_format") else tf["url_format"]
    return fetch
